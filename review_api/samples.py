"""Three invented, deterministic reports. No network, model or merchant lookup."""

from datetime import datetime, timezone
from decimal import Decimal
from hashlib import sha256
import json
from pathlib import Path
from statistics import median
from uuid import NAMESPACE_URL, uuid5

from .contract import (
    Evidence, Gap, ImageRef, Observation, Offer, Pricing, Report, ReviewRequest, Reviews, Run, Section,
)

AS_OF = datetime(2025, 1, 1, tzinfo=timezone.utc)
CASES = {
    "returns": ReviewRequest(
        mode="fixture", case_id="returns", merchant_name="Larkspur Demo Shop",
        storefront_url="https://larkspur.example", location="Example City",
        product_urls=["https://larkspur.example/h20"],
        review_urls=["https://reviews.example/larkspur"],
    ),
    "payment": ReviewRequest(
        mode="fixture", case_id="payment", merchant_name="Cobalt Demo Books",
        storefront_url="https://cobalt.example", review_urls=["https://reviews.example/cobalt"],
    ),
    "service": ReviewRequest(
        mode="fixture", case_id="service", merchant_name="Juniper Demo Repairs",
        storefront_url="https://juniper.example", review_urls=["https://reviews.example/juniper"],
    ),
}


def source(url, excerpt=None, *, final=None, image=None):
    return Evidence(
        source_url=url, final_url=(final or url) if excerpt else None, captured_at=AS_OF,
        capture_status="observed" if excerpt else "blocked", excerpt=excerpt, image=image,
    )


def fact(text, *ids):
    return Observation(kind="observed_fact", text=text, evidence_ids=list(ids))


def interpretation(text, *ids):
    return Observation(kind="interpretation", text=text, evidence_ids=list(ids))


def no_comparison(reason):
    return Pricing(
        coverage="not_applicable", reason_codes=[reason], observations=[], currency=None,
        offers=[], sample_median=None, difference_percent=None,
    )


def returns_case():
    images = {}
    evidence = {}
    root = Path(__file__).resolve().parents[1] / "examples"
    snapshot = json.loads((root / "website" / "report.json").read_text())
    if snapshot["request"]["mode"] != "replay" or snapshot["request"]["case_id"] != "conflict":
        raise ValueError("Expected an offline website example")
    ids = snapshot["comparison"]["evidence_ids"]
    for key, original, field in zip(("store-policy", "seller-policy"), ids,
                                    ("return_days", "final_sale"), strict=True):
        row = Evidence.model_validate(snapshot["evidence"][original])
        excerpt = next(f["excerpt"] for f in snapshot["findings"]
                       if f["evidence_id"] == original and f["field"] == field)
        images[key] = (root / "reviews" / "images" / f"{key}.png").read_bytes()
        if not row.image or sha256(images[key]).hexdigest() != row.image.sha256:
            raise ValueError("Sample image checksum mismatch")
        evidence[key] = row.model_copy(update={
            "image": ImageRef(original=key, sha256=row.image.sha256), "excerpt": excerpt,
        })

    offers = []
    for key, host, seller, amount, role, reason in [
        ("store", "larkspur", "Fern Demo Supply", 64, "storefront", "listed-price"),
        ("first", "reed", "Reed Demo Goods", 98, "comparable", "same-item"),
        ("second", "birch", "Birch Demo Goods", 102, "comparable", "same-item"),
        ("used", "elm", "Elm Demo Goods", 39, "excluded", "refurbished"),
    ]:
        item = "Refurbished blue H20" if key == "used" else "New blue H20"
        evidence[key] = source(f"https://{host}.example/h20", f"{seller} lists {item} for USD {amount}.")
        offers.append(Offer(seller=seller, item=item, price=amount, role=role, reason=reason, evidence_id=key))

    baseline = median(Decimal(str(o.price)) for o in offers if o.role == "comparable")
    price = Decimal(str(offers[0].price))
    difference = 100 * (price - baseline) / baseline
    price_note = fact(
        f"The new blue H20 is {abs(difference):g}% below the two-seller median of USD {baseline:.2f}.",
        "store", "first", "second",
    )
    conflict = interpretation(
        snapshot["comparison"]["reason"],
        "store-policy", "seller-policy",
    )
    complaints = []
    for key, text in [
        ("refund-one", "I returned my order three weeks ago and still have no refund."),
        ("refund-two", "My return was accepted, but I am still waiting for my money."),
    ]:
        evidence[key] = source(f"https://reviews.example/larkspur/{key}", text)
        complaints.append(Observation(
            kind="customer_allegation", text="A customer reports a missing refund.", evidence_ids=[key],
        ))

    return Report(
        seller="Fern Demo Supply", summary=interpretation(
            "Return terms may conflict. Two customers allege missing refunds. Neither account is verified.",
            "store-policy", "seller-policy", "refund-one", "refund-two",
        ),
        questions=["Who handles refunds for the H20, and which return terms apply?"],
        conflicts=[conflict], gaps=[],
        pricing=Pricing(coverage="covered", reason_codes=["two-comparables"], observations=[price_note],
                        offers=offers, currency="USD", sample_median=float(baseline),
                        difference_percent=float(difference)),
        website=Section(coverage="covered", reason_codes=["possible-policy-conflict"], observations=[
            fact(evidence["store-policy"].excerpt, "store-policy"),
            fact(evidence["seller-policy"].excerpt, "seller-policy"),
        ]),
        reviews=Reviews(coverage="covered", reason_codes=["refund-reported-missing"],
                        written_count=len(complaints), complaint_count=len(complaints), observations=complaints),
        evidence=evidence,
    ), images


