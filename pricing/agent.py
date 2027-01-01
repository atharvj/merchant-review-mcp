"""Bounded product selection, adaptive discovery and independent offer checks."""

import asyncio
import os
import re
from datetime import datetime, timezone
from decimal import Decimal
from hashlib import sha256
from time import perf_counter
from typing import Literal, Self
from urllib.parse import urlsplit
from uuid import UUID, uuid4

import httpx2
from playwright.async_api import Error as BrowserError
from playwright.async_api import async_playwright
from pydantic import Field, model_validator

from capture.merchant_capture import PROJECT_DIR
from product_identity import match
from review_api.contract import ID, Model, Text, Timestamp
from review_api.telemetry import configured
from website.navigation import Navigator, Visit, public_url
from website.planner import choose
from website.urls import URL, Evidence

from .compare import Comparison, Listing, compare, retailer_verified
from .extract import inspect
from .fixtures import CASES, ROOT, catalog
from .providers import CATALOGS, Replay, Search, Sources
from .registry import registry
from .terms import amount

MAX_DOCS = 16
MAX_CANDIDATES = 8


class PriceRequest(Model):
    mode: Literal["automatic", "manual", "replay"]
    merchant_name: Text
    storefront_url: URL
    product_urls: list[URL] = Field(default_factory=list, max_length=3)
    competitor_urls: list[URL] = Field(default_factory=list, max_length=MAX_CANDIDATES)
    case_id: str | None = None
    threshold_percent: Decimal = Field(default=Decimal("25"), gt=0, le=1000)

    @model_validator(mode="after")
    def validate_scope(self) -> Self:
        if self.mode == "replay":
            if (
                self.case_id not in CASES
                or self.merchant_name != "Larkspur Demo Shop"
                or self.storefront_url != ROOT
                or self.product_urls
            ):
                raise ValueError("Replay requires an explicit synthetic identity")
        elif self.case_id is not None:
            raise ValueError("No fixtures on a live request")
        if (self.mode == "manual") != bool(self.competitor_urls):
            raise ValueError("Only manual investigations take competitor URLs")
        host = urlsplit(self.storefront_url).hostname
        if any(urlsplit(u).hostname != host for u in self.product_urls):
            raise ValueError("Merchant products must belong to the storefront")
        if not all(
            public_url(u) for u in [self.storefront_url, *self.product_urls, *self.competitor_urls]
        ):
            raise ValueError("Unsafe public URL")
        return self


def synthetic(case, threshold=Decimal("25")):
    return PriceRequest(
        mode="replay",
        merchant_name="Larkspur Demo Shop",
        storefront_url=ROOT,
        case_id=case,
        threshold_percent=threshold,
    )


class Funnel(Model):
    products_selected: int
    search_queries: int
    catalog_queries: int = 0
    raw_web_results: int
    candidates: int
    relevant: int
    authorized: int
    retrieved: int
    extracted: int
    identity_matches: int
    independent_sellers: int
    retailer_quotes: int
    comparison_quotes: int


def summarize(rows, visits, searches, raw_results, products_selected, calls):
    # Browser stages count competitor attempts, not merchant visits or API records.
    entries = [(row.merchant, c.listing) for row in rows for c in row.candidates]
    checked = [v for v in visits if v.side == "competitor"]
    extracted = [
        (base, item)
        for base, item in entries
        if item.source == "browser"
        and item.price
        and item.currency
        and item.evidence_id
        and not item.issues
    ]

    def relevant(base, item):
        if item.source != "api":
            return True  # prefiltered URL lead or an explicitly supplied product URL
        return item.product.name == base.product.name and item.product.model == base.product.model

    return Funnel(
        products_selected=products_selected,
        search_queries=len(searches),
        raw_web_results=raw_results,
        catalog_queries=sum(
            url.endswith(("/deals", "/products")) or "/public-api/v1/products/" in url for url in calls
        ),
        candidates=len(entries),
        relevant=sum(relevant(*e) for e in entries),
        authorized=sum(
            bool(v.hops) or v.outcome in ("private-network", "transport-error") for v in checked
        ),
        retrieved=sum(
            bool(v.hops) and v.hops[-1].status == 200 and v.outcome != "unsupported-document"
            for v in checked
        ),
        extracted=len(extracted),
        identity_matches=sum(
            base.source == "browser" and match(base.product, item.product).status == "accepted"
            for base, item in extracted
        ),
        independent_sellers=sum(row.metrics.sellers for row in rows),
        retailer_quotes=sum(item.origin == "retail-catalog" for _, item in entries),
        comparison_quotes=sum(item.origin == "cheapshark" for _, item in entries),
    )


