import base64
from hashlib import sha256
import unittest

from httpx2 import ASGITransport, AsyncClient
from mcp import Client
from mcp.server import MCPServer

from pricing.agent import synthetic
from review_api.__main__ import install, settings
from review_api.service import ReviewService


class PriceAPI(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.server = MCPServer("Test")
        install(self.server, ReviewService(capacity=1), settings(8010), website=True, pricing=True)
        self.http = AsyncClient(transport=ASGITransport(app=self.server.streamable_http_app()),
                                base_url="http://127.0.0.1:8010")
        self.addAsyncCleanup(self.http.aclose)

    async def test_round_trip_and_eviction(self):
        async with Client(self.server, read_timeout_seconds=60) as client:
            payload = synthetic("h20").model_dump(mode="json")
            start = await client.call_tool("investigate_prices", {"request": payload})
            self.assertFalse(start.is_error, str(start.content)[:200])
            data = start.structured_content
            run = data["run_id"]
            self.assertEqual(data, (await self.http.get("/v1/prices/" + run)).json())
            self.assertEqual(data["products"][0]["pricing"]["difference_percent"], -36)
            self.assertEqual(len(data["evidence"]), 4)
            for key, source in data["evidence"].items():
                path = f"/v1/reviews/{run}/evidence/{key}"
                response = await client.call_tool("get_review_image", {"run_id": run, "evidence_id": key})
                raw = base64.b64decode(response.content[0].data, validate=True)
                self.assertEqual(raw, (await self.http.get(path)).content)
                self.assertEqual(sha256(raw).hexdigest(), source["image"]["sha256"])
            self.assertEqual((await self.http.get("/v1/website/" + run)).status_code, 404)
            next_run = await self.http.post("/v1/prices", json=synthetic("service").model_dump(mode="json"))
            self.assertEqual(next_run.json()["products"][0]["pricing"]["coverage"], "not_applicable")
            self.assertEqual((await self.http.get(path)).status_code, 404)

    async def test_guards(self):
        path = "/v1/prices"
        body = synthetic("h20").model_dump(mode="json")
        for header, code in [({"host": "wrong.example"}, 421), ({"origin": "https://wrong.example"}, 403)]:
            resp = await self.http.post(path, json=body, headers=header)
            self.assertEqual(resp.status_code, code)
        self.assertEqual((await self.http.post(path, json=body | {"mode": "automatic"})).status_code, 422)
        self.assertEqual((await self.http.get(path + "/no-run")).status_code, 404)
