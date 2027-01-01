"""Bounded Exa MCP and Tavily search. Treat all returned URLs as untrusted leads."""

import asyncio
from datetime import datetime, timezone
from hashlib import sha256
import http.client
import json
import os
import re
from email.utils import parsedate_to_datetime
from threading import Lock
from time import monotonic, time

from website.navigation import MAX_BODY, get_document

ENDPOINT = "https://mcp.exa.ai/mcp"
TAVILY = "https://api.tavily.com/search"
_pause_until = 0.0  # Exa only
_tavily_until = 0.0
_guard = Lock()
_next = {}


def delay(header, default):
    if header:
        try:
            return max(
                0,
                int(header)
                if header.isdecimal()
                else parsedate_to_datetime(header).timestamp() - time(),
            )
        except (ValueError, TypeError, OverflowError, OSError):
            pass
    return default


def results(reply):
    if reply.status != 200:
        raise LookupError(f"provider-http-{reply.status}")
    if len(reply.body) > MAX_BODY or reply.mime not in ("text/event-stream", "application/json"):
        raise LookupError("invalid-provider-response")
    payload = reply.body.decode()
    if reply.mime == "text/event-stream":
        payload = next(
            (
                line[5:]
                for line in payload.splitlines()
                if line.startswith("data:") and line[5:].strip().startswith("{")
            ),
            "",
        )
    data = json.loads(payload)
    result = data.get("result", {})
    if result.get("isError") or data.get("error"):
        message = str(data.get("error") or result.get("content", ""))[:2048]
        if re.search(r"rate.limit|too many requests|quota exceeded|\b429\b", message, re.I):
            raise LookupError("provider-rate-limit")
        raise LookupError("provider-unavailable")
    if data.get("id") != 1 or not isinstance(result.get("content"), list):
        raise LookupError("invalid-provider-response")
    if not result["content"] or all(
        re.fullmatch(r"no (?:search )?results(?: found)?[.]?", b.get("text", "").strip(), re.I)
        for b in result["content"]
    ):
        return []
    leads = []
    for block in result["content"][:10]:
        if block.get("type") != "text":
            continue
        for title, url in re.findall(
            r"^Title: ([^\n]{1,600})\r?\nURL: (https://[^\s]+)", block.get("text", ""), re.M
        ):
            leads.append(dict(title=title.strip(), url=url))
    if not leads:
        raise LookupError("invalid-provider-response")
    return leads[:10]


def body_for(endpoint, query):
    if endpoint == TAVILY:
        request = dict(query=query[:180], max_results=10, search_depth="basic", include_answer=False)
    else:
        request = dict(
            jsonrpc="2.0",
            id=1,
            method="tools/call",
            params=dict(
                name="web_search_exa",
                arguments=dict(
                    query=query[:180], numResults=10, contents={"highlights": {"maxCharacters": 180}}
                ),
            ),
        )
    return json.dumps(request).encode()


def parse(endpoint, reply):
    if endpoint == ENDPOINT:
        return results(reply)
    if reply.mime != "application/json" or len(reply.body) > MAX_BODY:
        raise LookupError("invalid-provider-response")
    rows = json.loads(reply.body).get("results")
    if not isinstance(rows, list) or not all(
        isinstance(r, dict) and isinstance(r.get("url"), str) and isinstance(r.get("title"), str)
        for r in rows
    ):
        raise LookupError("invalid-provider-response")
    return [{"url": r["url"], "title": r["title"]} for r in rows[:10]]


class Discovery:
    """Per-investigation reservations, shared per-service pacing and backoff."""

    def __init__(self, *, fallback=False):
        self.remaining = {"pricing": 6, "reviews": 4}
        self.trace = []
        self.responses = []
        self.key = (
            os.getenv("TAVILY_API_KEY", "").strip()
            if os.getenv("PRICING_SEARCH") == "tavily-free"
            else ""
        )
        self.order = [ENDPOINT]
        if fallback:
            self.order = [TAVILY, ENDPOINT] if self.key else [ENDPOINT, TAVILY]
            if not self.key and os.getenv("PRICING_SEARCH") == "tavily-free":
                self.trace.append("Discovery missing TAVILY_API_KEY. Using public search only.")

    async def invoke(self, endpoint, query, calls, lane):
        global _pause_until, _tavily_until
        while True:
            with _guard:
                now = monotonic()
                if now < (_pause_until if endpoint == ENDPOINT else _tavily_until):
                    raise LookupError("provider-paused")
                wait = _next.get(endpoint, 0) - now
                if wait <= 0:
                    _next[endpoint] = now + 2
                    break
            await asyncio.sleep(wait)
        self.remaining[lane] -= 1
        calls.append(endpoint)
        options = {"tavily_key": self.key} if endpoint == TAVILY and self.key else {}
        try:
            reply = await asyncio.wait_for(
                asyncio.to_thread(
                    get_document, endpoint, search_body=body_for(endpoint, query), **options
                ),
                12,
            )
            code = reply.status
            if code != 200:
                if code in (429, 503) or reply.retry_after:
                    until = monotonic() + delay(reply.retry_after, 60 if code == 429 else 15)
                    with _guard:
                        if endpoint == ENDPOINT:
                            _pause_until = max(_pause_until, until)
                        else:
                            _tavily_until = max(_tavily_until, until)
                raise LookupError(f"provider-http-{code}")
            try:
                rows = parse(endpoint, reply)
                provider = "tavily" if endpoint == TAVILY else "exa"
                self.responses.append(
                    (lane, provider, datetime.now(timezone.utc), sha256(reply.body).hexdigest(), rows)
                )
                return rows
            except LookupError as exc:
                if endpoint == ENDPOINT and str(exc) == "provider-rate-limit":
                    with _guard:
                        _pause_until = max(_pause_until, monotonic() + delay(reply.retry_after, 60))
                raise
        except TimeoutError:
            raise LookupError("provider-timeout") from None
        except (OSError, http.client.HTTPException):
            raise LookupError("provider-network") from None
        except (ValueError, TypeError, AttributeError, KeyError, IndexError):
            raise LookupError("invalid-provider-response") from None

    async def search(self, query, calls, lane="pricing"):
        reason = "search-budget"
        empty = False
        for endpoint in self.order:
            if not self.remaining[lane]:
                break
            label = "exa" if endpoint == ENDPOINT else ("tavily-keyed" if self.key else "tavily-public")
            try:
                leads = await self.invoke(endpoint, query, calls, lane)
            except LookupError as exc:
                reason = str(exc)
                self.trace.append(f"Discovery {lane} {label} {reason}")
                continue
            self.trace.append(f"Discovery {lane} {label} {len(leads)} leads")
            if leads:
                return leads
            empty = True
        if empty:
            return []
        raise LookupError(reason)
