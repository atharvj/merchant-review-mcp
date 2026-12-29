"""Only verified, independent, like-for-like item prices enter a baseline."""

from decimal import Decimal, ROUND_HALF_UP
from statistics import median
from typing import Literal
from urllib.parse import urlsplit

from pydantic import Field

from product_identity import Identity, match, normalize
from review_api.contract import ID, URL, Model, Observation, Offer, Pricing

D = Decimal


class Listing(Model):
    url: URL | None
    final_url: URL | None = None
    source: Literal["browser", "api", "lead", "unavailable"] = "unavailable"
    origin: str = "storefront"
    product: Identity = Identity()
    seller: str = ""
    deal_link: str | None = Field(None, pattern=r"^https://www\.cheapshark\.com/redirect\?dealID=[a-zA-Z0-9%+_=-]+$")
    metadata_fields: list[str] = []
    price: Decimal | None = Field(None, ge=0, le=1_000_000_000)
    currency: str = Field("", pattern=r"^([A-Z]{3})?$")
    shipping: Decimal | None = Field(None, ge=0, le=1_000_000_000)
    available: bool | None = None
    restrictions: list[str] = []
    issues: list[str] = []
    evidence_id: ID | None = None

    @property
    def delivered(self):
        if self.price is None or self.shipping is None:
            return None
        return self.price + self.shipping


class Candidate(Model):
    listing: Listing
    status: Literal["accepted", "rejected", "uncertain"]
    reason: ID
    item_delta: Decimal | None = None
    percent_delta: Decimal | None = None
    delivered_delta: Decimal | None = None


class Metrics(Model):
    sellers: int
    threshold_percent: Decimal
    low: Decimal | None = None
    high: Decimal | None = None
    median: Decimal | None = None
    mean: Decimal | None = None
    absolute_delta: Decimal | None = None
    deviation_percent: Decimal | None = None
    review_price: bool | None = None


class Comparison(Model):
    merchant: Listing
    candidates: list[Candidate]
    metrics: Metrics
    pricing: Pricing
    browser_verified_candidates: int


def seller_id(name):
    parts = normalize(name.replace("&", " and ")).split()
    while parts and parts[-1] in ("inc", "llc", "limited", "ltd", "pty", "corp", "company", "co", "incorporated", "corporation"):
        parts.pop()
    return "".join(parts)


def host(item):
    return urlsplit(item.final_url or item.url or "").netloc.removeprefix("www.")


def unusable(item):
    if item.issues:
        return item.issues[0]
    if item.source != "browser" or not item.evidence_id:
        return "source-unverified"
    if not item.price or not item.currency:
        return "missing-positive-price"
    if not seller_id(item.seller) or not item.product.name:
        return "seller-or-item-unknown"
    if item.available is None:
        return "unknown-availability"
    if not item.available:
        return "out-of-stock"
    if item.restrictions:
        return item.restrictions[0]
    return None


def decide(base, item, seen):
    seller = seller_id(item.seller)
    if seller and seller == seller_id(base.seller):
        return "rejected", "own-listing"
    if host(item) and host(item) == host(base) and not (seller and seller_id(base.seller)):
        return "rejected", "own-listing"
    reason = unusable(item)
    if reason:
        restricted = reason in item.restrictions and reason != "authenticity-unverified"
        return ("rejected" if restricted or reason == "out-of-stock" else "uncertain"), reason
    if item.currency != base.currency and base.currency:
        return "rejected", "currency-mismatch"
    if unusable(base):
        return "uncertain", "merchant-unverified"
    identity = match(base.product, item.product)
    if identity.status != "accepted":
        return identity.status, identity.reason
    if seller in seen:
        return "rejected", "duplicate-seller"
    seen.add(seller)
    return "accepted", identity.reason


def percent(value, baseline):
    return (100 * (value - baseline) / baseline).quantize(D("0.01"), rounding=ROUND_HALF_UP)


def compare(base, listings, threshold):
    candidates, accepted, offers, seen = [], [], [], set()
    observations = []
    for item in listings:
        status, reason = decide(base, item, seen)
        decision = Candidate(listing=item, status=status, reason=reason)
        if status == "accepted":
            accepted.append(item)
            decision.item_delta = base.price - item.price
            decision.percent_delta = percent(base.price, item.price)
            if base.delivered is not None and item.delivered is not None:
                decision.delivered_delta = base.delivered - item.delivered
        candidates.append(decision)
    metrics = Metrics(sellers=len(accepted), threshold_percent=threshold)
    code = "insufficient-evidence"
    coverage = "unverified"
    if "custom-service" in base.issues:
        code, coverage = "custom-service", "not_applicable"
    elif not unusable(base):
        coverage = "limited"
        observations.append(Observation(kind="observed_fact", text=f"Listed item price: {base.currency} {base.price}.",
                                        evidence_ids=[base.evidence_id]))
        if len(accepted) == 1:
            code = "pairwise-only"
        elif len(accepted) >= 2:
            coverage, code = "covered", "independent-sample"
            values = [item.price for item in accepted]
            metrics.low, metrics.high = min(values), max(values)
            metrics.median = median(values)
            metrics.mean = (sum(values) / len(values)).quantize(D("0.0001"), rounding=ROUND_HALF_UP)
            metrics.absolute_delta = abs(base.price - metrics.median)
            metrics.deviation_percent = percent(base.price, metrics.median)
            metrics.review_price = abs(base.price - metrics.median) * 100 >= threshold * metrics.median
            observations.append(Observation(
                kind="interpretation",
                text=f"Item price is {metrics.deviation_percent:+}% relative to the {len(values)}-seller sample median.",
                evidence_ids=[base.evidence_id, *(i.evidence_id for i in accepted)],
            ))
    for item, role, reason in [(base, "storefront", "listed-price")] + [
        (c.listing, "comparable" if c.status == "accepted" else "excluded", c.reason) for c in candidates
    ]:
        # The legacy row has a shared currency. Keep other currencies only in detailed records.
        if (item.source == "browser" and item.evidence_id and item.price and item.currency == base.currency
                and item.seller and item.product.name and not item.issues and item.currency):
            offers.append(Offer(seller=item.seller, item=item.product.name, price=float(item.price),
                                role=role, reason=reason, evidence_id=item.evidence_id))
    section = Pricing(coverage=coverage, reason_codes=[code], observations=observations,
                      currency=base.currency or None, offers=offers,
                      sample_median=metrics.median, difference_percent=metrics.deviation_percent)
    return Comparison(merchant=base, candidates=candidates, metrics=metrics, pricing=section,
                      browser_verified_candidates=sum(i.source == "browser" and i.evidence_id is not None
                                                      and bool(i.price) and not i.issues for i in listings))
