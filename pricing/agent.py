"""Bounded product selection, adaptive discovery and independent offer checks."""

import asyncio
from datetime import datetime, timezone
from decimal import Decimal
from hashlib import sha256
import os
import re
from time import perf_counter
from typing import Literal, Self
from urllib.parse import urlsplit
from uuid import UUID, uuid4

import httpx2
from playwright.async_api import Error as BrowserError, async_playwright
from pydantic import Field, model_validator

from capture.merchant_capture import PROJECT_DIR
from review_api.contract import Evidence, ID, Model, Text, Timestamp, URL
from website.navigation import Navigator, Visit, public_url
from website.planner import choose

from .compare import Comparison, Listing, compare
from .extract import inspect
from .terms import amount
from .fixtures import CASES, ROOT, catalog
from .providers import CATALOGS, Replay, Search, Sources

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
            if (self.case_id not in CASES or self.merchant_name != "Larkspur Demo Shop"
                    or self.storefront_url != ROOT or self.product_urls):
                raise ValueError("Replay requires an explicit synthetic identity")
        elif self.case_id is not None:
            raise ValueError("No fixtures on a live request")
        if (self.mode == "manual") != bool(self.competitor_urls):
            raise ValueError("Only manual investigations take competitor URLs")
        host = urlsplit(self.storefront_url).hostname
        if any(urlsplit(u).hostname != host for u in self.product_urls):
            raise ValueError("Merchant products must belong to the storefront")
        if not all(public_url(u) for u in [self.storefront_url, *self.product_urls, *self.competitor_urls]):
            raise ValueError("Unsafe public URL")
        return self


def synthetic(case, threshold=Decimal("25")):
    return PriceRequest(mode="replay", merchant_name="Larkspur Demo Shop", storefront_url=ROOT,
                        case_id=case, threshold_percent=threshold)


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
                    if (not source or source.final_url != item.final_url or source.source_url != item.url
                            or not source.excerpt.startswith(item.product.name + " — ")):
                        raise ValueError("Listing evidence mismatch")
                    price, unit = amount(source.excerpt.removeprefix(item.product.name + " — "))
                    if price is None or price != item.price or (unit and unit != item.currency):
                        raise ValueError("Listing amount does not match evidence")
            if row != compare(row.merchant, [c.listing for c in row.candidates], self.request.threshold_percent):
                raise ValueError("Inconsistent price comparison")
            if any(o.evidence_id not in self.evidence for o in row.pricing.offers):
                raise ValueError("Invalid offer reference")
        return self


ERRORS = (LookupError, ValueError, TypeError, httpx2.HTTPError, BrowserError)


