"""Version two report contracts. Nested source keys resolve through the run-local index."""

from typing import Annotated, Literal
from urllib.parse import urlsplit
from uuid import UUID

from pydantic import BeforeValidator, Field, model_validator

from pricing.agent import PriceReport
from review_api.contract import ID, Model, Text, Timestamp
from review_api.telemetry import Inference
from reviews.schema import ROOT, SHOP
from reviews.schema import Report as ReviewReport
from website.agent import WebsiteReport
from website.navigation import public_url
from website.urls import URL, canonical

from .acquisition import Acquisition, clean, market
from .fixtures import CASES, OTHER

InputLink = Annotated[URL, BeforeValidator(canonical)]


class Hints(Model):
    maps_place_id: str | None = Field(
        None,
        pattern=r"^(?:[A-Za-z0-9_-]{10,100}|0x[0-9a-f]{1,16}:0x[0-9a-f]{1,16})$",
        exclude_if=lambda v: v is None,
    )
    product_identifier: str | None = Field(
        None,
        max_length=90,
        pattern=r"^[A-Za-z0-9][A-Za-z0-9 ._+-]{1,89}$",
        exclude_if=lambda v: v is None,
    )
    seller_identifier: str | None = Field(
        None,
        max_length=64,
        pattern=r"^[A-Za-z0-9][A-Za-z0-9 ._-]{1,63}$",
        exclude_if=lambda v: v is None,
    )

    @model_validator(mode="after")
    def safe_hints(self):
        if not all(
            clean(v) for v in (self.product_identifier, self.seller_identifier, self.maps_place_id) if v
        ):
            raise ValueError("Use only public identifiers")
        return self


class UrlInput(Hints):
    url: InputLink
    merchant_name: Text | None = None
    location: Text | None = None
    business_type: Literal["unknown", "retail", "subscription", "service"] = "unknown"
    product_urls: list[InputLink] = Field(default_factory=list, max_length=3)
    competitor_urls: list[InputLink] = Field(default_factory=list, max_length=8)
    review_urls: list[InputLink] = Field(default_factory=list, max_length=5)
    search: bool = True

    @model_validator(mode="after")
    def read_only(self):
        from website.public import denied

        if self.maps_place_id and not self.merchant_name:
            raise ValueError("Supply the exact business name")
        for url in (self.url, *self.product_urls, *self.competitor_urls, *self.review_urls):
            if denied(url) == "unsafe-action":
                raise ValueError("Choose a read-only product, store or review page")
        return self

    def expand(self):
        p = urlsplit(self.url)
        labels = p.hostname.removeprefix("www.").split(".")
        name = (
            labels[0]
            if len(labels) < 3 or labels[0] not in ("shop", "store", "us", "uk", "en")
            else labels[1]
        )
        return Request(
            public_entry=self.url,
            maps_place_id=self.maps_place_id,
            product_identifier=self.product_identifier,
            seller_identifier=self.seller_identifier,
            search=self.search,
            merchant_name=self.merchant_name or name.replace("-", " ").title(),
            storefront_url=f"https://{p.hostname}/",
            location=self.location,
            business_type=self.business_type,
            product_urls=self.product_urls,
            competitor_urls=self.competitor_urls,
            review_urls=self.review_urls,
        )


