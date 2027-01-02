"""Discovery provenance stays outside the evidence graph and price statistics."""

import asyncio
import re
from datetime import datetime, timezone
from typing import Literal
from urllib.parse import urlsplit

from pydantic import Field

from pricing import serp
from review_api.contract import Model, Timestamp
from website.public import safe
from website.urls import site

MARKETS = ("amazon.com", "ebay.com", "etsy.com", "tiktok.com", "walmart.com")


class Lead(Model):
    provider: Literal["tavily", "exa", "serpapi"]
    scope: Literal["merchant", "seller", "platform", "product"]
    classification: Literal["unverified-lead", "third-party-quote"]
    source: str = Field(max_length=140)
    title: str = Field(max_length=180)
    displayed_price: str | None = None
    url: str | None = None
    provider_id: str | None = None
    retrieved_at: Timestamp
    response_sha256: str = Field(pattern="^[0-9a-f]{64}$")


class Acquisition(Model):
    merchant_domain: str
    scope: Literal["merchant", "product"]
    marketplace: bool
    execution: dict[str, str]
    coverage: dict[str, int]
    leads: list[Lead] = Field(max_length=32)


def market(url):
    host = site(url)
    return any(host == root or host.endswith("." + root) for root in MARKETS)


def eligible(url):
    # The operator may investigate a platform through independent indexes only.
    if not safe(url):
        return False
    host = site(url)
    reserved = (
        "localhost",
        "internal",
        "local",
        "localdomain",
        "test",
        "invalid",
        "example",
        "home.arpa",
        "onion",
    )
    return not any(host == suffix or host.endswith("." + suffix) for suffix in reserved)


def clean(text):
    return isinstance(text, str) and not re.search(
        r"@|://|password|token|secret|api.key|tvly-|[\x00-\x1f]|[A-Za-z0-9_-]{48}", text, re.I
    )


async def independent(agent):
    """Provider-only searches never open results or impersonate the blocked store."""
    request = agent.request
    d = agent.discovery
    if not d or not eligible(request.public_entry) or agent.nav.pages is not None:
        return
    if any(v.outcome == "private-network" for v in getattr(agent.outputs.get("website"), "visits", [])):
        return
    platform = market(request.public_entry)
    queries = []
    if (
        request.product_identifier
        and not request.competitor_urls
        and not any(lane == "pricing" for lane, *_ in d.responses)
    ):
        queries.append(("pricing", request.product_identifier + " price"))
    if not any(lane == "reviews" for lane, *_ in d.responses) and not request.review_urls:
        domain = site(request.public_entry)
        if platform and request.seller_identifier:
            queries.append(
                ("seller", f"{domain} seller {request.seller_identifier} feedback fulfillment")
            )
        else:
            queries.append(
                (
                    "platform" if platform else "merchant",
                    domain
                    + (
                        " billing refund complaints"
                        if request.business_type in ("service", "subscription")
                        else " shipping refund complaints"
                    ),
                )
            )
    for scope, query in queries:
        if not clean(query):
            continue
        lane = "pricing" if scope == "pricing" else "reviews"
        try:
            async with asyncio.timeout(16):
                await d.search(query, [], lane)
        except (TimeoutError, LookupError):
            d.trace.append(f"Discovery {scope} independent lookup unavailable")
    products = getattr(agent.outputs.get("pricing"), "products", [])
    if serp.configured() and not request.competitor_urls:
        item = products[0].merchant if len(products) == 1 else None
        query = request.product_identifier or (item.product.name if item else "")
        if not query and not platform:
            path = urlsplit(request.public_entry).path
            slug = path.rstrip("/").split("/")[-1]
            if (
                re.search(r"/(?:products?|dp|p|item|shop)/", path)
                and re.fullmatch(r"[a-zA-Z0-9_-]{8,90}", slug)
                and slug.count("-") >= 2
            ):
                query = slug.replace("-", " ")
                agent.url_product_hint = True
                d.trace.append("Discovery using a product URL hint. Merchant offer unverified.")
        if query and query.strip() and clean(query) and (not item or item.currency in ("", "USD")):
            try:
                data, digest = await serp.search("google_shopping", query[:120])
                agent.quotes = shopping(data, digest, query)
                d.trace.append(f"Discovery SerpApi US shopping {len(agent.quotes)} third-party quotes")
            except (ValueError, TypeError, LookupError, TimeoutError):
                d.trace.append("Discovery SerpApi unavailable. Check free plan, key and quota.")
    if platform:
        d.trace.append(
            "Marketplace results cannot verify the seller or attribute product feedback to them."
        )


