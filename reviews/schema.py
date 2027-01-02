"""Run-scoped review evidence and input constraints."""

from datetime import date
from typing import Literal
from uuid import UUID

from pydantic import Field, model_validator

from review_api.contract import ID, Model, Reviews, Text, Timestamp
from website.navigation import Visit, public_url
from website.urls import URL, Evidence

ROOT = "https://larkspur.example/"
SHOP = "Larkspur Demo Shop"


class Request(Model):
    mode: Literal["automatic", "manual", "images", "replay"]
    merchant_name: Text | None = None
    storefront_url: URL | None = None
    location: Text | None = None
    address: Text | None = None
    category: Text | None = None
    product: Text | None = None
    seller_id: ID | None = None
    review_urls: list[URL] = Field(default_factory=list, max_length=5)
    screenshot_ids: list[ID] = Field(default_factory=list, max_length=4)
    case_id: ID | None = None

    @model_validator(mode="after")
    def scope(self):
        if self.mode == "replay":
            from .fixtures import CASES

            if self.case_id not in CASES or self != synthetic(self.case_id, validate=False):
                raise ValueError("Replay requires the exact synthetic inputs")
        elif (
            self.case_id or not self.storefront_url or (not self.merchant_name and self.mode != "automatic")
        ):
            raise ValueError("Provide a website and merchant identity")
        if (self.mode == "manual") != bool(self.review_urls) or (self.mode == "images") != bool(
            self.screenshot_ids
        ):
            raise ValueError("Use only URLs in manual mode or approved identifiers in images mode")
        if not all(public_url(url) for url in [self.storefront_url, *self.review_urls]):
            raise ValueError("Expected safe public HTTPS URLs")
        return self


def synthetic(case, validate=True):
    constructor = Request if validate else Request.model_construct
    return constructor(
        mode="replay", merchant_name=SHOP, storefront_url=ROOT, location="Oak Hill", case_id=case
    )


class Attempt(Model):
    via: str
    url: URL | None = None
    sample: Literal["general", "targeted"] = "general"
    visit: Visit | None = None
    status: str = "unavailable"
    identity: Literal["matched", "uncertain", "different", "operator-declared", "unchecked"] = "unchecked"
    signals: list[str] = []
    kind: str = "unknown"
    located: int = 0
    incomplete: int = 0
    evidence_ids: list[ID] = []


class Proof(Evidence):
    platform: Text
    origin: Literal["browser", "operator", "api"]
    response_sha256: str | None = Field(
        default=None, pattern=r"^[0-9a-f]{64}$", exclude_if=lambda v: v is None
    )
    mime: Literal["image/png", "image/jpeg"] = "image/png"
    operator_date: date | None = None
    scroll_y: int = 0


class Finding(Model):
    category: ID
    quote: Text
    evidence_id: ID
    basis: Literal["customer-allegation", "customer-account", "interpretation"]


class Incident(Model):
    category: ID
    subject: Literal["seller", "delivery", "product", "billing", "refund"]
    quote: Text
    evidence_id: ID
    transaction: str | None = None
    status: Literal["resolved", "unresolved", "unknown"]
    remedy: Text | None = None
    support: Literal["rules", "model", "both"] = "rules"


class Review(Model):
    review_id: str
    source_id: str | None = None
    evidence_id: ID
    box: tuple[int, int, int, int]
    body: str = Field(min_length=1, max_length=4000)
    kind: str
    origin: Literal["browser-text", "local-ocr", "api-text"]
    sample: Literal["general", "targeted"] = "general"
    posted: date | None = None
    date_label: str | None = None
    rating: int | None = Field(default=None, ge=1, le=5)
    response: str | None = None
    status: Literal["included", "duplicate", "possible-duplicate", "out-of-scope"] = "included"
    duplicate_of: str | None = None
    resolution: Literal["resolved", "unresolved", "unknown", "mixed", "not-applicable"] = "not-applicable"
    method: str = "not-analyzed"
    findings: list[Finding] = []
    incidents: list[Incident] = []
    disagreements: list[str] = []

    @model_validator(mode="after")
    def grounded(self):
        if any(f.evidence_id != self.evidence_id or f.quote not in self.body for f in self.findings):
            raise ValueError("Unsupported review finding")
        for incident in self.incidents:
            if (
                incident.evidence_id != self.evidence_id
                or incident.quote not in self.body
                or (incident.remedy and incident.remedy not in self.body)
                or not any(incident.category == f.category for f in self.findings)
            ):
                raise ValueError("Unsupported incident")
        if self.status != "included" and self.findings:
            raise ValueError("Excluded review was analyzed")
        return self


class Summary(Model):
    raw: int
    unique: int
    excluded_duplicates: int
    uncertain_duplicates: int
    out_of_scope: int
    ratings: dict[str, int]
    date_range: list[date]
    supporting_reviews: dict[str, list[str]]
    category_counts: dict[str, int]
    recurring: list[str]
    incident_counts: dict[str, int] = {}
    resolution_counts: dict[str, int]
    mixed: list[str]
    targeted: int
    recent: dict
    questions: list[str]


class Report(Model):
    run_id: UUID
    created_at: Timestamp
    request: Request
    attempts: list[Attempt]
    reviews: Reviews
    records: list[Review]
    summary: Summary
    evidence: dict[ID, Proof]
    gaps: list[str]
    limitations: list[str]
    seconds: float
    requests: int

    @model_validator(mode="after")
    def validate_evidence(self):
        for key, proof in self.evidence.items():
            if not proof.image or proof.image.original != key or proof.capture_status != "observed":
                raise ValueError("Invalid original image")
        for row in self.records:
            proof = self.evidence.get(row.evidence_id)
            if (
                not proof
                or proof.origin
                != {"browser-text": "browser", "local-ocr": "operator", "api-text": "api"}[row.origin]
            ):
                raise ValueError("Review source mismatch")
            if proof.origin == "api" and (
                not proof.response_sha256
                or not row.source_id
                or proof.excerpt != row.body[:440].rstrip()
                or proof.final_url != proof.source_url
                or (proof.platform, proof.source_url) not in {
                    ("Mangrove", "https://api.mangrove.reviews/reviews"),
                    ("Google Maps via SerpApi", "https://serpapi.com/search.json"),
                }
            ):
                raise ValueError("Incomplete provider evidence")
            row.grounded()
        for item in [*self.reviews.observations, *self.attempts]:
            if any(key not in self.evidence for key in item.evidence_ids):
                raise ValueError("Missing review evidence")
        return self
