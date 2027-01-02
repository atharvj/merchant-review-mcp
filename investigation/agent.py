"""Coordinate bounded, read-only investigations with isolated, durable-in-run evidence."""

import asyncio
import os
import re
from datetime import datetime, timezone
from hashlib import sha256
from time import perf_counter
from urllib.parse import urlsplit
from uuid import uuid4

from pricing import serp
from pricing.agent import Investigator, PriceRequest
from pricing.compare import retailer_verified
from pricing.discovery import Discovery
from pricing.providers import CATALOGS, catalog_product
from review_api.telemetry import lane as model_lane
from reviews.agent import Investigation as Reviews
from reviews.interpret import Local
from reviews.schema import Request as ReviewRequest
from website.agent import Investigation, explore
from website.public import PublicNavigator, denied
from website.urls import site as domain

from .acquisition import eligible, independent, market, summarize
from .analysis import seller_identity, synthesize
from .fixtures import scenario
from .reasoning import Ollama, advise
from .resources import Limits, Session, browser
from .schema import Entry, Plan, Progress, Run, Usage, key_for


def now():
    return datetime.now(timezone.utc)


def create(request):
    return Run(
        request=request,
        run_id=uuid4(),
        created_at=now(),
        updated_at=now(),
        progress={k: Progress() for k in ("website", "pricing", "reviews")},
    )


async def disabled(*args, **kwargs):
    raise LookupError("provider-disabled")


class NoSearch:
    async def search(self, query):
        raise LookupError("provider-disabled")


def independent_catalog(url):
    return catalog_product(url) or bool(re.fullmatch(r"https://store\.steampowered\.com/app/\d+/?", url))


