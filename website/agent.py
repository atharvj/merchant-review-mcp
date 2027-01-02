"""A bounded, evidence-driven website specialist."""

import asyncio
import os
import re
from datetime import datetime, timezone
from hashlib import sha256
from typing import Literal, Self
from urllib.parse import urlsplit
from uuid import UUID, uuid4

from playwright.async_api import Error as BrowserError
from playwright.async_api import async_playwright
from pydantic import model_validator

from capture.merchant_capture import PROJECT_DIR
from review_api.contract import ID, Model, Observation, Section, Text, Timestamp
from review_api.telemetry import configured
from website.urls import URL, Evidence

from .browser import render
from .fixtures import CASES, ROOT, pages
from .navigation import Navigator, Visit
from .planner import clarify, prioritize
from .policy import REQUIRED, Comparison, Finding, compare

MAX_PAGES = 12
ORDER = (
    "product",
    "storefront",
    "returns",
    "checkout",
    "terms",
    "subscription",
    "shipping",
    "contact",
    "privacy",
    "about",
)


class Investigation(Model):
    mode: Literal["live", "replay"]
    merchant_name: Text
    storefront_url: URL
    case_id: str | None = None

    @model_validator(mode="after")
    def explicit(self) -> Self:
        if self.mode == "replay":
            if (
                self.case_id not in CASES
                or self.storefront_url != ROOT
                or self.merchant_name != "Larkspur Demo Shop"
            ):
                raise ValueError("Replay requires a known synthetic merchant and scenario")
        elif self.case_id is not None:
            raise ValueError("Live mode does not accept scenarios")
        return self


def synthetic(case):
    return Investigation(
        mode="replay", case_id=case, merchant_name="Larkspur Demo Shop", storefront_url=ROOT
    )


class WebsiteReport(Model):
    run_id: UUID
    created_at: Timestamp
    request: Investigation
    reasoning: str
    website: Section
    visits: list[Visit]
    findings: list[Finding]
    destination_domain: str | None
    handoff: Literal[
        "unresolved", "hosted-payment", "marketplace", "different-seller", "same-seller", "unknown"
    ]
    comparison: Comparison
    gaps: list[str]
    questions: list[str]
    evidence: dict[ID, Evidence]

    @model_validator(mode="after")
    def references(self) -> Self:
        keys = {key for visit in self.visits for key in visit.evidence_ids}
        if keys != set(self.evidence):
            raise ValueError("Orphaned evidence")
        for key, evidence in self.evidence.items():
            if (
                not evidence.image
                or evidence.image.original != key
                or evidence.capture_status != "observed"
            ):
                raise ValueError("Missing original image")
        for row in self.findings:
            if row.evidence_id not in keys:
                raise ValueError("Finding without evidence")
        for row in [self.comparison, *self.website.observations]:
            if not set(row.evidence_ids) <= keys:
                raise ValueError("Unknown comparison or observation reference")
        return self


def identify(facts, destination):
    if not destination:
        return "unresolved"
    sellers = [
        {row.value.casefold() for row in facts if row.side == side and row.field == "seller"}
        for side in ("storefront", "destination")
    ]
    if len(sellers[0]) == len(sellers[1]) == 1 and sellers[0] != sellers[1]:
        return "different-seller"
    fields = {row.field for row in facts if row.side == "destination"}
    if "marketplace" in fields:
        return "marketplace"
    if "processor" in fields:
        return "hosted-payment"
    return "same-seller" if len(sellers[0]) == 1 and sellers[0] == sellers[1] else "unknown"


async def investigate(request: Investigation):
    """Return a validated specialist result and its original PNGs, with no file paths."""
    navigator = Navigator(
        request.storefront_url, pages(request.case_id) if request.mode == "replay" else None
    )
    os.environ.setdefault("PLAYWRIGHT_BROWSERS_PATH", str(PROJECT_DIR / ".playwright-browsers"))
    async with async_playwright() as driver:
        browser = await driver.chromium.launch(headless=True, timeout=15000)
        try:
            context = await browser.new_context(
                viewport={"width": 1280, "height": 900},
                accept_downloads=False,
                java_script_enabled=False,
                offline=True,
                service_workers="block",
            )
            await context.route("**/*", lambda route: route.abort())
            await context.route_web_socket("**/*", lambda socket: socket.close())
            return await explore(request, navigator, context)
        finally:
            await browser.close()


