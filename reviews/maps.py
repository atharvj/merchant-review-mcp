"""Resolve a single Maps branch and verify it again against review metadata."""

import re
from urllib.parse import urlsplit
from website.urls import site
from datetime import datetime, timezone
from hashlib import sha256

from pricing import serp
from .open_data import attach
from .schema import Attempt


def same(a, b):
    return bool(
        a
        and b
        and isinstance(a, str)
        and " ".join(a.casefold().split()) == " ".join(b.casefold().split())
    )


def resolve(data, domain, location):
    """Resolve one branch by provider website and optional address tokens."""
    rows = data.get("local_results") or [data.get("place_results")]
    matches = {}
    words = set(re.findall(r"\w+", (location or "").casefold()))
    for row in rows[:20]:
        if not isinstance(row, dict):
            continue
        website = urlsplit(row.get("website") or "")
        if (
            website.scheme not in ("http", "https")
            or not website.hostname
            or website.hostname.removeprefix("www.") != domain
        ):
            continue
        name, address, key = row.get("title"), row.get("address"), row.get("data_id")
        if (
            not isinstance(name, str)
            or not isinstance(address, str)
            or not name
            or not address
            or not re.fullmatch(r"0x[0-9a-f]+:0x[0-9a-f]+", key or "")
        ):
            continue
        if words <= set(re.findall(r"\w+", address.casefold())):
            matches[key] = (key, name, address)
    if len(matches) == 1:
        return next(iter(matches.values()))


async def discover(ctx, task):
    domain = site(task.req.storefront_url)
    loc = task.req.location or ""
    if re.search(r"secret|password|token|tvly-", loc, re.I):
        return
    if loc and (not re.fullmatch(r"[\w ,.'-]{1,90}", loc) or not re.search("[a-zA-Z]", loc)):
        return
    attempt = Attempt(via="maps-identity", url=serp.ENDPOINT, kind="independent-directory")
    task.attempts.append(attempt)
    task.sources.calls.append(serp.ENDPOINT)
    try:
        data, digest = await serp.search("google_maps", (domain + " " + loc).strip())
        branch = resolve(data, domain, loc)
        if not branch:
            attempt.status = "identity-unconfirmed"
            attempt.identity = "uncertain"
            task.gaps.append(
                "No unique Maps branch matched the domain and location. Supply a branch address."
            )
            return
        place, name, address = branch
        attempt.signals = [name, address, place, digest]
        attempt.identity = "matched"
        attempt.status = "branch-selected"
        task.sources.calls.append(serp.ENDPOINT)
        await collect(ctx, task, place, name, address)
    except (LookupError, TimeoutError, TypeError, ValueError, AttributeError):
        attempt.status = "provider-unavailable"


async def collect(ctx, task, place, name=None, address=None):
    attempt = Attempt(
        via="serpapi-maps", url=serp.ENDPOINT, kind="independent-directory", signals=[place]
    )
    task.attempts.append(attempt)
    try:
        data, digest = await serp.search("google_maps_reviews", place)
        info = data.get("place_info") or {}
        if (
            data["search_parameters"].get("data_id" if ":" in place else "place_id") != place
            or not same(info.get("title"), name or task.req.merchant_name)
            or not same(info.get("address"), address or task.req.location)
        ):
            attempt.status = "identity-unconfirmed"
            attempt.identity = "uncertain"
            return
        now = datetime.now(timezone.utc)
        seen = set()
        for row in data["reviews"][:10]:
            if not isinstance(row, dict):
                continue
            parts = row.get("extracted_snippet") or {}
            text = (parts.get("original") or row.get("snippet") or "").strip()
            rid = row.get("review_id")
            if (
                not isinstance(rid, str)
                or not rid
                or rid in seen
                or not 24 <= len(text) <= 4000
                or text.endswith(("...", "…"))
            ):
                continue
            try:
                stamp = datetime.fromisoformat(row["iso_date"])
                if not stamp.tzinfo or stamp > now:
                    continue
            except (KeyError, ValueError, TypeError):
                continue
            seen.add(rid)
            source = sha256((place + ":" + rid).encode()).hexdigest()
            await attach(
                ctx,
                task,
                f"{info['title']} · {info['address']} · {place}",
                attempt,
                (text, source, stamp.date()),
                digest,
                now,
                platform="Google Maps via SerpApi",
                endpoint=serp.ENDPOINT,
            )
            rating = row.get("rating")
            if (
                attempt.evidence_ids
                and task.records
                and task.records[-1].source_id == source
                and rating in (1, 2, 3, 4, 5)
            ):
                task.records[-1].rating = int(rating)
            if len(attempt.evidence_ids) >= 5:
                break
        attempt.status = "written" if attempt.evidence_ids else "no-written-results"
        attempt.identity = "matched"
    except (KeyError, TypeError, ValueError, AttributeError, TimeoutError, LookupError):
        attempt.status = "provider-unavailable"
