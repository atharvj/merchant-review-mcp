"""Free, stateless Exa MCP web search. Treat all returned URLs as untrusted leads."""

import asyncio
import http.client
import json
import re
from time import monotonic

from website.navigation import MAX_BODY, get_document

ENDPOINT = "https://mcp.exa.ai/mcp"
_pause_until = 0.0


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
    if result.get("isError") or data.get("error") or not result.get("content") or data.get("id") != 1:
        raise LookupError("provider-unavailable")
    leads = []
    for block in result["content"][:6]:
        if block.get("type") != "text":
            continue
        for title, url in re.findall(
            r"^Title: ([^\n]{1,600})\r?\nURL: (https://[^\s]+)", block.get("text", ""), re.M
        ):
            leads.append(dict(title=title.strip(), url=url))
    if not leads:
        raise LookupError("invalid-provider-response")
    return leads[:6]


class Discovery:
    def __init__(self):
        self.lock = asyncio.Lock()
        self.remaining = 4
        self.last = 0
        self.stopped = None

    async def search(self, query, calls):
        global _pause_until
        async with self.lock:
            if self.stopped or monotonic() < _pause_until:
                raise LookupError(self.stopped or "provider-paused")
            if self.remaining <= 0:
                raise LookupError("search-budget")
            await asyncio.sleep(max(0, self.last + 2 - monotonic()))
            self.remaining -= 1
            calls.append(ENDPOINT)
            body = json.dumps(
                dict(
                    jsonrpc="2.0",
                    id=1,
                    method="tools/call",
                    params=dict(
                        name="web_search_exa",
                        arguments=dict(
                            query=query[:180], numResults=5, contents={"highlights": {"maxCharacters": 180}}
                        ),
                    ),
                )
            ).encode()
            try:
                reply = await asyncio.wait_for(
                    asyncio.to_thread(get_document, ENDPOINT, search_body=body), 12
                )
                return results(reply)
            except (
                LookupError,
                OSError,
                ValueError,
                TypeError,
                AttributeError,
                http.client.HTTPException,
            ) as exc:
                self.stopped = "provider-paused"
                _pause_until = monotonic() + 3600
                if isinstance(exc, LookupError):
                    raise
                raise LookupError(self.stopped) from exc
            finally:
                self.last = monotonic()
