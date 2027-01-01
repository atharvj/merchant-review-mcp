"""Free public sources and optional authenticated search. Retrieval yields leads or labeled quotes, never browser proof."""

import asyncio
import http.client
import json
import os
import re
from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal
from hashlib import sha256
from typing import Protocol
from urllib.parse import urlencode, urlsplit

import httpx2

from product_identity import Identity, gtin
from review_api.contract import ImageRef
from website.navigation import MAX_BODY, get_document, public_url
from website.public import safe
from website.urls import Evidence

from .compare import Listing

CATALOGS = ("littlebirdelectronics.com.au", "piaustralia.com.au")
OPERATOR = "Little Bird Electronics Pty Ltd"
GAMES = "www.cheapshark.com"


def catalog_product(url):
    parts = urlsplit(url)
    return bool(
        parts.hostname in CATALOGS
        and not parts.query
        and re.fullmatch(r"/products/[a-z0-9-]{1,100}", parts.path)
    )


def product_link(url, title):
    path = urlsplit(url).path.lower()
    if not path.strip("/") or re.search(
        r"/(?:collections?|category|docs?|documentation|blog|guides?|support|search|news)/|\.(?:pdf|csv|zip|txt)$",
        path,
    ):
        return False
    return bool(
        re.search(r"/(?:products?|shop|books|store|item|p|dp|listing|buy)/[a-z0-9]", path)
        or re.search(r"\b(?:buy|in stock|order online|add to cart)\b", title, re.I)
    )


class Search(Protocol):
    async def search(self, query: str) -> list[Listing]: ...


@dataclass
class Replay:
    batches: list[list[str]]
    outage: bool

    async def search(self, query):
        if self.outage:
            raise LookupError("provider-unavailable")
        return [
            Listing(url=url, source="lead", origin="offline-search")
            for url in (self.batches.pop(0) if self.batches else [])
        ]


@dataclass(frozen=True)
class Payload:
    url: str
    content: bytes


