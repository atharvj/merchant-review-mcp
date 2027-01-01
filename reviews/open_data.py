"""Mangrove subject lookup. Send only a public merchant origin or a named shop location."""

import asyncio
import http.client
import json
import math
import re
from datetime import datetime, timezone
from hashlib import sha256
from html import escape
from urllib.parse import parse_qs, quote, urlencode, urlsplit

from playwright.async_api import Error

from review_api.contract import ImageRef
from website.navigation import MAX_BODY, get_document
from website.public import denied, safe

from .browser import normalized
from .schema import Attempt, Proof, Review

API = "https://api.mangrove.reviews/reviews"


def place(name, lat, lon):
    if not name.strip() or len(name) > 100 or not (-90 <= lat <= 90 and -180 <= lon <= 180):
        raise ValueError("Invalid merchant location")
    return f"geo:{lat:.6f},{lon:.6f}?q={quote(name, safe='')}&u=30"


def subject_for(request):
    """A domain cannot independently confirm a branch or a seller on a marketplace."""
    if request.address or request.seller_id or request.product:
        return None
    if not request.location:
        return request.storefront_url.rstrip("/")
    pair = re.fullmatch(r"(-?\d{1,2}(?:\.\d+)?),\s*(-?\d{1,3}(?:\.\d+)?)", request.location)
    if pair and request.merchant_name and re.fullmatch(r"[\w &'’.-]{2,100}", request.merchant_name):
        try:
            return place(request.merchant_name, float(pair[1]), float(pair[2]))
        except ValueError:
            return None


def coords(subject):
    p = urlsplit(subject)
    lat, lon = map(float, p.path.split(","))
    names = parse_qs(p.query).get("q", [])
    if (
        p.scheme != "geo"
        or len(names) != 1
        or not normalized(names[0])
        or not (-90 <= lat <= 90 and -180 <= lon <= 180)
    ):
        raise ValueError
    return normalized(names[0]), math.radians(lat), math.radians(lon)


def matches(expected, actual):
    if expected.startswith("https://"):
        return actual in (expected, expected + "/")
    a, x, y = coords(expected)
    b, u, v = coords(actual)
    metres = 6371000 * math.hypot(x - u, (y - v) * math.cos(x))
    return a == b and metres <= 30


def experience(text):
    # Avoid counting app ratings, features and site endorsements as merchant reviews.
    return bool(
        re.search(
            r"\b(?:order(?:ed|ing|s)?|lieferung|versand|bestell\w*|shipping|shipped|deliver\w*|"
            r"customer[s]?|payment|support|paid|paying|billing|store|shops?|return(?:s|ed)?|refund\w*|"
            r"service|hired|bought|purchas\w*|prices?|sales|staff|seller\w*|parcel|abonnement|tarifs?|expédition|livraison|commande|reçu)\b",
            text,
            re.I,
        )
    )


def unpack(row, subject, now):
    payload = row["payload"]
    meta = payload.get("metadata", {})
    signature = row["signature"]
    text = payload.get("opinion", "").strip()
    if (
        not matches(subject, payload["sub"])
        or meta.get("is_affiliated")
        or meta.get("data_source")
        or not re.fullmatch(r"[\w-]{64,128}", signature, re.ASCII)
        or not 24 <= len(text) <= 4000
        or len(text.split()) < 5
        or not 0 < payload["iat"] <= now.timestamp()
        or (subject.startswith("https://") and not experience(text))
    ):
        return
    return text, signature, datetime.fromtimestamp(payload["iat"], timezone.utc).date()


async def attach(ctx, task, subject, attempt, row, checksum, now, *, platform="Mangrove", endpoint=API):
    text, signature, posted = row
    key = f"api-review-{len(task.images) + 1:02}"
    page = await ctx.new_page()
    try:
        await page.set_content(
            '<meta charset="utf-8"><style>body{font:22px/1.45 sans-serif;padding:45px;overflow-wrap:anywhere}article{white-space:pre-wrap}</style>'
            f"<strong>{escape(platform)} API · local transcript · {posted}</strong><p>{escape(subject)}</p>"
            f"<article>{escape(text)}</article>"
        )
        box = await page.locator("article").bounding_box()
        if not box or box["height"] > 5000:
            return
        png = await page.screenshot(type="png", full_page=True, timeout=4000)
    finally:
        await page.close()
    proof = Proof(
        platform=platform,
        origin="api",
        source_url=endpoint,
        final_url=endpoint,
        response_sha256=checksum,
        captured_at=now,
        capture_status="observed",
        excerpt=text[:440],
        image=ImageRef(original=key, sha256=sha256(png).hexdigest()),
    )
    review = Review(
        review_id=sha256(signature.encode()).hexdigest()[:24],
        source_id=signature,
        evidence_id=key,
        box=tuple(round(box[x]) for x in ("x", "y", "width", "height")),
        body=text,
        kind="independent-directory",
        origin="api-text",
        posted=posted,
    )
    task.records.append(review)
    task.images[key] = png
    task.evidence[key] = proof
    attempt.evidence_ids.append(key)


async def lookup(ctx, task, subject):
    if subject.startswith("geo:"):
        coords(subject)
    elif not safe(subject) or denied(subject) or subject != "https://" + urlsplit(subject).hostname:
        raise ValueError("Expected a public merchant origin")
    attempt = Attempt(via="mangrove", url=API, kind="independent-directory", signals=[subject])
    task.attempts.append(attempt)
    params = urlencode(
        dict(sub=subject, limit=20, opinionated="true", issuers="false", maresi_subjects="false")
    )
    try:
        reply = await asyncio.wait_for(
            asyncio.to_thread(get_document, API + "?" + params, accept="application/json"), 10
        )
        if reply.status != 200:
            attempt.status = f"provider-http-{reply.status}"
            return
        if reply.mime != "application/json" or len(reply.body) > MAX_BODY:
            raise ValueError
        rows = json.loads(reply.body)["reviews"]
        if not isinstance(rows, list):
            raise ValueError
    except (OSError, http.client.HTTPException):
        attempt.status = "provider-network"
        return
    except (KeyError, TypeError, ValueError):
        attempt.status = "invalid-provider-response"
        return
    checksum = sha256(reply.body).hexdigest()
    now = datetime.now(timezone.utc)
    attempt.located = len(rows)
    for record in rows[:20]:
        try:
            row = unpack(record, subject, now)
            if row and len(task.images) < 9 and len(attempt.evidence_ids) < 5:
                await attach(ctx, task, subject, attempt, row, checksum, now)
        except (
            KeyError,
            AttributeError,
            IndexError,
            ValueError,
            TypeError,
            OverflowError,
            OSError,
            Error,
        ):
            continue
    attempt.incomplete = len(rows) - len(attempt.evidence_ids)
    if attempt.evidence_ids:
        attempt.identity = "matched"
        attempt.status = "written"
    else:
        attempt.status = "no-matching-experience" if rows else "no-results"
