"""Reduce private acquisition runs to public counts. No copied content or customer identifiers."""

import csv
import json
import re
from collections import Counter
from hashlib import sha256
from pathlib import Path

from pricing.compare import Listing, provenance
from product_identity import gtin

ROOT = Path(__file__).parent


def counts(items):
    return " | ".join(f"{k} {v}" for k, v in sorted(Counter(items).items()))


def verify(path, expected):
    assert sha256(path.read_bytes()).hexdigest() == expected


def summarize(i, group, label, url):
    folder = ROOT / "runs" / group
    d = json.loads((folder / f"{i:02}.json").read_text())
    result = {}
    if "directory" in d:
        folder = Path(d["directory"])
        run = json.loads((folder / "run.json").read_text())
        assert (
            run["request"]["search"]
            and not run["request"]["competitor_urls"]
            and not run["request"]["review_urls"]
        )
        result = run["result"] or {}
        for key, e in result.get("evidence", {}).items():
            verify(folder / (key + ".png"), e["sha256"])
    pricing = result.get("pricing") or d.get("pricing") or {}
    if "directory" not in d:
        for key, e in pricing.get("evidence", {}).items():
            verify(next(folder.glob(f"{i:02}-*-pricing-{key}.png")), e["image"]["sha256"])
    site = result.get("website") or {}
    reviews = result.get("reviews") or {}
    products = pricing.get("products", [])
    merchant = Listing.model_validate(products[0]["merchant"]) if products else None
    web = site.get("visits", [])
    attempts = reviews.get("attempts", [])
    leads = [c for p in products for c in p["candidates"]]
    visits = web + pricing.get("visits", []) + [a["visit"] for a in attempts if a["visit"]]
    status = [v["outcome"] for v in visits if v["outcome"] != "observed"]
    providers = [s.removeprefix("Discovery ") for s in d["notes"] if "potential product links" not in s]
    # Publish only provider outcome codes, never free-form errors, prompts or snippets.
    for item in providers:
        if not re.fullmatch(r"(pricing|reviews) (exa|tavily-public) (?:[0-9]+ leads|[a-z0-9-]+)", item):
            raise ValueError("Unknown discovery diagnostic")
    providers += ["mangrove " + a["status"] for a in attempts if a["via"] == "mangrove"]
    calls = pricing.get("provider_calls", [])
    providers += ["retailer endpoint" for c in calls if "/public-api/" in c] + [
        "cheapshark" for c in calls if "cheapshark.com" in c
    ]
    rejected = [
        s.split(" (")[-1].rstrip(").")
        for s in pricing.get("gaps", [])
        if s.startswith("Skipped ") and " (" in s
    ]
    rejected += [
        s.split(" (")[-1].rstrip(")")
        for a in attempts
        for s in a["signals"]
        if s.startswith("Skipped ") and " (" in s
    ]
    assert all(x.replace("-", "").isalpha() for x in rejected)
    reasons = [c["reason"] for c in leads if c["status"] != "accepted"]
    reasons += [a["status"] for a in attempts if a["status"] not in ("written", "leads")]
    blocked = not any(v["outcome"] == "observed" for v in web)
    web_prices = [
        c
        for c in leads
        if c["listing"]["source"] == "browser"
        and c["listing"]["evidence_id"]
        and c["listing"]["price"]
        and c["listing"]["currency"]
        and not c["listing"]["issues"]
    ]
    return dict(
        id=i,
        cohort=group,
        target=label,
        url=url,
        state=d["status"],
        primary=web[0]["outcome"] if web else "specialist-only",
        first_http=web[0]["hops"][-1]["status"] if web and web[0]["hops"] else "",
        search_enabled=True,
        web_search_attempted=any(
            s.startswith(("pricing ", "reviews ")) and not s.endswith("provider-paused") for s in providers
        ),
        observed_site=0 if blocked else 1,
        topics=" ".join(sorted({f["field"] for f in site.get("findings", [])})),
        providers=" | ".join(providers),
        provider_requests=sum("provider-paused" not in s for s in providers),
        web_results=sum(int(s.split()[-2]) for s in providers if s.endswith(" leads")),
        attempted_pages=len({v["target"] for v in visits if v.get("target")}),
        reached_pages=len({v["target"] for v in visits if v["hops"]}),
        http_gets=d["checks"],
        stop_reasons=counts(status),
        filtered=counts(rejected),
        source=provenance(merchant) if merchant else "",
        price=merchant.price
        if merchant and merchant.source in ("api", "browser") and not merchant.issues
        else "",
        currency=merchant.currency if merchant else "",
        stock=merchant.available if merchant else "",
        identity_fields=" ".join(
            k
            for k in ("model", "gtin", "mpn", "sku")
            if getattr(merchant.product, k) and (k != "gtin" or gtin(merchant.product.gtin))
        )
        if merchant
        else "",
        price_issues=" ".join(merchant.issues + merchant.restrictions) if merchant else "",
        candidates=len(leads),
        competitor_page_prices=len(web_prices),
        third_party_quotes=sum(c["listing"]["origin"] == "cheapshark" for c in leads),
        accepted_sellers=sum(p["metrics"]["sellers"] for p in products),
        excluded=counts(reasons),
        independent_accounts=sum(
            r["status"] == "included" and r["kind"] in ("independent-directory", "marketplace-seller")
            for r in reviews.get("records", [])
        ),
        relationships=len(result.get("relationships", [])),
        files_verified=len(result.get("evidence", pricing.get("evidence", {}))),
        api_digests=sum(bool(p.get("response_sha256")) for p in reviews.get("evidence", {}).values())
        + sum(
            bool(a.get("response_sha256"))
            for a in [p["merchant"] for p in products] + [c["listing"] for c in leads]
        ),
        seconds=d["seconds"],
        cost_usd=0,
    )


if __name__ == "__main__":
    with (ROOT / "acquisition.csv").open() as f:
        rows = [summarize(i, *row) for i, row in enumerate(list(csv.reader(f))[1:], 1)]
    with (ROOT / "runs" / "acquisition.csv").open("w") as f:
        w = csv.DictWriter(f, fieldnames=rows[0], lineterminator="\n")
        w.writeheader()
        w.writerows(rows)
