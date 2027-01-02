"""Bounded review investigation. All network decisions use operator policy and fixed queries."""

import asyncio
import json
import os
from datetime import datetime, timezone
from hashlib import sha256
from time import perf_counter
from urllib.parse import urlsplit
from uuid import uuid4

from playwright.async_api import Error as BrowserError
from playwright.async_api import async_playwright

from capture.merchant_capture import PROJECT_DIR, inspect_page
from pricing.agent import ERRORS, provider_issue
from pricing.providers import Sources
from website.browser import document
from website.navigation import Navigator, public_url
from website.public import denied
from website.urls import site

from .browser import collect, host, normalized
from .interpret import Local, interpret, rules
from .ocr import ingest
from .report import aggregate, deduplicate, third_party
from .schema import Attempt, Report, Request


def configured_indexes():
    try:
        items = json.loads(os.getenv("REVIEW_INDEX_URLS", "[]"))
        return [u for u in items[:2] if public_url(u)] if isinstance(items, list) else []
    except ValueError:
        return []


class Investigation:
    def __init__(self, req):
        self.req = req
        self.start = perf_counter()
        self.images, self.evidence = {}, {}
        self.attempts, self.records, self.gaps = [], [], []
        self.visited = set()
        self.directory_only = False
        self.maps_place_id = None
        self.discover_maps = False
        pages = None
        if req.mode == "replay":
            from .fixtures import pages_for

            pages = pages_for(req.case_id)
        self.nav = Navigator(req.storefront_url, pages)
        self.sources = Sources(None, {}, {})

    async def visit(self, ctx, url, via, sample="general"):
        if (
            url in self.visited
            or len(self.visited) >= (8 if self.nav.public else 6)
            or len(self.images) >= 9
        ):
            return []
        self.visited.add(url)
        purpose = "storefront" if via == "storefront" else "reviews"
        visit, body = await self.nav.visit(purpose, url)
        row = Attempt(via=via, url=url, visit=visit, status=visit.outcome, sample=sample)
        self.attempts.append(row)
        try:
            if body and via == "directory-index":
                async with document(ctx, visit, body) as page:
                    status, _ = await inspect_page(page, 200)
                    if status != "useful_content":
                        row.status = status
                        return []
                    links = await page.evaluate("""() => [...document.links].filter(a=>a.checkVisibility() &&
                       !a.closest('article[data-review],blockquote,.review,[itemprop=reviewBody],[data-review-body],[data-review-id],.testimonial')).slice(0,1500).map(a=>[a.href,a.innerText.slice(0,120)])""")
                    name = normalized(self.req.merchant_name or "")
                    hits = {
                        u
                        for u, title in links
                        if name
                        and public_url(u)
                        and host(u) == host(url)
                        and (
                            normalized(title) == name or (" " + name + " ") in " " + normalized(u) + " "
                        )
                    }
                    row.status = "listing-discovered" if len(hits) == 1 else "no-unique-listing"
                    return sorted(hits) if len(hits) == 1 else []
            if body:
                return await collect(ctx, self.req, row, body, self.records, self.evidence, self.images)
            return []
        except (BrowserError, ValueError, TypeError, LookupError):
            row.status = "unreadable-document"
            return []
        finally:
            if row.status in ("access-denied", "captcha", "access_denied", "login_required"):
                self.nav.blocked.add(urlsplit(visit.final_url or url).hostname)
            if row.status not in ("written", "listing-discovered"):
                self.gaps.append(f"{via}: {row.status}")
            if row.incomplete:
                self.gaps.append(f"{row.incomplete} incomplete or uncaptured review nodes.")

    async def search(self, ctx):
        if self.req.mode != "automatic" or not (
            self.nav.search if self.nav.public else os.getenv("REVIEW_WEB_SEARCH") == "1"
        ):
            return
        terms = (
            (self.nav.name if self.nav.public else None)
            or self.req.merchant_name
            or host(self.req.storefront_url)
        )
        query = " ".join(x for x in (terms, self.req.location, "customer reviews") if x)[:140]
        if any(x in query.casefold() for x in ("@", "token", "secret", "password", "://")):
            self.gaps.append("Unsafe discovery terms withheld.")
            return
        general = [r for r in self.records if r.status == "included" and not third_party(r.body)]
        independent = any(r.kind in ("independent-directory", "marketplace-seller") for r in general)
        prompts = [] if independent else [(query, "general")]
        if any(a.identity == "uncertain" for a in self.attempts):
            prompts.append((host(self.req.storefront_url) + " " + query, "general"))
        refund = {normalized(r.body) for r in general if any("refund" in k for k in rules(r.body)[0])}
        if len(refund) >= 2:
            prompts.append((query + " refunds", "targeted"))
        for terms, sample in prompts[:2]:
            if len(self.visited) >= (8 if self.nav.public else 6):
                break
            attempt = Attempt(via="web-search", sample=sample)
            self.attempts.append(attempt)
            try:
                rows = await self.sources.web_results(terms)
            except ERRORS as exc:
                attempt.status = provider_issue(exc)
                self.gaps.append("Search stopped: " + attempt.status)
                break
            leads = [self.nav.normalize(r.get("url")) for r in rows if isinstance(r, dict)]
            attempt.status = "leads" if any(leads) else "no-safe-leads"
            eligible = []
            for link in leads:
                reason = self.nav.refusal(link, "reviews") if link else "unsafe-link"
                if link in self.visited or link in eligible:
                    reason = "duplicate"
                if reason:
                    if reason == "host-stopped":
                        self.attempts.append(
                            Attempt(via="search-lead", url=link, sample=sample, status=reason)
                        )
                    attempt.signals.append(f"Skipped {host(link) if link else 'link'} ({reason})")
                    continue
                eligible.append(link)
            ordered = sorted(eligible, key=lambda u: site(u) == site(self.req.storefront_url))
            attempt.signals.append(f"{len(ordered)} eligible of {len(rows)} results")
            for link in ordered[:4]:
                if self.nav.public and site(link) == self.nav.primary:
                    continue
                await self.visit(ctx, link, "search-lead", sample)

    async def browse(self, ctx):
        if self.maps_place_id and self.nav.public and self.nav.search and self.nav.pages is None:
            from .maps import collect
            from pricing.serp import ENDPOINT

            self.sources.calls.append(ENDPOINT)
            await collect(ctx, self, self.maps_place_id)
        if self.req.mode == "manual":
            for url in self.req.review_urls:
                await self.visit(ctx, url, "manual-url")
            return
        if self.nav.public and self.nav.search and self.nav.pages is None:
            from .open_data import API, lookup, subject_for

            if (
                self.directory_only or not self.nav.refusal(self.req.storefront_url, "storefront")
            ) and not self.maps_place_id:
                subject = subject_for(self.req)
                if subject and not denied(self.req.storefront_url):
                    self.sources.calls.append(API)
                    await lookup(ctx, self, subject)
        if self.discover_maps and not self.records:
            from .maps import discover

            await discover(ctx, self)
        if self.directory_only:
            self.gaps.append("Storefront access stopped. Only independent API evidence considered.")
            return
        links = await self.visit(ctx, self.req.storefront_url, "storefront")
        if self.nav.public:
            links.extend(self.nav.review_links)
            if self.nav.entry != self.req.storefront_url:
                links.extend(await self.visit(ctx, self.nav.entry, "linked"))
            if self.nav.pages is None:
                await self.search(ctx)
        for url in sorted(
            set(links) - self.visited, key=lambda u: (bool(self.nav.refusal(u, "reviews")), u)
        )[:3]:
            await self.visit(ctx, url, "linked")
        if self.req.mode == "automatic" and not self.nav.public and self.nav.pages is None:
            for index in configured_indexes():
                for target in await self.visit(ctx, index, "directory-index"):
                    await asyncio.sleep(1.1)
                    await self.visit(ctx, target, "directory-link")
        if not self.nav.public and self.nav.pages is None:
            await self.search(ctx)

    async def run(self, provider, *, context=None):
        try:
            async with asyncio.timeout(65):
                if self.req.mode == "images":
                    for identifier in self.req.screenshot_ids:
                        row = Attempt(via="approved-image")
                        self.attempts.append(row)
                        await ingest(
                            self.req.merchant_name,
                            identifier,
                            row,
                            self.records,
                            self.evidence,
                            self.images,
                        )
                        if row.status != "written":
                            self.gaps.append(row.status)
                elif context is not None:
                    await self.browse(context)
                else:
                    os.environ.setdefault(
                        "PLAYWRIGHT_BROWSERS_PATH", str(PROJECT_DIR / ".playwright-browsers")
                    )
                    async with async_playwright() as driver:
                        browser = await driver.chromium.launch(timeout=15000)
                        try:
                            ctx = await browser.new_context(
                                viewport={"width": 1280, "height": 900},
                                offline=True,
                                java_script_enabled=False,
                                service_workers="block",
                                accept_downloads=False,
                            )
                            await ctx.route("**/*", lambda route: route.abort())
                            await ctx.route_web_socket("**/*", lambda socket: socket.close())
                            await self.browse(ctx)
                        finally:
                            await browser.close()
        except TimeoutError:
            self.gaps.append("Investigation time limit reached.")
        deduplicate(self.records, self.evidence)
        budget = 2
        for row in self.records:
            if row.status == "included":
                assisted = (
                    provider
                    if budget
                    and self.req.mode != "replay"
                    and row.origin in ("browser-text", "api-text")
                    else None
                )
                if assisted:
                    budget -= 1
                # Only use the domain label when the directory subject matched
                # that exact origin. An arbitrary supplied name is insufficient.
                label = None
                if row.origin == "api-text" and self.req.storefront_url and not self.req.location:
                    domain = site(self.req.storefront_url).split(".")[0]
                    if domain == (self.req.merchant_name or "").casefold():
                        label = domain
                try:
                    await asyncio.wait_for(interpret(row, assisted, merchant=label), 10)
                except TimeoutError:
                    await interpret(row, merchant=label)
                    row.method = "rules-model-timeout"
        summary, section = aggregate(self.records, self.evidence)
        for key, proof in self.evidence.items():
            if sha256(self.images[key]).hexdigest() != proof.image.sha256:
                raise ValueError("Image checksum mismatch")
        if not any(r.kind == "independent-directory" and r.status == "included" for r in self.records):
            self.gaps.append("No corroborating independent directory sample.")
        report = Report(
            run_id=uuid4(),
            created_at=datetime.now(timezone.utc),
            request=self.req,
            attempts=self.attempts,
            reviews=section,
            records=self.records,
            summary=summary,
            evidence=self.evidence,
            gaps=self.gaps,
            limitations=[
                "Small observed sample. Allegations are unverified. No population rate or trend inferred.",
                "General counts exclude targeted follow-ups. Merchant-selected quotes may be biased.",
                "Isolated page rendering omits scripts and remote assets. Missing or blocked pages are unknown.",
                "Unclassified text can contain missed complaints. Check transcripts against the original image.",
            ],
            seconds=round(perf_counter() - self.start, 3),
            requests=len(self.nav.sent) + len(self.sources.calls),
        )
        return report, self.images


async def investigate(request: Request, provider=None):
    if provider is None and os.getenv("REVIEWS_LOCAL_MODEL") == "1" and os.getenv("WEBSITE_LOCAL_MODEL"):
        provider = Local()
    return await Investigation(request).run(provider)