async def explore(request, navigator, context):
    pending = {("storefront", "storefront"): (request.storefront_url, None, None)}
    if navigator.public:
        direct = (
            navigator.entry
            if navigator.entry != request.storefront_url
            else next(iter(navigator.product_urls), None)
        )
        if direct:
            pending[("storefront", "product")] = (direct, None, None)
    attempted, visits, findings, gaps = set(), [], [], []
    evidence, images = {}, {}
    destination = None
    interactive = False
    reasoning = "deterministic"
    planned = False
    try:
        async with asyncio.timeout(50):
            while pending and len(visits) < MAX_PAGES:
                if visits:
                    # Follow product-specific links first. Fill remaining policy gaps on each side.
                    key = min(pending, key=lambda k: (ORDER.index(k[1]), k[0] != "storefront"))
                else:
                    key = (
                        ("storefront", "product")
                        if navigator.public and ("storefront", "product") in pending
                        else ("storefront", "storefront")
                    )
                if (
                    not planned
                    and navigator.pages is None
                    and request.mode == "live"
                    and len(pending) > 1
                    and (("storefront", "product") in attempted or ("storefront", "product") not in pending)
                ):
                    planned = True
                    choice, reasoning = await prioritize(sorted({k[1] for k in pending}), findings)
                    key = next((k for k in pending if k[1] == choice), key)
                side, purpose = key
                url, origin, label = pending.pop(key)
                if navigator.public and any(v.target == url for v in visits):
                    continue
                attempted.add(key)
                visit, body = await navigator.visit(purpose, url, origin)
                visit.side, visit.link_text = side, label
                visits.append(visit)
                result = None
                if body is not None:
                    try:
                        result = await render(context, visit, body, side, images, evidence, len(visits))
                    except BrowserError:
                        visit.outcome = "render-error"
                if visit.outcome != "observed":
                    gaps.append(f"{purpose}: {visit.outcome}")
                if not result:
                    if visit.outcome in ("access-denied", "captcha", "login_required", "access_denied"):
                        # Never continue to a challenged host.
                        host = urlsplit(visit.final_url or visit.target).hostname
                        navigator.blocked.add(host)
                        pending = {
                            k: v for k, v in pending.items() if not v[0] or urlsplit(v[0]).hostname != host
                        }
                    continue
                if navigator.public and purpose == "product" and visit.evidence_ids:
                    if not navigator.product_urls:
                        navigator.product_urls = [url]
                if purpose == "checkout":
                    destination = urlsplit(visit.final_url).hostname
                findings.extend(result.facts)
                interactive |= result.interactive
                for kind, href, text in result.links:
                    if side == "destination" and kind not in (
                        "terms",
                        "returns",
                        "subscription",
                        "shipping",
                    ):
                        continue
                    if kind in ("checkout", "product") and purpose not in ("product", "storefront"):
                        continue
                    lane = "destination" if kind == "checkout" else side
                    candidate = (lane, kind)
                    if navigator.public and (
                        any(v.target == href for v in visits)
                        or kind == "product"
                        and navigator.product_urls
                    ):
                        continue
                    if candidate in attempted or href == visit.final_url:
                        continue
                    # Prefer an explicit contact page over generic "support us" links.
                    if kind == "contact" and navigator.public:
                        if re.search(r"/(?:donate|fundrais|giving|volunteer)", urlsplit(href).path, re.I):
                            continue
                        if re.search(r"/contact(?:[-/_.]|$)", urlsplit(href).path, re.I):
                            pending[candidate] = (href, visit.final_url, text)
                            continue
                    if candidate not in pending or purpose == "product":
                        pending[candidate] = (href, visit.final_url, text)
            if pending:
                gaps.append("Page budget reached.")
    except TimeoutError:
        gaps.append("Investigation timed out.")
    if interactive and not destination:
        gaps.append("Interactive checkout requires an approved operator screenshot.")
    for kind in (*REQUIRED, "product", "checkout"):
        if not any(v.purpose == kind for v in visits):
            gaps.append(f"{kind}: not found on the pages checked")
    if any(f.field in ("recurring_charge", "renewal") for f in findings) and not any(
        f.field == "cancellation" for f in findings
    ):
        gaps.append("Cancellation procedure not found on the pages checked.")
    comparison = compare(findings)
    handoff = identify(findings, destination)
    questions = []
    ambiguous = next((f for f in findings if f.field == "uncertain_terms"), None)
    if ambiguous and navigator.pages is None and request.mode == "live" and configured():
        question, method = await clarify(ambiguous)
        if question:
            questions.append(question)
            reasoning = method + "-clarification"
    if comparison.outcome != "consistent":
        questions.append("Which terms apply to this item and who handles refunds?")
    if comparison.outcome == "unresolved":
        gaps.append(comparison.reason)
    if handoff in ("unknown", "unresolved", "different-seller"):
        questions.append("Who sells and fulfills this order?")
    observations = [
        Observation(kind="observed_fact", text=f.excerpt, evidence_ids=[f.evidence_id]) for f in findings
    ]
    if comparison.outcome != "unresolved":
        observations.append(
            Observation(kind="interpretation", text=comparison.reason, evidence_ids=comparison.evidence_ids)
        )
    if not observations:
        gaps.append("No supported policy findings on the pages checked.")
    section = Section(
        coverage=("limited" if gaps else "covered") if observations else "unverified",
        reason_codes=["coverage-gaps"] if gaps else ["pages-checked"],
        observations=observations,
    )
    report = WebsiteReport(
        run_id=uuid4(),
        request=request,
        created_at=datetime.now(timezone.utc),
        reasoning=reasoning,
        website=section,
        findings=findings,
        comparison=comparison,
        destination_domain=destination,
        handoff=handoff,
        visits=visits,
        questions=questions,
        gaps=gaps,
        evidence=evidence,
    )
    for key, row in report.evidence.items():
        if sha256(images[key]).hexdigest() != row.image.sha256:
            raise ValueError("Image integrity failure")
    return report, images