class Agent:
    def __init__(
        self, request, *, limits=None, model=None, timeout=210, documents=None, interpreter=None
    ):
        self.request = request
        self.run = create(request)
        self.limits = limits or Limits()
        self.timeout = timeout
        self.outputs = {}
        self.directory_only = False
        self.checkout = None
        self.images = {}
        self.library = {}
        self.hashes = {}
        self.decisions = []
        self.quotes = []
        self.usage = Usage()
        self.tag = os.getenv("INVESTIGATION_MODEL") or None
        self.model = model or (Ollama(self.tag) if self.tag else None)
        self.interpreter = interpreter or (Local(self.tag) if self.tag else None)
        self.plan = Plan(first="reviews", follow_up="none", focus="identity")
        self.replay = request.mode == "replay"
        self.search = (
            request.search
            if request.public_entry
            else not self.replay and os.getenv("INVESTIGATION_SEARCH") == "1"
        )
        pages, self.provider = (
            (documents or scenario(request.case_id))
            if self.replay
            else (None, None if self.search else NoSearch())
        )
        self.nav = (
            PublicNavigator(request.storefront_url, request.public_entry, search=request.search)
            if request.public_entry
            else Session(request.storefront_url, pages)
        )
        if self.nav.public:
            self.nav.product_urls = list(request.product_urls)
            self.decisions.append(
                "Public URL mode. Merchant label supplied by the caller or inferred from the hostname."
            )
        self.discovery = Discovery(fallback=True) if self.nav.public and self.search else None
        self.products = list(request.product_urls)

    def progress(self, key, state, detail=""):
        self.run.progress[key] = Progress(state=state, detail=detail)
        self.run.updated_at = now()

    def retain(self, name, report, images):
        entries = {}
        originals = {}
        seen = self.hashes.copy()
        for local, proof in report.evidence.items():
            key = key_for(self.run, name, local)
            data = images[local]
            digest = sha256(data).hexdigest()
            if proof.image.sha256 != digest or key in self.library:
                raise ValueError("Invalid original")
            kind = getattr(proof, "origin", "api" if local.startswith("api-") else "browser")
            entries[key] = Entry(
                specialist=name,
                local_id=local,
                source_url=proof.source_url,
                final_url=proof.final_url,
                captured_at=proof.captured_at,
                sha256=digest,
                kind=kind,
                mime=getattr(proof, "mime", "image/png"),
                duplicate_of=seen.get(digest),
            )
            seen.setdefault(digest, key)
            originals[key] = data
        self.hashes = seen
        self.images.update(originals)
        self.library.update(entries)
        self.outputs[name] = report

    async def execute(self, name, ctx):
        req = self.request
        base = dict(merchant_name=req.merchant_name, storefront_url=req.storefront_url)
        if name == "website":
            return await explore(Investigation(mode="live", **base), self.nav, ctx)
        if name == "pricing":
            prices = PriceRequest(
                **base,
                mode="manual" if req.competitor_urls else "automatic",
                product_urls=self.products,
                competitor_urls=req.competitor_urls,
            )
            if (
                not self.search
                and prices.mode == "automatic"
                and any(
                    urlsplit(u).hostname in (*CATALOGS, "store.steampowered.com") for u in self.products
                )
            ):
                raise PermissionError
            job = Investigator(prices, ctx, self.provider)
            if not self.replay and not self.search:
                job.sources.query = disabled
            job.search_hint = req.product_identifier
            job.nav = self.nav
            job.sources.keyless_only = self.nav.public
            job.sources.discovery = self.discovery
            return await job.run()
        urls = req.review_urls
        if name == "seller":
            base = dict(
                merchant_name=seller_identity(self.outputs["website"]), storefront_url=self.checkout
            )
            urls = [req.seller_review_url]
        ids = req.screenshot_ids if name == "images" else []
        review = Reviews(
            ReviewRequest(
                **base,
                mode="images" if ids else "manual" if urls else "automatic",
                location=req.location if name != "seller" else None,
                review_urls=[] if ids else urls,
                screenshot_ids=ids,
            )
        )
        review.nav = self.nav
        review.directory_only = self.directory_only
        if name == "reviews" and req.maps_place_id:
            if serp.configured():
                review.maps_place_id = req.maps_place_id
            else:
                self.decisions.append("Maps requested. Configure a free SerpApi key to enable it.")
        review.discover_maps = bool(
            name == "reviews" and req.public_entry and self.search and serp.configured()
            and not market(req.public_entry) and eligible(req.public_entry) and not urls
            and not req.maps_place_id and self.nav.pages is None
            and not any(v.outcome == "private-network" for v in getattr(self.outputs.get("website"), "visits", []))
        )
        review.sources.keyless_only = self.nav.public
        review.sources.discovery = self.discovery
        review.sources.lane = "reviews"
        return await review.run(self.interpreter, context=ctx)

    async def step(self, name, ctx):
        lane = name if name in ("website", "pricing") else "reviews"
        start = perf_counter()
        self.progress(name, "running")
        try:
            async with asyncio.timeout(65 if name == "website" else 85), self.limits.slots[lane]:
                provider = self.interpreter if lane == "reviews" else self.tag
                with model_lane(
                    self.usage, name, provider, self.tag if isinstance(provider, (Local, str)) else None
                ):
                    report, images = await self.execute(name, ctx)
                self.retain(name, report, images)
                if name == "pricing":
                    self.usage.search_calls += len(report.provider_calls)
                    useful = any(
                        p.merchant.evidence_id or retailer_verified(p.merchant) or p.api_only
                        for p in report.products
                    )
                    complete = bool(report.products) and all(
                        p.metrics.median is not None for p in report.products
                    )
                    if report.products and all(
                        p.pricing.coverage == "not_applicable" for p in report.products
                    ):
                        self.progress(name, "not-applicable", "Custom service")
                        return
                elif name == "website":
                    useful = bool(report.evidence)
                    complete = (
                        bool(report.findings)
                        and report.website.coverage == "covered"
                        and report.handoff != "different-seller"
                    )
                else:
                    self.usage.search_calls += sum(a.via == "web-search" for a in report.attempts)
                    useful = bool(report.reviews.written_count)
                    complete = useful and not any(
                        a.incomplete
                        or a.identity in ("different", "uncertain")
                        or a.status in ("captcha", "access-denied")
                        for a in report.attempts
                    )
                self.progress(
                    name,
                    "completed" if complete else "partial" if useful else "unavailable",
                    ""
                    if complete
                    else "Distinct seller responsibilities remain unconfirmed"
                    if name == "website" and report.handoff == "different-seller"
                    else next(iter(report.gaps), "Insufficient evidence"),
                )
        except asyncio.CancelledError:
            self.progress(name, "cancelled")
            raise
        except TimeoutError:
            self.progress(name, "timeout", "Specialist deadline")
        except PermissionError:
            self.progress(name, "unavailable", "Provider disabled")
        except Exception as e:
            self.progress(name, "failed", type(e).__name__)
        finally:
            self.usage.specialist_seconds[name] = round(perf_counter() - start, 3)

    async def coordinate(self, ctx):
        await self.specialists(ctx)
        if self.nav.public:
            await independent(self)

    async def specialists(self, ctx):
        req = self.request
        await self.step("website", ctx)
        site = self.outputs.get("website")
        self.checkout = None
        if site:
            self.checkout = next(
                (
                    v.final_url
                    for v in site.visits
                    if v.purpose == "checkout" and v.outcome == "observed"
                ),
                None,
            )
            if self.nav.public and not self.products:
                self.products = (
                    [req.public_entry]
                    if self.search and independent_catalog(req.public_entry)
                    else list(self.nav.product_urls)
                )
                if self.products:
                    self.decisions.append("Selected supplied page or observed product for pricing.")
            if not self.products and not self.nav.public:
                self.products = [
                    v.final_url
                    for v in site.visits
                    if v.purpose == "product"
                    and v.outcome == "observed"
                    and urlsplit(v.final_url).hostname == urlsplit(req.storefront_url).hostname
                ][:3]
                if self.products:
                    self.decisions.append(
                        "Reused the observed storefront product destination for pricing."
                    )
        if self.nav.public and (
            urlsplit(req.public_entry).hostname in self.nav.blocked or not self.nav.cache
        ):
            if (
                self.search
                and independent_catalog(req.public_entry)
                and not req.competitor_urls
                and site
                and not any(v.outcome == "private-network" for v in site.visits)
            ):
                self.products = [req.public_entry]
                self.decisions.append(
                    "Discovery uses the separate public catalog API. No storefront retry."
                )
                await self.step("pricing", ctx)
            elif (
                req.business_type in ("service", "subscription")
                and not self.products
                and not req.product_identifier
            ):
                self.progress(
                    "pricing", "not-applicable", "No standardized item in the declared service scope"
                )
            else:
                self.progress("pricing", "unavailable", "Stopped at storefront access checks")
            # A failure on the primary origin does not disable a separate source.
            private = any(v.outcome == "private-network" for v in getattr(site, "visits", []))
            if (
                req.review_urls
                and not private
                and not market(req.public_entry)
                and all(domain(u) != self.nav.primary for u in req.review_urls)
            ):
                await self.step("reviews", ctx)
            elif (
                self.search
                and eligible(req.public_entry)
                and (not denied(req.public_entry) or req.maps_place_id or (serp.configured() and not market(req.public_entry)))
                and not req.review_urls
                and not private
                and self.nav.pages is None
            ):
                self.directory_only = True
                self.decisions.append(
                    "Discovery restricted to an independent directory record. No storefront retry."
                )
                await self.step("reviews", ctx)
            else:
                self.progress("reviews", "unavailable", "Stopped at storefront access checks")
            return
        service_page = (
            self.nav.public
            and not self.products
            and site
            and any(f.field in ("recurring_charge", "renewal", "cancellation") for f in site.findings)
            and not any(v.purpose == "product" for v in site.visits)
        )
        price = (
            bool(self.products)
            or req.business_type not in ("service", "subscription")
            and not service_page
        )
        if not price:
            self.progress(
                "pricing", "not-applicable", "No standardized item in the declared service scope"
            )
        actions = ["reviews"] + (["pricing"] if price else [])
        options = []
        if site and site.handoff == "different-seller" and seller_identity(site) and self.checkout:
            if req.seller_review_url:
                options.append("check-seller")
            else:
                self.decisions.append(
                    "Seller differs. Request a separately approved review listing before attribution."
                )
        if req.screenshot_ids:
            options.append("check-images")
        if price:
            options.append("verify-price")
        options.append("none")
        facts = sorted(set(f.field for f in site.findings)) if site else []
        default = Plan(
            first="reviews",
            follow_up=options[0],
            focus="terms" if "return_days" in facts else "identity",
        )
        self.plan = (
            await advise(
                self,
                "plan",
                dict(first=actions, follow_up=options),
                dict(
                    fields=facts,
                    handoff=site.handoff if site else "unknown",
                    actions=actions,
                    allowed_followups=options,
                ),
            )
            or default
        )
        actions.sort(key=lambda k: k != self.plan.first)
        async with asyncio.TaskGroup() as group:
            for name in actions:
                group.create_task(self.step(name, ctx))
        # A single additional source pass. Never merge a different seller into the general sample.
        choices = [x for x in options if x in ("check-images", "check-seller")]
        if choices:
            chosen = self.plan.follow_up if self.plan.follow_up in choices else choices[0]
            self.decisions.append("Separate follow-up: " + chosen)
            await self.step("seller" if chosen == "check-seller" else "images", ctx)
            if len(choices) > 1:
                self.decisions.append("Additional evidence deferred by single follow-up budget.")
        if (p := self.outputs.get("pricing")) and any(x.metrics.review_price for x in p.products):
            self.decisions.append(
                "Rechecked seller, condition and restrictions on the price outlier against retained offers."
            )

    async def finish(self):
        self.usage.documents = self.nav.attempts
        self.usage.reused = (
            self.nav.cache_hits if self.nav.public else max(0, len(self.nav.sent) - self.nav.attempts)
        )
        if self.nav.public:
            self.decisions.extend(sorted(self.nav.render_notes))
            self.decisions.append(
                f"Network budget used: {self.nav.requests} GETs including policy checks, {self.nav.assets} assets, {len(self.nav.dynamic)} script-rendered URLs."
            )
            if self.nav.name:
                self.decisions.append("Storefront site name: " + self.nav.name)
        if self.discovery:
            self.decisions.extend(self.discovery.trace)
            self.usage.search_calls = sum(
                1
                for s in self.discovery.trace
                if any(" " + v + " " in s for v in ("exa", "tavily-public", "tavily-keyed"))
                and not s.endswith("provider-paused")
            )
            self.usage.search_calls += sum(
                s.startswith("Discovery SerpApi") for s in self.discovery.trace
            )
            if "reviews" in self.outputs:
                self.usage.search_calls += sum(
                    a.via in ("mangrove", "serpapi-maps", "maps-identity") for a in self.outputs["reviews"].attempts
                )
            if "pricing" in self.outputs:
                self.usage.search_calls += sum(
                    "tavily.com" not in u and "exa.ai" not in u
                    for u in self.outputs["pricing"].provider_calls
                )
        if not self.outputs:
            self.run.status = "failed"
            self.run.error = "No specialist returned a report"
            return
        result = await synthesize(self)
        if self.nav.public:
            result.acquisition = summarize(self)
        self.run.result = result
        self.run.status = (
            "completed"
            if all(p.state in ("completed", "not-applicable") for p in self.run.progress.values())
            else "partial"
        )
        Run.model_validate(self.run.model_dump())

    async def investigate(self):
        self.run.status = "running"
        with model_lane(self.usage, "master"):
            pass
        start = perf_counter()
        try:
            try:
                async with (
                    asyncio.timeout(self.timeout),
                    browser(self.limits, self.nav if self.nav.public else None) as ctx,
                ):
                    await self.coordinate(ctx)
            except TimeoutError:
                self.decisions.append("Overall time budget reached.")
                self.model = None
                for name, p in self.run.progress.items():
                    if p.state in ("cancelled", "running", "queued"):
                        self.progress(name, "timeout")
            if self.model and perf_counter() - start + 25 >= self.timeout:
                self.model = None
                self.decisions.append("Insufficient remaining time for model synthesis.")
            await self.finish()
        except asyncio.CancelledError:
            self.run.status = "cancelled"
            self.run.result = None
            self.images.clear()
            raise
        except Exception as e:
            self.run.status = "failed"
            self.run.error = type(e).__name__
            self.run.result = None
            self.images.clear()
        finally:
            for name, p in self.run.progress.items():
                if p.state in ("running", "queued"):
                    self.progress(name, "cancelled" if self.run.status == "cancelled" else "failed")
            self.usage.seconds = round(perf_counter() - start, 3)
            self.run.updated_at = now()
        return self.run, self.images