def compatible(query, title):
    """Filter obvious conflicts before displaying leads. Never establish equivalence."""

    def tokens(s):
        words = re.findall(r"[a-z0-9]+", s.casefold().replace("’", "").replace("'", ""))
        return {
            w.removesuffix("s") if w in {"runners", "shoes", "skillets", "books"} else w for w in words
        }

    q, t = tokens(query), tokens(title)
    if not q:
        return True
    codes = {w for w in q if len(w) >= 4 and any(c.isdigit() for c in w)}
    if re.search(r"\(u\)|\bpre[- ]?owned\b|\b(?:set|pack) of [2-9]|\b[2-9] each per", title, re.I):
        return False
    # Reject quantity and cross-model bundles even if the first model matches.
    if re.search(
        r"\b(?:[2-9]|[1-9]\d+)[ -]?(?:bags|boxes|packs?|pieces|units|bottles|pairs|sets)\b"
        r"|\(\d+\)\s*\+|\b(?:pack|case|set|lot) of \d+\b",
        title, re.I,
    ):
        return False
    if codes and any(w.isdigit() and len(w) >= 4 for w in t - q):
        return False
    if codes and not codes <= t:
        return False
    if q - codes and query.split()[0].casefold() in q - codes and query.split()[0].casefold() not in t:
        return False
    if not codes and not q <= t:
        return False
    if len((q & t) - codes) < min(2, len(q - codes)):
        return False
    for variants in (
        {"black", "white", "red", "blue", "green", "pink", "grey", "gray"},
        {"mini", "max", "pro", "plus", "xl"},
    ):
        if t & variants != q & variants:
            return False
    units = r"\b(\d+(?:\.\d+)?)\s*(oz|ml|gb|tb|lb|pack|ct|inch|qt)\b"
    if set(re.findall(units, query.lower())) != set(re.findall(units, title.lower())):
        return False
    return not (t - q) & {
        "replacement",
        "compatible",
        "bundle",
        "used",
        "refurbished",
        "renewed",
        "case",
        "manual",
        "instructions",
        "accessories",
        "rental",
        "replica",
    }


def shopping(data, digest, query=""):
    rows = data.get("shopping_results")
    if not isinstance(rows, list):
        raise ValueError
    stamp = datetime.now(timezone.utc)
    quotes = []
    seen = set()
    for row in rows[:40]:
        if not isinstance(row, dict) or row.get("installment") or row.get("second_hand_condition"):
            continue
        source, title, price = (row.get(field) for field in ("source", "title", "price"))
        if not all(x and clean(x) for x in (source, title, price)):
            continue
        if not re.fullmatch(r"\$[0-9,]+(?:\.\d{2})?", price):
            continue
        pid = str(row.get("product_id", ""))
        if not re.fullmatch("[0-9]{1,32}", pid):
            continue
        seller = source.strip().casefold()
        if seller in seen or not compatible(query, title):
            continue
        seen.add(seller)
        quotes.append(
            Lead(
                provider="serpapi",
                scope="product",
                classification="third-party-quote",
                title=title[:180],
                source=source[:140],
                displayed_price=price,
                provider_id=pid,
                retrieved_at=stamp,
                response_sha256=digest,
            )
        )
    return quotes[:10]


def summarize(agent):
    req = agent.request
    platform = market(req.public_entry)
    leads, seen = list(getattr(agent, "quotes", [])), set()
    for lane, provider, stamp, checksum, rows in getattr(agent.discovery, "responses", []):
        scope = "product" if lane == "pricing" else "merchant"
        if platform and lane == "reviews":
            scope = "seller" if req.seller_identifier else "platform"
        for row in rows:
            title = row["title"]
            try:
                host = urlsplit(row["url"]).hostname if row["url"].startswith("https://") else None
            except ValueError:
                continue
            if (
                not title.strip()
                or not host
                or not re.fullmatch(r"[a-z0-9.-]{1,140}", host)
                or not clean(title)
            ):
                continue
            key = (scope, host.removeprefix("www."), title.casefold())
            if key in seen or len(leads) >= 32:
                continue
            seen.add(key)
            leads.append(
                Lead(
                    provider=provider,
                    scope=scope,
                    classification="unverified-lead",
                    source=host,
                    url=safe(row["url"])
                    if "?" not in row["url"] and clean(urlsplit(row["url"]).path)
                    else None,
                    title=title[:180],
                    retrieved_at=stamp,
                    response_sha256=checksum,
                )
            )
    website = agent.outputs.get("website")
    products = getattr(agent.outputs.get("pricing"), "products", [])
    reviews = getattr(agent.outputs.get("reviews"), "records", [])
    return Acquisition(
        merchant_domain=site(req.public_entry),
        marketplace=platform,
        scope="product"
        if getattr(agent, "url_product_hint", False)
        or req.product_identifier
        or req.product_urls
        or agent.products
        and urlsplit(req.public_entry).path != "/"
        else "merchant",
        execution={
            k: "finished" if k in agent.outputs else p.state for k, p in agent.run.progress.items()
        },
        coverage={
            "website_findings": len(getattr(website, "findings", [])),
            "retailer_prices": sum(
                bool(
                    p.merchant.price
                    and not p.merchant.issues
                    and (p.merchant.source == "browser" or p.merchant.origin == "retail-catalog")
                )
                for p in products
            ),
            "comparable_offers": sum(p.metrics.sellers for p in products),
            "independent_accounts": sum(
                r.kind in ("independent-directory", "marketplace-seller") and r.status == "included"
                for r in reviews
            ),
            "supporting_product_reviews": sum(r.kind == "product" for r in reviews),
        },
        leads=leads,
    )
