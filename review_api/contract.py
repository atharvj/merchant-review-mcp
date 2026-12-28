"""Public v1 wire types. Only validated, public source URLs belong in a report."""

from datetime import timedelta
from typing import Annotated, Literal, Self
from uuid import UUID

from pydantic import AwareDatetime, BaseModel, ConfigDict, AfterValidator, Field, model_validator

Text = Annotated[str, Field(min_length=1, max_length=500)]
ID = Annotated[str, Field(pattern=r"^[a-z][a-z0-9-]{0,63}$")]
# No userinfo, nonstandard ports, query strings, fragments or opaque encoded paths.
URL = Annotated[str, Field(
    max_length=2048,
    pattern=r"^https://([a-z0-9]([a-z0-9-]*[a-z0-9])?\.)+[a-z]{2,63}(/[A-Za-z0-9_-]+(\.[A-Za-z0-9_-]+)*)*/?$",
)]
Case = Literal["returns", "payment", "service"]


def utc(value):
    if value.utcoffset() != timedelta(0):
        raise ValueError("Expected a UTC timestamp")
    return value


Timestamp = Annotated[AwareDatetime, AfterValidator(utc)]


class Model(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class ReviewRequest(Model):
    model_config = ConfigDict(json_schema_extra={
        "if": {"properties": {"mode": {"const": "fixture"}}},
        "then": {"required": ["case_id"], "properties": {"case_id": {"type": "string"}}},
        "else": {"properties": {"case_id": {"type": "null"}}},
    })
    mode: Literal["fixture", "live"]
    case_id: Case | None = None
    merchant_name: Text
    storefront_url: URL
    location: Text | None = None
    product_urls: list[URL] = Field(default_factory=list, max_length=5)
    review_urls: list[URL] = Field(default_factory=list, max_length=5)

    @model_validator(mode="after")
    def check_mode(self) -> Self:
        if (self.mode == "fixture") != (self.case_id is not None):
            raise ValueError("Only fixture requests require a case ID")
        return self


class ImageRef(Model):
    original: ID
    sha256: Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]


class Evidence(Model):
    source_url: URL
    final_url: URL | None
    captured_at: Timestamp
    capture_status: Literal["observed", "blocked", "unavailable"]
    excerpt: Text | None
    image: ImageRef | None

    @model_validator(mode="after")
    def check_source(self) -> Self:
        observed = self.capture_status == "observed"
        if observed != bool(self.excerpt) or (not observed and self.image):
            raise ValueError("Only observed sources can supply excerpts or images")
        return self


class Observation(Model):
    kind: Literal["observed_fact", "customer_allegation", "interpretation"]
    text: Text
    evidence_ids: list[ID] = Field(min_length=1)


class Section(Model):
    coverage: Literal["covered", "limited", "unverified", "not_applicable"]
    reason_codes: list[ID]
    observations: list[Observation]

    @model_validator(mode="after")
    def check_coverage(self) -> Self:
        if self.coverage != "covered" and not self.reason_codes:
            raise ValueError("Explain incomplete coverage")
        if bool(self.observations) != (self.coverage in ("covered", "limited")):
            raise ValueError("Coverage must match observations")
        return self


class Offer(Model):
    seller: Text
    item: Text
    price: Annotated[float, Field(gt=0, allow_inf_nan=False)]
    role: Literal["storefront", "comparable", "excluded"]
    reason: ID
    evidence_id: ID


class Pricing(Section):
    currency: Annotated[str, Field(pattern=r"^[A-Z]{3}$")] | None
    offers: list[Offer]
    sample_median: float | None
    difference_percent: float | None


class Reviews(Section):
    written_count: Annotated[int, Field(ge=0)] | None
    complaint_count: Annotated[int, Field(ge=0)] | None

    @model_validator(mode="after")
    def check_counts(self) -> Self:
        if self.coverage == "unverified" and (self.written_count is not None or self.complaint_count is not None):
            raise ValueError("Unverified reviews have unknown counts")
        if self.complaint_count is not None and (
            self.written_count is None or self.complaint_count > self.written_count
        ):
            raise ValueError("Complaint count exceeds written reviews")
        return self


class Gap(Model):
    section: Literal["pricing", "website", "reviews"]
    reason: Text
    evidence_ids: list[ID]


class Report(Model):
    seller: Text | None
    summary: Observation
    questions: list[Text]
    conflicts: list[Observation]
    gaps: list[Gap]
    pricing: Pricing
    website: Section
    reviews: Reviews
    evidence: dict[ID, Evidence]

    @model_validator(mode="after")
    def check_references(self) -> Self:
        observed = {key for key, source in self.evidence.items() if source.capture_status == "observed"}
        claims = [self.summary, *self.conflicts, *self.website.observations,
                  *self.pricing.observations, *self.reviews.observations]
        for claim in claims:
            if not set(claim.evidence_ids) <= observed:
                raise ValueError("Claims require known, observed evidence")
        if any(offer.evidence_id not in observed for offer in self.pricing.offers):
            raise ValueError("Offer lacks observed evidence")
        for gap in self.gaps:
            if not set(gap.evidence_ids) <= self.evidence.keys():
                raise ValueError("Unknown gap reference")
        for key, source in self.evidence.items():
            if source.image and source.image.original != key:
                raise ValueError("Image must belong to its evidence entry")
        return self


class Run(Model):
    model_config = ConfigDict(json_schema_extra={
        "allOf": [
            {
                "if": {"properties": {"status": {"enum": ["complete", "partial"]}}},
                "then": {"properties": {"result": {"type": "object"}}},
                "else": {"properties": {"result": {"type": "null"}}},
            },
            {
                "if": {"properties": {"status": {"const": "failed"}}},
                "then": {"properties": {"error": {"type": "string"}}},
                "else": {"properties": {"error": {"type": "null"}}},
            },
        ],
    })
    schema_version: Literal["1.0"]
    run_id: UUID
    request: ReviewRequest
    created_at: Timestamp
    updated_at: Timestamp
    status: Literal["queued", "running", "complete", "partial", "failed"]
    result: Report | None
    error: Literal["timeout", "execution_failed"] | None

    @model_validator(mode="after")
    def check_state(self) -> Self:
        if self.updated_at < self.created_at:
            raise ValueError("Invalid timestamp order")
        if (self.status == "failed") != bool(self.error):
            raise ValueError("Only failed runs require an error")
        if (self.status in ("complete", "partial")) != bool(self.result):
            raise ValueError("Only finished reports have results")
        if self.result:
            sections = (self.result.website, self.result.pricing, self.result.reviews)
            incomplete = any(s.coverage in ("limited", "unverified") for s in sections)
            if incomplete != (self.status == "partial") or incomplete != bool(self.result.gaps):
                raise ValueError("Missing coverage requires a partial result and a gap")
        return self