class PriceReport(Model):
    schema_version: Literal["1.0"] = "1.0"
    run_id: UUID
    request: PriceRequest
    selection: str
    reasoning: str
    created_at: Timestamp
    products: list[Comparison]
    visits: list[Visit]
    evidence: dict[ID, Evidence]
    searches: list[str]
    provider_calls: list[str]
    duration_seconds: float
    gaps: list[str]
    funnel: Funnel | None = None
    pending_urls: list[URL] = []

    @model_validator(mode="after")
    def check_sources(self) -> Self:
        for key, source in self.evidence.items():
            if not source.image or source.image.original != key or source.capture_status != "observed":
                raise ValueError("Invalid price evidence")
        for row in self.products:
            for item in [row.merchant, *(c.listing for c in row.candidates)]:
                if item.evidence_id and item.evidence_id not in self.evidence:
                    raise ValueError("Unresolved listing reference")
                if item.source == "browser":
                    source = self.evidence.get(item.evidence_id)
                    if (
                        not source
                        or source.final_url != item.final_url
                        or source.source_url != item.url
                        or not source.excerpt.startswith(item.product.name + " — ")
                    ):
                        raise ValueError("Listing evidence mismatch")
                    price, unit = amount(source.excerpt.removeprefix(item.product.name + " — "))
                    if price is None or price != item.price or (unit and unit != item.currency):
                        raise ValueError("Listing amount does not match evidence")
            if row != compare(
                row.merchant, [c.listing for c in row.candidates], self.request.threshold_percent
            ):
                raise ValueError("Inconsistent price comparison")
            if any(o.evidence_id not in self.evidence for o in row.pricing.offers):
                raise ValueError("Invalid offer reference")
        return self


ERRORS = (LookupError, ValueError, TypeError, AttributeError, httpx2.HTTPError, BrowserError)


def provider_issue(exc):
    # Do not expose provider error bodies, HTTP requests or credentials.
    if (
        isinstance(exc, LookupError)
        and exc.args
        and re.fullmatch(
            r"provider-http-\d{3}|merchant-quote-unavailable|provider-paused|provider-timeout|provider-network|provider-rate-limit|catalog-variant-uncertain|search-budget|invalid-provider-response",
            str(exc.args[0]),
        )
    ):
        return exc.args[0]
    if isinstance(exc, httpx2.TimeoutException):
        return "provider-timeout"
    if isinstance(exc, httpx2.HTTPError):
        return "provider-connection"
    return "provider-unavailable"


