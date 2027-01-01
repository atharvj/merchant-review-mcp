"""Analyst-assisted Google Maps place reviews. Exact name and address required."""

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


async def collect(ctx, task, place):
    attempt = Attempt(
        via="serpapi-maps", url=serp.ENDPOINT, kind="independent-directory", signals=[place]
    )
    task.attempts.append(attempt)
    try:
        data, digest = await serp.search("google_maps_reviews", place)
        info = data.get("place_info") or {}
        if (
            data["search_parameters"].get("data_id" if ":" in place else "place_id") != place
            or not same(info.get("title"), task.req.merchant_name)
            or not same(info.get("address"), task.req.location)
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
                place,
                attempt,
                (text, source, stamp.date()),
                digest,
                now,
                platform="Google Maps via SerpApi",
                endpoint=serp.ENDPOINT,
            )
            if len(attempt.evidence_ids) >= 5:
                break
        attempt.status = "written" if attempt.evidence_ids else "no-written-results"
        attempt.identity = "matched"
    except (KeyError, TypeError, ValueError, AttributeError, TimeoutError, LookupError):
        attempt.status = "provider-unavailable"