class Request(Hints):
    # Keep legacy v2 requests byte-for-field compatible when echoed by HTTP and MCP.
    public_entry: URL | None = Field(default=None, exclude_if=lambda value: value is None)
    search: bool = Field(default=False, exclude_if=lambda value: not value)
    mode: Literal["live", "replay"] = "live"
    merchant_name: Text
    storefront_url: URL
    location: Text | None = None
    business_type: Literal["unknown", "service", "retail", "subscription"] = "unknown"
    case_id: ID | None = None
    product_urls: list[URL] = Field(default_factory=list, max_length=3)
    competitor_urls: list[URL] = Field(default_factory=list, max_length=8)
    review_urls: list[URL] = Field(default_factory=list, max_length=5)
    screenshot_ids: list[ID] = Field(default_factory=list, max_length=4)
    seller_review_url: URL | None = None

    @model_validator(mode="after")
    def scope(self):
        if self.mode == "replay":
            if self.case_id not in CASES or self != replay(self.case_id, validate=False):
                raise ValueError("Use the exact synthetic request")
        elif self.case_id:
            raise ValueError("Unexpected case")
        if self.public_entry and (
            self.mode != "live"
            or urlsplit(self.public_entry).hostname != urlsplit(self.storefront_url).hostname
        ):
            raise ValueError("Invalid public entry")
        if self.maps_place_id and (
            not self.public_entry or not self.location or market(self.public_entry) or not self.search
        ):
            raise ValueError("Maps requires a non-marketplace merchant, address and search")
        if self.seller_identifier and not (self.public_entry and market(self.public_entry)):
            raise ValueError("Seller hint requires a marketplace URL")
        if (self.search or self.product_identifier) and not self.public_entry:
            raise ValueError("Search option requires public URL mode")
        urls = [self.storefront_url, *self.product_urls, *self.competitor_urls, *self.review_urls]
        if self.seller_review_url:
            urls.append(self.seller_review_url)
        if any(not public_url(u) for u in urls) or any(
            urlsplit(u).hostname != urlsplit(self.storefront_url).hostname for u in self.product_urls
        ):
            raise ValueError("Invalid scope")
        return self


def replay(case, validate=True):
    return (Request if validate else Request.model_construct)(
        mode="replay",
        case_id=case,
        merchant_name=SHOP,
        storefront_url=ROOT,
        location="Oak Hill",
        business_type="service"
        if case == "service"
        else "subscription"
        if case == "subscription"
        else "unknown",
        seller_review_url=OTHER if case == "seller" else None,
    )


class Progress(Model):
    state: Literal[
        "queued",
        "running",
        "completed",
        "partial",
        "unavailable",
        "not-applicable",
        "failed",
        "cancelled",
        "timeout",
    ] = "queued"
    detail: str = ""


class Entry(Model):
    specialist: Literal["website", "pricing", "reviews", "seller", "images"]
    local_id: ID
    source_url: URL
    final_url: URL | None
    captured_at: Timestamp
    sha256: str = Field(pattern="^[a-f0-9]{64}$")
    kind: Literal["browser", "operator", "api"]
    mime: Literal["image/png", "image/jpeg"]
    duplicate_of: ID | None = None


class Citation(Model):
    evidence_id: ID
    review_id: str
    quote: str = Field(min_length=1, max_length=4000)
    role: Literal["support", "counter"]


class Relationship(Model):
    citations: list[Citation] = []
    code: ID
    title: Text
    explanation: Text
    basis: Literal[
        "merchant-statements",
        "customer-allegations",
        "observed-prices",
        "potential-contradiction",
        "positive-evidence",
        "open-question",
    ]
    relevance: Text
    evidence_ids: list[ID] = Field(min_length=1)
    counterevidence: list[ID] = []
    limitation: Text
    question: Text


class Plan(Model):
    first: Literal["pricing", "reviews"]
    follow_up: Literal["check-seller", "check-images", "verify-price", "none"]
    focus: Literal["identity", "terms", "price", "fulfillment"]


class Synthesis(Model):
    lead: ID
    evidence_ids: list[ID] = Field(min_length=1, max_length=12)
    question_for: ID
    connect_to: ID | None = None


class Usage(Model):
    models: dict[str, Inference] = {}
    specialist_seconds: dict[str, float] = {}
    documents: int = 0
    reused: int = 0
    search_calls: int = 0
    model_attempts: int = 0
    model_accepted: list[str] = []
    mode: Literal["deterministic", "local-assisted", "fallback"] = "deterministic"
    seconds: float = 0