class Investigator:
    def __init__(self, request, context, provider=None):
        self.request, self.context = request, context
        self.images, self.evidence = {}, {}
        self.visits, self.gaps, self.searches, self.products = [], [], [], []
        self.sources = Sources(context, self.evidence, self.images)
        self.reasoning = "deterministic"
        self.search_stopped = False
        self.selected = 0
        pages = None
        if request.mode == "replay":
            pages, batches = catalog(request.case_id)
            provider = Replay(batches, request.case_id == "outage")
        self.provider: Search = provider or self.sources
        catalog_rule = None
        if pages is None:
            try:
                catalog_rule = registry()
            except ValueError:
                self.gaps.append("Invalid PRICING_CATALOGS. No pattern approvals applied.")
        self.nav = Navigator(request.storefront_url, pages, catalog=catalog_rule)
        self.selection = "Supplied item URLs" if request.product_urls else "First visible product link"
        self.started = perf_counter()

    async def read(self, url, origin, purpose="product"):
        fallback = Listing(url=url, origin=origin)
        if len(self.visits) >= MAX_DOCS:
            fallback.issues.append("document-budget")
            return fallback, []
        visit, body = await self.nav.visit(purpose, url)
        if origin != "storefront":
            visit.side = "competitor"
        self.visits.append(visit)
        if body:
            try:
                item, links = await inspect(
                    self.context, visit, body, origin, self.images, self.evidence
                )
                if item:
                    visit.outcome = "observed" if item.evidence_id else "no-visible-offer"
                    if item.evidence_id:
                        visit.evidence_ids.append(item.evidence_id)
                    return item, links
            except (BrowserError, ValueError, ArithmeticError, TypeError):
                visit.outcome = "unreadable-document"
        if visit.outcome in ("access-denied", "captcha", "access_denied", "login_required"):
            self.nav.blocked.add(urlsplit(visit.final_url or visit.target).hostname)
        fallback.issues.append(visit.outcome.replace("_", "-"))
        return fallback, []

    async def check(self, lead):
        if lead.source == "api":
            return lead
        result, _ = await self.read(lead.url, lead.origin)
        if (
            lead.source == "lead"
            and result.source == "unavailable"
            and (
                self.nav.public or result.issues[0] in ("unapproved-host", "read-only-approval-required")
            )
        ):
            result.source = "lead"
        return result

    async def discover(self, base, candidates):
        if self.nav.public and not self.nav.search:
            self.gaps.append("External search disabled.")
            return
        if self.search_stopped:
            return
        product = base.product
        if (
            not product.name
            or self.nav.public
            and not (
                base.evidence_id
                or retailer_verified(base)
                or base.product.gtin
                or base.product.model
                or base.product.mpn
                or base.product.sku
            )
        ):
            self.gaps.append("No verified item or identifier for product search.")
            return
        if self.nav.public and (not base.price or not base.currency or base.issues):
            self.gaps.append("No reliable merchant price. Skipped web comparisons.")
            return
        identifiers = {
            k: getattr(product, k) for k in ("gtin", "mpn", "model", "sku") if getattr(product, k)
        }
        market = (
            {"AUD": "Australia", "CAD": "Canada", "GBP": "UK", "NZD": "New Zealand", "USD": "US"}.get(
                base.currency, ""
            )
            if self.nav.public
            else ""
        )
        terms = (product.name[:105] + " buy price " + market).strip()
        seen = {base.url, *(x.url for x in candidates)}
        for step in range(2):
            if len(candidates) >= MAX_CANDIDATES or len(self.searches) >= 6:
                break
            if step:
                if compare(base, candidates, self.request.threshold_percent).metrics.sellers >= 2:
                    break
                key = next(iter(identifiers), "")
                if (
                    len(identifiers) > 1
                    and self.nav.pages is None
                    and self.request.mode == "automatic"
                    and configured()
                ):
                    selected, self.reasoning = await choose(
                        list(identifiers),
                        {"available_fields": list(identifiers)},
                        "Choose a cross-seller product search identifier. Prefer GTIN then MPN over local SKU.",
                    )
                    key = selected or key
                terms = " ".join(
                    filter(
                        None,
                        [
                            product.brand,
                            (product.name[:65] + " " + identifiers[key])
                            if key == "sku" and self.nav.public
                            else identifiers.get(key, product.name),
                            product.color,
                            product.capacity,
                            market,
                            "price",
                        ],
                    )
                )
            if (
                step
                and self.nav.public
                and getattr(self, "search_hint", None)
                and len(self.request.product_urls) == 1
            ):
                terms = f"{product.name[:65]} {self.search_hint} {market} price"
            # Never submit cookies, query parameters or raw HTML to a provider.
            if any(t in terms.lower() for t in ("@", "://", "password", "token=", "secret")):
                self.gaps.append("Unsafe product search text withheld.")
                return
            self.searches.append(terms)
            try:
                leads = await self.provider.search(terms)
            except ERRORS as exc:
                self.search_stopped = not self.nav.public
                self.gaps.append(f"Search provider unavailable ({provider_issue(exc)}). No retry.")
                break
            # Check eligible candidates before letting unapproved results use the candidate budget.
            for lead in sorted(leads, key=lambda x: bool(self.nav.refusal(x.url, "product"))):
                if not lead.url or lead.url in seen or len(candidates) >= MAX_CANDIDATES:
                    continue
                if retailer_verified(base) and urlsplit(lead.url).hostname in CATALOGS:
                    continue
                if urlsplit(lead.url).hostname.removeprefix("www.") == urlsplit(
                    base.url
                ).hostname.removeprefix("www."):
                    continue
                if self.nav.public:
                    reason = self.nav.refusal(lead.url, "product")
                    if reason or lead.url in self.nav.cache:
                        self.gaps.append(
                            "Skipped "
                            + urlsplit(lead.url).hostname
                            + " ("
                            + (reason or "already visited")
                            + ")."
                        )
                        continue
                seen.add(lead.url)
                candidates.append(await self.check(lead))

    async def investigate_one(self, url, base=None):
        self.selected += 1
        request = self.request
        host = urlsplit(url).hostname
        candidates = []
        if request.mode == "automatic" and host == "store.steampowered.com":
            self.selection = "Supplied Steam app IDs. CheapShark API quotes only."
            base, candidates = await self.sources.games(url)
        else:
            if request.mode == "automatic" and host in CATALOGS and "/products/" in url:
                self.selection = "Supplied electronics item. Public retailer catalog plus web discovery."
                try:
                    base = await self.sources.product(url)
                except ERRORS as exc:
                    self.gaps.append(f"Catalog lookup unavailable ({provider_issue(exc)}).")
                    return
                self.gaps.append(
                    "Verified against the official retailer API. No storefront image. Sister stores excluded."
                )
                if (
                    self.nav.public
                    and url in self.nav.cache
                    and self.nav.cache[url].status == 200
                    and not self.nav.refusal(url, "product")
                ):
                    rendered, _ = await self.read(url, "storefront")
                    if rendered.price and (
                        (rendered.price != base.price)
                        or (rendered.currency and rendered.currency != base.currency)
                    ):
                        base.issues.append("catalog-page-disagreement")
                    if rendered.available is not None and rendered.available != base.available:
                        base.issues.append("catalog-stock-disagreement")
            if base is None:
                base, _ = await self.read(url, "storefront")
            if "custom-service" not in base.issues:
                if request.mode == "manual":
                    for link in dict.fromkeys(request.competitor_urls):
                        candidates.append(await self.check(Listing(url=link, origin="manual-url")))
                else:
                    if self.nav.public:
                        try:
                            async with asyncio.timeout(max(0, 70 - (perf_counter() - self.started))):
                                await self.discover(base, candidates)
                        except TimeoutError:
                            self.gaps.append("Discovery timed out. Retained completed offers.")
                    else:
                        await self.discover(base, candidates)
        if base.source == "api" and not retailer_verified(base):
            self.gaps.append(
                f"{base.product.name[:120]} quoted by API. No browser-supported comparison."
            )
        if not candidates and "custom-service" not in base.issues:
            self.gaps.append("No candidate listings verified or discovered.")
        self.products.append(compare(base, candidates, request.threshold_percent))

    async def run(self):
        try:
            async with asyncio.timeout(75):
                if self.request.product_urls:
                    for url in dict.fromkeys(self.request.product_urls):
                        try:
                            await self.investigate_one(url)
                        except ERRORS as exc:
                            self.gaps.append(f"Product provider unavailable ({provider_issue(exc)}).")
                            break
                else:
                    start = self.request.storefront_url
                    home, links = await self.read(start, "storefront", "storefront")
                    links = [
                        u
                        for u in links
                        if urlsplit(u).hostname == urlsplit(start).hostname and u != start
                    ]
                    if links and "custom-service" not in home.issues:
                        product = next(
                            (link for link in links if not self.nav.refusal(link, "product")), links[0]
                        )
                        self.selection = (
                            "First approved product link" if product != links[0] else self.selection
                        )
                        await self.investigate_one(product)
                    else:
                        self.selection = "Storefront only. No separate product selected."
                        if self.nav.public and not (
                            home.product.gtin
                            or home.product.sku
                            or home.product.model
                            or self.nav.product_urls
                            or "custom-service" in home.issues
                        ):
                            self.gaps.append(
                                "No specific product identified. Supply a product URL for a price check."
                            )
                        else:
                            await self.investigate_one(start, home)
        except TimeoutError:
            self.gaps.append("Time budget reached. Remaining products skipped.")
        report = PriceReport(
            run_id=uuid4(),
            request=self.request,
            selection=self.selection.rstrip(".") + ". No catalog-wide inference.",
            funnel=summarize(
                self.products,
                self.visits,
                self.searches,
                self.sources.results_seen,
                self.selected,
                self.sources.calls,
            ),
            pending_urls=list(
                dict.fromkeys(
                    v.stopped_before
                    for v in self.visits
                    if v.stopped_before
                    and v.outcome in ("unapproved-host", "read-only-approval-required")
                )
            ),
            reasoning=self.reasoning,
            created_at=datetime.now(timezone.utc),
            products=self.products,
            visits=self.visits,
            evidence=self.evidence,
            searches=self.searches,
            provider_calls=self.sources.calls,
            gaps=self.gaps,
            duration_seconds=round(perf_counter() - self.started, 3),
        )
        for key, entry in report.evidence.items():
            if sha256(self.images[key]).hexdigest() != entry.image.sha256:
                raise ValueError("Evidence checksum mismatch")
        return report, self.images


async def investigate(request: PriceRequest, provider: Search | None = None):
    os.environ.setdefault("PLAYWRIGHT_BROWSERS_PATH", str(PROJECT_DIR / ".playwright-browsers"))
    async with async_playwright() as driver:
        browser = await driver.chromium.launch(headless=True, timeout=15000)
        try:
            context = await browser.new_context(
                viewport={"width": 1280, "height": 900},
                offline=True,
                java_script_enabled=False,
                service_workers="block",
                accept_downloads=False,
            )
            await context.route("**/*", lambda route: route.abort())
            await context.route_web_socket("**/*", lambda socket: socket.close())
            return await Investigator(request, context, provider).run()
        finally:
            await browser.close()
