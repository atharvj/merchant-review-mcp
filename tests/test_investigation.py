import asyncio
import base64
import os
import unittest
from hashlib import sha256
from unittest.mock import AsyncMock, patch

from httpx2 import ASGITransport, AsyncClient
from mcp import Client
from mcp.server import MCPServer
from pydantic import ValidationError

from investigation.agent import Agent
from investigation.fixtures import DIRECTORY, change, scenario
from investigation.schema import Request, Run, replay
from review_api.__main__ import install, settings
from review_api.samples import CASES
from review_api.service import Problem, ReviewService


class Master(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        env = patch.dict(os.environ, {"INVESTIGATION_MODEL": "", "WEBSITE_LOCAL_MODEL": ""})
        env.start()
        self.addCleanup(env.stop)
        self.s = ReviewService(capacity=2)
        self.server = MCPServer("test")
        install(self.server, self.s, settings(8010), master=True)
        self.http = AsyncClient(
            transport=ASGITransport(app=self.server.streamable_http_app()), base_url="http://127.0.0.1:8010"
        )
        self.addAsyncCleanup(self.http.aclose)

    async def test_legacy_mcp_envelope(self):
        async with Client(self.server, read_timeout_seconds=60) as client:
            payload = CASES["returns"].model_dump(mode="json")
            response = await client.call_tool("start_review", {"request": payload})
            run_id = response.structured_content["run_id"]
            await asyncio.gather(*self.s.tasks)
            result = await client.call_tool("get_review", {"run_id": run_id})
            self.assertEqual(result.structured_content["schema_version"], "1.0")
            self.assertEqual(
                result.structured_content, (await self.http.get("/v1/reviews/" + run_id)).json()
            )

    async def test_lanes(self):
        # Hold a website slot and prove other specialists can run concurrently.
        async with self.s.limits.slots["website"]:
            with self.assertRaises(Problem):
                await self.s.website(None)

            async def op(request):
                await asyncio.sleep(0.01)
                raise TimeoutError()

            for cache in (self.s.price_runs, self.s.review_runs):
                with self.assertRaises(Problem) as err:
                    await self.s._specialist(None, op, cache, 1)
                self.assertEqual(err.exception.status, 504)

    async def test_transport(self):
        root = "/v2/investigations"
        req = replay("refunds").model_dump(mode="json")
        self.assertEqual(
            (await self.http.post(root, json=req, headers={"Host": "evil.example"})).status_code, 421
        )
        self.assertEqual((await self.http.post(root, json=req | {"location": "Other"})).status_code, 422)
        self.assertEqual(
            (
                await self.http.post(
                    root, json={"merchant_name": "Store", "storefront_url": "https://store.example/"}
                )
            ).status_code,
            503,
        )
        async with Client(self.server, read_timeout_seconds=60) as client:
            out = await client.call_tool("start_investigation", {"request": req})
            self.assertFalse(out.is_error)
            key = out.structured_content["run_id"]
            other = await self.http.post(root, json=replay("consistent").model_dump())
            self.assertEqual(other.status_code, 202)
            other_path = other.headers["Location"]
            self.assertEqual((await self.http.post(root, json=req)).status_code, 503)
            self.assertEqual((await self.http.delete(other_path)).json()["status"], "cancelled")
            await asyncio.gather(*self.s.tasks, return_exceptions=True)
            data = (await self.http.get(root + "/" + key)).json()
            self.assertEqual(data["status"], "completed", data.get("error"))
            self.assertEqual(
                data, (await client.call_tool("get_investigation", dict(run_id=key))).structured_content
            )
            self.s.review_runs.clear()
            for eid, ref in data["result"]["evidence"].items():
                suffix = "/evidence/" + eid
                block = (
                    await client.call_tool("get_review_image", dict(run_id=key, evidence_id=eid))
                ).content[0]
                raw = base64.b64decode(block.data)
                self.assertEqual(sha256(raw).hexdigest(), ref["sha256"])
                self.assertEqual((await self.http.get(root + "/" + key + suffix)).content, raw)
                self.assertEqual((await self.http.get(other_path + suffix)).status_code, 404)
            data["result"]["relationships"][0]["evidence_ids"] = ["missing"]
            with self.assertRaises(ValidationError):
                Run.model_validate(data)
            self.s.images[key][eid] = b"corrupt"
            with self.assertRaises(Problem):
                self.s.image(key, eid)

    async def test_neutral_review_context(self):
        run, _ = await Agent(replay("neutral")).investigate()
        self.assertEqual(run.status, "completed")
        self.assertFalse(run.result.relationships)
        self.assertFalse(run.result.reviews.summary.incident_counts)
        self.assertEqual(run.result.reviews.summary.category_counts, {"resolution": 1})
        self.assertNotIn("without a confirmed remedy", run.result.executive_summary)

    async def test_interpreter_fallback(self):
        provider = AsyncMock()
        provider.suggest.side_effect = ConnectionError("private")
        run, _ = await Agent(replay("refunds"), interpreter=provider).investigate()
        self.assertEqual(run.status, "completed")
        stats = run.result.usage.models["reviews"]
        self.assertEqual((stats.attempts, stats.successful, stats.fallbacks), (2, 0, 2))
        self.assertNotIn("private", run.model_dump_json())
        self.assertIn("36% below the $100 median", run.result.executive_summary)
        refund = next(f for f in run.result.relationships if f.code == "refunds")
        self.assertEqual({c.role for c in refund.citations}, {"support", "counter"})
        self.assertEqual(len({c.review_id for c in refund.citations}), 3)
        refund.citations[0].quote = "invented"
        with self.assertRaises(ValidationError):
            Run.model_validate_json(run.model_dump_json())

    async def test_change_and_failures(self):
        pages, provider = scenario("refunds")
        pages[DIRECTORY] = change(
            change(pages[DIRECTORY], "The refund never arrived.", "Excellent service!"),
            "I never received my refund.",
            "Great service!",
        )
        advisor = AsyncMock()
        advisor.decide.return_value = {"first": "visit", "target": "https://elsewhere.example/"}
        a = Agent(replay("refunds"), documents=(pages, provider), model=advisor)
        original = a.execute

        async def faulty(name, ctx):
            if name == "pricing":
                raise RuntimeError("sensitive")
            return await original(name, ctx)

        a.execute = faulty
        run, imgs = await a.investigate()
        self.assertEqual(run.status, "partial")
        self.assertNotIn("sensitive", run.model_dump_json())
        self.assertEqual(run.result.usage.mode, "fallback")
        self.assertEqual([f.code for f in run.result.relationships], ["terms"])
        self.assertTrue(imgs)
        self.assertNotIn("https://elsewhere.example/", a.nav.sent)

    async def test_deadline_preserves_finishes(self):
        a = Agent(replay("consistent"), timeout=8)
        original = a.execute

        async def slow(name, ctx):
            if name == "pricing":
                await asyncio.sleep(12)
            return await original(name, ctx)

        a.execute = slow
        run, _ = await a.investigate()
        self.assertEqual(run.status, "partial")
        self.assertEqual(run.progress["pricing"].state, "timeout")
        self.assertTrue(run.result.website.findings)

    async def test_validation(self):
        for url in ["http://localhost/", "https://example.org/?secret=x", "https://user@example.org"]:
            with self.assertRaises(ValidationError):
                Request(merchant_name="x", storefront_url=url)
        with self.assertRaises(ValidationError):
            Request(
                merchant_name="x",
                storefront_url="https://example.org",
                product_urls=["https://other.example/"],
            )