class Sources:
    """Fixed provider endpoints only. No redirects, proxy settings or retries."""

    def __init__(self, context, evidence, images):
        self.keyless_only = False
        self.discovery = None
        self.lane = "pricing"
        self.calls = []
        self.results_seen = 0
        self.stores = None
        self.context, self.evidence, self.images = context, evidence, images

    async def query(self, host, path, params, *, post=False):
        if len(self.calls) >= 6:
            raise LookupError("search-budget")
        url = f"https://{host}{path}"
        detail = (
            not post
            and host in CATALOGS
            and re.fullmatch(r"/public-api/v1/products/[a-z0-9-]{1,100}", path)
        )
        if not detail and (host, path, post) not in {
            ("api.tavily.com", "/search", True),
            (GAMES, "/api/1.0/deals", False),
            (GAMES, "/api/1.0/stores", False),
            *((domain, "/public-api/v1/products", False) for domain in CATALOGS),
        }:
            raise ValueError("Unexpected provider endpoint")
        self.calls.append(url)
        if self.keyless_only:
            payload = json.dumps(params).encode() if post else None
            if not post and params:
                url += "?" + urlencode(params)
            try:
                reply = await asyncio.wait_for(
                    asyncio.to_thread(get_document, url, search_body=payload, accept="application/json"), 10
                )
            except (http.client.HTTPException, OSError) as exc:
                raise LookupError("provider-unavailable") from exc
            if reply.status != 200:
                raise LookupError(f"provider-http-{reply.status}")
            if "json" not in reply.mime or len(reply.body) > MAX_BODY:
                raise LookupError("invalid-provider-response")
            return json.loads(reply.body, parse_float=Decimal), Payload(url, reply.body)
        async with httpx2.AsyncClient(
            trust_env=False, timeout=9, follow_redirects=False, headers={"User-Agent": "PriceReview/1.0"}
        ) as client:
            if post:
                key = (
                    os.getenv("TAVILY_API_KEY", "").strip()
                    if not self.keyless_only and os.getenv("PRICING_SEARCH") == "tavily-free"
                    else ""
                )
                headers = {"Authorization": f"Bearer {key}"} if key else {"X-Tavily-Access-Mode": "keyless"}
                kwargs = dict(headers=headers, json=params)
            else:
                kwargs = dict(params=params)
            async with client.stream("POST" if post else "GET", url, **kwargs) as response:
                if response.status_code != 200:
                    raise LookupError(f"provider-http-{response.status_code}")
                if "json" not in response.headers.get("content-type", ""):
                    raise LookupError("invalid-provider-response")
                body = bytearray()
                async for block in response.aiter_bytes(chunk_size=65536):
                    if len(body) + len(block) > 2_000_000:
                        raise LookupError("invalid-provider-response")
                    body.extend(block)
                # Only the response URL and bounded public JSON can reach the evidence renderer.
                return json.loads(body, parse_float=Decimal), Payload(str(response.url), bytes(body))

    async def web_results(self, query):
        """Shared, bounded search response. Callers must approve each URL before visiting."""
        if self.discovery:
            leads = await self.discovery.search(query, self.calls, self.lane)
            self.results_seen += len(leads)
            return leads
        data, _ = await self.query(
            "api.tavily.com",
            "/search",
            {
                "query": query[:180],
                "max_results": 6,
                "search_depth": "basic",
                "include_answer": False,
            },
            post=True,
        )
        self.results_seen += len(data["results"][:6])
        return data["results"][:6]

    async def search(self, query):
        leads = []
        for row in await self.web_results(query):
            if not isinstance(row, dict) or not isinstance(row.get("title"), str):
                continue
            url = (safe if self.keyless_only else public_url)(row.get("url"))
            # Discard documents, help pages and categories before counting product leads.
            if url and (
                product_link(url, row.get("title", ""))
                or self.keyless_only
                and urlsplit(url).path.endswith((".htm", ".html"))
            ):
                leads.append(Listing(url=url, origin="web-search", source="lead"))
        if self.discovery:
            self.discovery.trace.append(
                f"Discovery pricing {len(leads)} potential product links after URL and page-type checks"
            )
        return leads

    async def api_image(self, response, excerpt):
        """An unedited Chromium view of the provider response. Never mark this as a store page."""
        url = str(response.url)
        source = url.split("?")[0]
        page = await self.context.new_page()
        try:

            async def serve(route):
                if route.request.url == url and route.request.resource_type == "document":
                    await route.fulfill(body=response.content, content_type="application/json")
                else:
                    await route.abort()

            await page.route("**/*", serve)
            await page.goto(url, timeout=5000)
            visible = await page.locator("body").inner_text(timeout=2000)
            if not all(part in visible for part in excerpt) or len(visible) > 3000:
                return None
            png = await page.screenshot(type="png", timeout=4000)
            if len(png) > 2_000_000:
                return None
            key = f"api-{len(self.images) + 1:02}"
            self.images[key] = png
            self.evidence[key] = Evidence(
                source_url=source,
                final_url=source,
                captured_at=datetime.now(timezone.utc),
                capture_status="observed",
                excerpt="API response · " + " · ".join(excerpt)[:440],
                image=ImageRef(original=key, sha256=sha256(png).hexdigest()),
            )
            return key
        finally:
            await page.close()

    async def product(self, url):
        parts = urlsplit(url)
        host = parts.hostname
        if not catalog_product(url):
            raise ValueError("Expected a single catalog item")
        data, response = await self.query(host, "/public-api/v1" + parts.path, {})
        record = data["product"]
        if record["url"] != parts.path or record["handle"] != parts.path.split("/")[-1]:
            raise LookupError("invalid-provider-response")
        variants = record["variants"]
        if not isinstance(variants, list) or len(variants) != 1:
            raise LookupError("catalog-variant-uncertain")
        v = variants[0]
        if type(v["in_stock"]) is not bool or v["in_stock"] is not record["in_stock"]:
            raise LookupError("invalid-provider-response")
        barcode = str(v.get("barcode") or "")
        valid = bool(gtin(barcode))
        item = Identity(
            name=record["title"],
            brand=record["vendor"] or "",
            mpn=v.get("mpn") or "",
            gtin=barcode if valid else "",
            sku=v["sku"] or "",
            variant="" if v.get("title") in ("Default", "Default Title") else v.get("title") or "",
        )
        return Listing(
            url=url,
            product=item,
            source="api",
            origin="retail-catalog",
            seller=OPERATOR,
            provider_id=record["handle"],
            quoted_at=datetime.now(timezone.utc),
            response_sha256=sha256(response.content).hexdigest(),
            price=v["price"],
            currency=v["price_currency"],
            available=v["in_stock"],
            metadata_fields=[k for k, value in item.model_dump().items() if value]
            + ["price", "currency", "availability"]
            + (["unverified-barcode"] if barcode and not valid else []),
        )

    async def catalog(self, host, query):
        if host not in CATALOGS:
            raise ValueError("Unsupported catalog")
        data, response = await self.query(host, "/public-api/v1/products", {"q": query, "per_page": 4})
        quotes = []
        quoted_at = datetime.now(timezone.utc)
        for row in data["products"][:4]:
            handle = row["handle"]
            if not re.fullmatch("[a-z0-9-]{1,100}", handle):
                continue
            url = f"https://{host}/products/{handle}"
            product = Identity(name=row["title"], brand=row["vendor"] or "", sku=row["sku"] or "")
            quotes.append(
                Listing(
                    url=url,
                    source="api",
                    origin="retail-catalog",
                    provider_id=handle,
                    issues=[] if row.get("variant_count") == 1 else ["catalog-variant-uncertain"],
                    product=product,
                    seller=OPERATOR,
                    currency=row["price_currency"],
                    price=row["price"],
                    quoted_at=quoted_at,
                    response_sha256=sha256(response.content).hexdigest(),
                    available=row["in_stock"],
                )
            )
        return quotes

    async def games(self, product_url):
        """Resolve a supplied Steam app to independent store quotes via CheapShark."""
        if not re.fullmatch(r"https://store\.steampowered\.com/app/\d+/(?:[A-Za-z0-9_-]+/?)?", product_url):
            raise ValueError("Expected a Steam app URL")
        app = urlsplit(product_url).path.split("/")[2]
        if self.stores is None:
            stores, _ = await self.query(GAMES, "/api/1.0/stores", {})
            self.stores = {str(s["storeID"]): s["storeName"] for s in stores}
        names = self.stores
        rows, response = await self.query(GAMES, "/api/1.0/deals", {"steamAppID": app, "pageSize": 8})
        own = next((row for row in rows if row["storeID"] == "1" and str(row["steamAppID"]) == app), None)
        if not own or not own.get("gameID"):
            raise LookupError("merchant-quote-unavailable")
        key = await self.api_image(response, [own["title"], str(own["salePrice"])])
        quotes = []
        quoted_at = datetime.now(timezone.utc)
        for row in rows:
            if row["gameID"] != own["gameID"] or str(row.get("steamAppID")) != app:
                continue
            deal = row["dealID"]
            if not re.fullmatch(r"[a-zA-Z0-9%+_=-]{8,180}", deal):
                continue
            # Provider-required outbound link, never a fetch target.
            quotes.append(
                Listing(
                    url=None,
                    source="api",
                    origin="cheapshark",
                    seller=names[row["storeID"]],
                    provider_id=str(row["gameID"]),
                    quoted_at=quoted_at,
                    response_sha256=sha256(response.content).hexdigest(),
                    deal_link="https://www.cheapshark.com/redirect?dealID=" + deal,
                    product=Identity(name=row["title"], kind="PC game", model="Steam App " + app),
                    price=row["salePrice"],
                    currency="USD",
                    evidence_id=key,
                )
            )
        primary = [x for x in quotes if x.seller == names["1"]]
        if len(primary) != 1:
            raise LookupError("merchant-quote-unavailable")
        return primary[0], [x for x in quotes if x.seller != names["1"]]
