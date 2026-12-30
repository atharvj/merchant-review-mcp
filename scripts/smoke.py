"""Exercise both real transports over loopback. Uses only the published synthetic request."""

import argparse
import asyncio
import base64
import json
from hashlib import sha256
from pathlib import Path
from uuid import uuid4

from httpx2 import AsyncClient
from mcp import Client


async def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--port", default=8010, type=int)
    p.add_argument("--resume", help="ID from a previous synthetic run")
    args = p.parse_args()
    base = f"http://127.0.0.1:{args.port}"
    request = json.loads(Path("examples/investigation/request.json").read_bytes())
    root = "/v2/investigations"
    async with (
        AsyncClient(base_url=base, trust_env=False, timeout=15) as http,
        Client(base + "/mcp", read_timeout_seconds=60) as client,
    ):

        async def call(name, **data):
            response = await client.call_tool(name, data)
            assert not response.is_error, name
            return response.structured_content

        for path in ("/healthz", "/readyz"):
            assert (await http.get(path)).status_code == 200
        assert (await http.get(root, headers={"Host": "unapproved.example"})).status_code == 421
        assert (await http.get(root, headers={"Origin": "https://unapproved.example"})).status_code == 403
        if not args.resume:
            token = str(uuid4())
            queued = await call("start_investigation", request=request, idempotency_key=token)
            rid = queued["run_id"]
            retry = await http.post(root, json=request, headers={"Idempotency-Key": token})
            assert retry.status_code == 202 and retry.json()["run_id"] == rid
        else:
            rid = args.resume
        path = root + "/" + rid
        async with asyncio.timeout(120):
            while True:
                run = await call("get_investigation", run_id=rid)
                if run["status"] not in ("running", "queued"):
                    break
                await asyncio.sleep(0.5)
        assert run["request"] == request and run["status"] == "completed", run["status"]
        assert (await http.get(path)).json() == run
        history = await call("list_investigations", filters={"status": "completed", "limit": 100})
        assert any(i["run_id"] == rid for i in history["items"])
        report = run["result"]
        assert (
            report["environment"] == "synthetic"
            and "36% below the $100 median" in report["executive_summary"]
        )
        assert {f["code"] for f in report["relationships"]} == {"terms", "price-0", "refunds"}
        for key, item in report["evidence"].items():
            out = await client.call_tool("get_review_image", {"run_id": rid, "evidence_id": key})
            block = out.content[0]
            raw = base64.b64decode(block.data, validate=True)
            assert block.mime_type == "image/png" and raw.startswith(b"\x89PNG")
            assert sha256(raw).hexdigest() == item["sha256"]
            assert (await http.get(path + "/evidence/" + key)).content == raw
        assert len(report["evidence"]) >= 3
        print(report["executive_summary"])
        print(len(report["evidence"]), "PNGs verified over MCP and HTTP")
        print(rid)


if __name__ == "__main__":
    asyncio.run(main())
