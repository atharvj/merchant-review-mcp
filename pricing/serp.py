"""Opt-in SerpApi free tier. No redirects, request logging, pagination or retries."""

import asyncio
import http.client
import json
import os
import re
from hashlib import sha256
from pathlib import Path
from urllib.parse import urlencode

from website.navigation import MAX_BODY, get_document

ENDPOINT = "https://serpapi.com/search.json"


def credential():
    if os.getenv("MERCHANT_SERPAPI_FREE") != "1":
        return ""
    if key := os.getenv("SERPAPI_KEY"):
        return key
    path = Path.home() / ".config/merchant-review/serpapi"
    try:
        if not path.is_symlink() and path.is_file() and not path.stat().st_mode & 0o077:
            return path.read_text().strip()
    except (OSError, UnicodeError):
        pass
    return ""


def configured():
    return bool(credential())


def request(path, params, key):
    # SerpApi requires a query credential. Never expose this URL to reports or HTTP loggers.
    reply = get_document(
        "https://serpapi.com/" + path + "?" + urlencode(dict(params, api_key=key)),
        accept="application/json",
    )
    if reply.status != 200 or reply.mime != "application/json" or len(reply.body) > MAX_BODY:
        raise ValueError
    data = json.loads(reply.body)
    if not isinstance(data, dict) or "error" in data:
        raise ValueError
    return data, sha256(reply.body).hexdigest()


def lookup(engine, term):
    key = credential()
    if not configured() or not re.fullmatch("[a-zA-Z0-9_-]{24,128}", key):
        raise LookupError("serpapi-disabled")
    if engine == "google_shopping":
        params = dict(q=term, gl="us", hl="en")
    elif engine == "google_maps":
        params = dict(q=term, type="search", hl="en")
    elif engine == "google_maps_reviews":
        params = {"data_id" if ":" in term else "place_id": term, "hl": "en"}
    else:
        raise ValueError("Unsupported engine")
    try:
        account, _ = request("account.json", {}, key)
        if (
            account.get("account_status") != "Active"
            or account.get("plan_monthly_price") != 0
            or account.get("plan_name", "").casefold() not in ("free", "free plan")
            or int(account.get("plan_searches_left", 0)) < 1
            or int(account.get("this_hour_searches", 0)) >= int(account.get("account_rate_limit_per_hour", 50))
        ):
            raise LookupError("serpapi-free-quota-unconfirmed")
        data, digest = request("search.json", dict(params, engine=engine), key)
        if key in json.dumps(data):
            raise ValueError
        return data, digest
    except (ValueError, TypeError, AttributeError, OverflowError, OSError, http.client.HTTPException):
        raise LookupError("serpapi-unavailable") from None


async def search(engine, term):
    return await asyncio.wait_for(asyncio.to_thread(lookup, engine, term), 20)