def provider_issue(exc):
    # Do not expose provider error bodies, HTTP requests or credentials.
    if isinstance(exc, LookupError) and exc.args and re.fullmatch(
        r"provider-http-\d{3}|merchant-quote-unavailable|search-budget|invalid-provider-response",
        str(exc.args[0]),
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
        pages = None
        if request.mode == "replay":
            pages, batches = catalog(request.case_id)
            provider = Replay(batches, request.case_id == "outage")
        self.provider: Search = provider or self.sources
        self.nav = Navigator(request.storefront_url, pages)
        self.selection = "Supplied item URLs" if request.product_urls else "First visible product link"
        self.started = perf_counter()

    async def read(self, url, origin, purpose="product"):
        fallback = Listing(url=url, origin=origin)
        if len(self.visits) >= MAX_DOCS:
            fallback.issues.append("document-budget")
            return fallback, []
        visit, body = await self.nav.visit(purpose, url)
        self.visits.append(visit)
        if body:
            try:
                item, links = await inspect(self.context, visit, body, origin, self.images, self.evidence)
                if item:
                    visit.outcome = "observed" if item.evidence_id else "no-visible-offer"
                    if item.evidence_id:
                        visit.evidence_ids.append(item.evidence_id)
                    return item, links
            except (BrowserError, ValueError, ArithmeticError, TypeError):
                visit.outcome = "unreadable-document"
        if visit.outcome in ("access-denied", "captcha", "access_denied", "login_required"):
            self.nav.blocked.add(urlsplit(visit.final_url).hostname)
        fallback.issues.append(visit.outcome.replace("_", "-"))
        return fallback, []

    async def check(self, lead):
        if lead.source == "api":
            return lead
        result, _ = await self.read(lead.url, lead.origin)
        if lead.source == "lead" and result.source == "unavailable":
            result.source = "lead"
        return result

    async def discover(self, base, candidates):
        if self.search_stopped:
            return
        product = base.product
        if not product.name:
            self.gaps.append("No source title for product search.")
            return
        identifiers = {k: getattr(product, k) for k in ("gtin", "mpn", "model", "sku") if getattr(product, k)}
        terms = product.name[:105] + " buy price"
        seen = {base.url, *(x.url for x in candidates)}
        for step in range(2):
            if len(candidates) >= MAX_CANDIDATES or len(self.searches) >= 6:
                break
            if step:
                if compare(base, candidates, self.request.threshold_percent).metrics.sellers >= 2:
                    break
                key = next(iter(identifiers), "")
                if len(identifiers) > 1 and self.request.mode == "automatic" and os.getenv("WEBSITE_LOCAL_MODEL"):
                    selected, self.reasoning = await choose(
                        list(identifiers), {"available_fields": list(identifiers)},
                        "Choose a cross-seller product search identifier. Prefer GTIN then MPN over local SKU.",
                    )
                    key = selected or key
                terms = " ".join(filter(None, [product.brand, identifiers.get(key, product.name),
                                               product.color, product.capacity, "price"]))
            # Never submit cookies, query parameters or raw HTML to a provider.
            if any(t in terms.lower() for t in ("@", "://", "password", "token=", "secret")):
                self.gaps.append("Unsafe product search text withheld.")
                return
            self.searches.append(terms)
            try:
                leads = await self.provider.search(terms)
            except ERRORS as exc:
                self.search_stopped = True
                self.gaps.append(f"Search provider unavailable ({provider_issue(exc)}). No retry.")
                break
            for lead in leads:
                if not lead.url or lead.url in seen or len(candidates) >= MAX_CANDIDATES:
                    continue
                seen.add(lead.url)
                candidates.append(await self.check(lead))

    async def investigate_one(self, url, base=None):
        request = self.request
        host = urlsplit(url).hostname
        candidates = []
        if request.mode == "automatic" and host == "store.steampowered.com":
            self.selection = "Supplied Steam app IDs. CheapShark API quotes only."
            base, candidates = await self.sources.games(url)
        else:
            if request.mode == "automatic" and host in CATALOGS and "/products/" in url:
                self.selection = "Supplied electronics item. Public retailer catalog plus web discovery."
                query = url.split("/")[-1].replace("-", " ")
                quotes = await self.sources.catalog(host, query)
                base = next((q for q in quotes if q.url == url), None)
                if base:
                    try:
                        other = next(h for h in CATALOGS if h != host)
                        candidates = await self.sources.catalog(other, base.product.name)
                    except ERRORS as exc:
                        self.gaps.append(f"Secondary catalog unavailable ({provider_issue(exc)}).")
            if base is None:
                base, _ = await self.read(url, "storefront")
            if "custom-service" not in base.issues:
                if request.mode == "manual":
                    for link in dict.fromkeys(request.competitor_urls):
                        candidates.append(await self.check(Listing(url=link, origin="manual-url")))
                else:
                    await self.discover(base, candidates)
        if base.source == "api":
            self.gaps.append("Merchant quoted by API. No browser-supported comparison.")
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
                    links = [u for u in links if urlsplit(u).hostname == urlsplit(start).hostname and u != start]
                    if links and "custom-service" not in home.issues:
                        await self.investigate_one(links[0])
                    else:
                        self.selection = "Storefront only. No separate product selected."
                        await self.investigate_one(start, home)
        except TimeoutError:
            self.gaps.append("Time budget reached. Remaining products skipped.")
        report = PriceReport(
            run_id=uuid4(), request=self.request, selection=self.selection.rstrip(".") + ". No catalog-wide inference.",
            reasoning=self.reasoning, created_at=datetime.now(timezone.utc), products=self.products,
            visits=self.visits, evidence=self.evidence, searches=self.searches,
            provider_calls=self.sources.calls, gaps=self.gaps, duration_seconds=round(perf_counter()-self.started, 3),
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
            context = await browser.new_context(viewport={"width": 1280, "height": 900}, offline=True,
                                                java_script_enabled=False, service_workers="block", accept_downloads=False)
            await context.route("**/*", lambda route: route.abort())
            await context.route_web_socket("**/*", lambda socket: socket.close())
            return await Investigator(request, context, provider).run()
        finally:
            await browser.close()
