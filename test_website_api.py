"""Transport parity, run isolation, and model boundaries."""

import base64
from hashlib import sha256
import os
import unittest
from unittest.mock import AsyncMock, MagicMock, patch

from httpx2 import ASGITransport, AsyncClient
from mcp import Client
from mcp.server import MCPServer

from review_api.__main__ import install, settings
from review_api.service import ReviewService
from website.agent import synthetic
from website.planner import prioritize


class WebsiteAPITests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.server = MCPServer("Browser tests")
        self.service = ReviewService(capacity=1)
        install(self.server, self.service, settings(8010), website=True)
        self.http = AsyncClient(transport=ASGITransport(app=self.server.streamable_http_app()),
                                base_url="http://127.0.0.1:8010")
        self.addAsyncCleanup(self.http.aclose)

    async def test_shared_evidence_and_eviction(self):
        async with Client(self.server, read_timeout_seconds=60) as client:
            result = await client.call_tool("investigate_website", {"request": synthetic("conflict").model_dump()})
            self.assertFalse(result.is_error, str(result.content)[:100])
            data = result.structured_content
            run = data["run_id"]
            response = await self.http.get(f"/v1/website/{run}")
            self.assertEqual(response.json(), data)
            self.assertEqual(data["comparison"]["outcome"], "possible-conflict")
            for key in data["comparison"]["evidence_ids"]:
                path = f"/v1/reviews/{run}/evidence/{key}"
                png = await self.http.get(path)
                self.assertEqual(png.headers["content-type"], "image/png")
                result = await client.call_tool("get_review_image", {"run_id": run, "evidence_id": key})
                self.assertEqual(png.content, base64.b64decode(result.content[0].data))
                self.assertEqual(sha256(png.content).hexdigest(), data["evidence"][key]["image"]["sha256"])
            response = await self.http.post("/v1/website", json=synthetic("processor").model_dump())
            self.assertEqual(response.json()["handoff"], "hosted-payment")
            self.assertEqual((await self.http.get(path)).status_code, 404)
            self.assertEqual((await self.http.get(f"/v1/website/{run}")).status_code, 404)

    async def test_guard_and_mode(self):
        body = synthetic("consistent").model_dump()
        for headers, code in [({"host": "untrusted.example"}, 421), ({"origin": "https://untrusted.example"}, 403)]:
            response = await self.http.post("/v1/website", json=body, headers=headers)
            self.assertEqual(response.status_code, code)
        response = await self.http.post("/v1/website", json=body | {"mode": "live"})
        self.assertEqual(response.status_code, 422)
        self.service.website_busy = True
        self.assertEqual((await self.http.post("/v1/website", json=body)).status_code, 503)

    async def test_model_cannot_invent_destinations(self):
        with patch.dict(os.environ, {"WEBSITE_LOCAL_MODEL": "example"}), patch("httpx2.AsyncClient") as cls:
            client = cls.return_value.__aenter__.return_value
            client.get = AsyncMock(return_value=MagicMock())
            client.post = AsyncMock(return_value=MagicMock())
            client.get.return_value.raise_for_status.return_value.json.return_value = {
                "models": [{"name": "example", "size": 10}]}
            answer = client.post.return_value.raise_for_status.return_value.json
            answer.return_value = {"message": {"content": '{"next_topic":"https://bad.example/"}'}}
            self.assertIsNone((await prioritize(["returns", "contact"], []))[0])
            answer.return_value = {"message": {"content": '{"next_topic":"returns"}'}}
            self.assertEqual((await prioritize(["returns", "contact"], []))[0], "returns")