def payment_case():
    terms = "Sold by Cobalt Demo Books. Return within 14 days for a full refund."
    return Report(
        seller="Cobalt Demo Books",
        summary=fact("The payment host changes. The seller and return terms agree.", "terms", "payment"),
        questions=[], conflicts=[], gaps=[], pricing=no_comparison("no-product-in-scope"),
        website=Section(coverage="covered", reason_codes=["hosted-payment"], observations=[
            fact("Both pages name Cobalt Demo Books and allow 14-day returns.", "terms", "payment"),
        ]),
        reviews=Reviews(coverage="covered", reason_codes=["refund-received"], written_count=1,
                        complaint_count=0, observations=[
                            fact("One customer reports receiving a prompt refund.", "prompt"),
                        ]),
        evidence={
            "terms": source("https://cobalt.example/terms", terms),
            "payment": source("https://cobalt.example/pay", terms, final="https://payments.example/cobalt"),
            "prompt": source("https://reviews.example/cobalt/one", "My refund arrived the very next day."),
        },
    ), {}


def service_case():
    policy = fact("Juniper Demo Repairs allows free cancellation up to 24 hours before service.", "policy")
    return Report(
        seller="Juniper Demo Repairs", summary=policy, questions=["Can we verify customer feedback?"],
        conflicts=[], gaps=[Gap(section="reviews", reason="Review access was blocked.", evidence_ids=["feedback"])],
        pricing=no_comparison("custom-service"),
        website=Section(coverage="covered", reason_codes=["policy-found"], observations=[policy]),
        reviews=Reviews(coverage="unverified", reason_codes=["source-blocked"],
                        written_count=None, complaint_count=None, observations=[]),
        evidence={
            "policy": source("https://juniper.example/policy",
                             "Juniper Demo Repairs offers custom quotes. Cancel free up to 24 hours ahead."),
            "feedback": source("https://reviews.example/juniper"),
        },
    ), {}


def replay(request: ReviewRequest, run_id, created, updated):
    if request.mode != "fixture" or request != CASES[request.case_id]:
        raise ValueError("Expected a known synthetic case")
    report, images = {"returns": returns_case, "payment": payment_case, "service": service_case}[request.case_id]()
    run = Run(schema_version="1.0", run_id=run_id, request=request, created_at=created, updated_at=updated,
              status="partial" if report.gaps else "complete", result=report, error=None)
    return run, images


def example(request):
    run, images = replay(request, uuid5(NAMESPACE_URL, request.storefront_url), AS_OF, AS_OF)
    latest = max(e.captured_at for e in run.result.evidence.values())
    return run.model_copy(update={"updated_at": latest}), images