class Result(Model):
    acquisition: Acquisition | None = Field(None, exclude_if=lambda v: v is None)
    environment: Literal["synthetic", "live"]
    seller: Text | None
    checkout: URL | None
    identity_basis: list[str]
    executive_summary: str
    coverage: dict[str, str]
    limitations: list[str]
    questions: list[str]
    decisions: list[str]
    plan: Plan
    synthesis: Synthesis | None = None
    website: WebsiteReport | None = None
    pricing: PriceReport | None = None
    reviews: ReviewReport | None = None
    seller_reviews: ReviewReport | None = None
    approved_images: ReviewReport | None = None
    relationships: list[Relationship]
    evidence: dict[ID, Entry]
    usage: Usage


class Run(Model):
    schema_version: Literal["2.0"] = "2.0"
    run_id: UUID
    request: Request
    created_at: Timestamp
    updated_at: Timestamp
    status: Literal["queued", "running", "completed", "partial", "failed", "cancelled"] = "queued"
    progress: dict[str, Progress]
    result: Result | None = None
    error: str | None = None

    @model_validator(mode="after")
    def integrity(self):
        if (self.status in ("completed", "partial")) != bool(self.result):
            raise ValueError("Run state mismatch")
        if not self.result:
            return self
        if (self.request.mode == "replay") != (self.result.environment == "synthetic"):
            raise ValueError("Environment mismatch")
        library = self.result.evidence
        if set(library) != {
            key_for(self, n, k) for n, p in parts(self.result).items() if p for k in p.evidence
        }:
            raise ValueError("Extraneous or missing evidence")
        if self.result.coverage != {k: v.state for k, v in self.progress.items()}:
            raise ValueError("Inconsistent coverage")
        if self.result.synthesis:
            proposal = self.result.synthesis
            codes = {f.code: f for f in self.result.relationships}
            if (
                proposal.lead not in codes
                or proposal.question_for not in codes
                or (
                    proposal.connect_to is not None
                    and (proposal.connect_to not in codes or proposal.connect_to == proposal.lead)
                )
                or set(codes[proposal.lead].evidence_ids) != set(proposal.evidence_ids)
            ):
                raise ValueError("Unverified synthesis")
        for key, entry in library.items():
            if key != key_for(self, entry.specialist, entry.local_id):
                raise ValueError("Wrong run")
            if entry.duplicate_of and (
                entry.duplicate_of not in library or library[entry.duplicate_of].sha256 != entry.sha256
            ):
                raise ValueError("Invalid duplicate")
        for name, part in parts(self.result).items():
            if not part:
                continue
            if name != "seller" and (
                part.request.merchant_name != self.request.merchant_name
                or part.request.storefront_url != self.request.storefront_url
            ):
                raise ValueError("Merchant mismatch")
            for k, proof in part.evidence.items():
                ref = library.get(key_for(self, name, k))
                if (
                    not ref
                    or ref.sha256 != proof.image.sha256
                    or ref.source_url != proof.source_url
                    or ref.final_url != proof.final_url
                ):
                    raise ValueError("Source mismatch")
        for finding in self.result.relationships:
            for c in finding.citations:
                keys = finding.evidence_ids if c.role == "support" else finding.counterevidence
                if (
                    c.evidence_id not in keys
                    or not self.result.reviews
                    or not any(
                        row.review_id == c.review_id
                        and row.body == c.quote
                        and row.status == "included"
                        and row.sample == "general"
                        and key_for(self, "reviews", row.evidence_id) == c.evidence_id
                        for row in self.result.reviews.records
                    )
                ):
                    raise ValueError("Invalid review citation")
            if not set(finding.evidence_ids + finding.counterevidence) <= library.keys():
                raise ValueError("Unknown reference")
        return self


def parts(result):
    return dict(
        website=result.website,
        pricing=result.pricing,
        reviews=result.reviews,
        seller=result.seller_reviews,
        images=result.approved_images,
    )


def key_for(run, name, local):
    return f"m-{run.run_id.hex[:16]}-{name}-{local}"
