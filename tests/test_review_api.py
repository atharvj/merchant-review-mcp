"""Offline contract and protocol tests. No web pages, keys or live providers."""

import asyncio
import base64
import json
import unittest
from hashlib import sha256
from pathlib import Path
from unittest.mock import patch

from httpx2 import ASGITransport, AsyncClient
from jsonschema import Draft202012Validator
from mcp import Client
from mcp.server import MCPServer
from pydantic import ValidationError

from review_api.__main__ import install, settings
from review_api.contract import ReviewRequest, Run
from review_api.export import artifacts
from review_api.samples import CASES
from review_api.service import ReviewService

ROOT = Path(__file__).resolve().parents[1] / "examples" / "reviews"


def read(name):
    return json.loads((ROOT / f"{name}.json").read_text())


class ContractTests(unittest.TestCase):
    def test_exported_schemas_and_examples(self):
        for name in ("request", "run"):
            schema = read(name + ".schema")
            Draft202012Validator.check_schema(schema)
            validator = Draft202012Validator(schema)
            for case in CASES:
                payload = read(case + ".request" if name == "request" else case)
                validator.validate(payload)
                (ReviewRequest if name == "request" else Run).model_validate(payload)
        for name, data in artifacts():
            self.assertEqual((ROOT / name).read_bytes(), data, name)

    def test_unknown_blocked_and_mismatched_references(self):
        for case, path, replacement in [
            ("returns", ("summary", "evidence_ids"), ["absent"]),
            ("returns", ("pricing", "offers", 0, "evidence_id"), "missing"),
            ("returns", ("evidence", "store-policy", "image", "original"), "seller-policy"),
            ("service", ("website", "observations", 0, "evidence_ids"), ["feedback"]),
            ("service", ("summary", "evidence_ids"), ["policy", "feedback"]),
            ("service", ("gaps", 0, "evidence_ids"), ["unknown"]),
            ("service", ("evidence", "feedback", "excerpt"), "Unverified text"),
        ]:
            run = read(case)
            node = run["result"]
            for part in path[:-1]:
                node = node[part]
            node[path[-1]] = replacement
            with self.subTest(path=path), self.assertRaises(ValidationError):
                Run.model_validate(run)

    def test_bad_version_state_time_and_source(self):
        for change in ({"status": "failed"}, {"error": "timeout"}, {"status": "partial"},
                       {"schema_version": "2.0"}, {"updated_at": "2026-01-01T09:00:00+09:00"}):
            with self.assertRaises(ValidationError):
                Run.model_validate(read("returns") | change)
        for value in ("file:///tmp/image", "https://u:p@s.example", "https://s.example/?token=x",
                      "https://s.example/#fragment", "https://s.example/../local"):
            run = read("service")
            run["result"]["evidence"]["policy"]["source_url"] = value
            with self.assertRaises(ValidationError):
                Run.model_validate(run)


class ProtocolTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.server = MCPServer("Test")
        self.service = ReviewService()
        install(self.server, self.service, settings(8010))
        self.http = AsyncClient(transport=ASGITransport(app=self.server.streamable_http_app()),
                                base_url="http://127.0.0.1:8010")
        self.addAsyncCleanup(self.http.aclose)

    async def start(self, case):
        response = await self.http.post("/v1/reviews", json=read(case + ".request"))
        self.assertEqual(response.status_code, 202, response.text)
        run = Run.model_validate(response.json())
        self.assertEqual(run.status, "queued")
        self.assertEqual(response.headers["location"], f"/v1/reviews/{run.run_id}")
        return response.headers["location"]

    async def finish(self, path):
        async with asyncio.timeout(5):
            while True:
                response = await self.http.get(path)
                self.assertEqual(response.status_code, 200)
                data = response.json()
                Run.model_validate(data)
                if data["status"] not in ("queued", "running"):
                    return data
                await asyncio.sleep(0.005)

    async def test_returns(self):
        data = await self.finish(await self.start("returns"))
        self.assertEqual(data["status"], "complete")
        result = data["result"]
        self.assertEqual(result, read("returns")["result"])
        pricing = result["pricing"]
        self.assertEqual((pricing["sample_median"], pricing["difference_percent"]), (100, -36))
        self.assertEqual([o["price"] for o in pricing["offers"] if o["role"] == "comparable"], [98, 102])
        self.assertEqual([(o["price"], o["reason"]) for o in pricing["offers"] if o["role"] == "excluded"],
                         [(39, "refurbished")])
        self.assertEqual(result["conflicts"][0]["evidence_ids"], ["store-policy", "seller-policy"])
        self.assertIn("Who handles refunds", result["questions"][0])
        complaints = result["reviews"]["observations"]
        self.assertEqual(len({o["evidence_ids"][0] for o in complaints}), 2)
        self.assertTrue(all(o["kind"] == "customer_allegation" for o in complaints))
        self.assertNotIn("risk_level", json.dumps(data))

    async def test_hosted_payment(self):
        data = await self.finish(await self.start("payment"))
        self.assertEqual(data["status"], "complete")
        result = data["result"]
        payment = result["evidence"]["payment"]
        self.assertNotEqual(payment["final_url"], payment["source_url"])
        self.assertEqual(payment["excerpt"], result["evidence"]["terms"]["excerpt"])
        self.assertEqual(result["conflicts"], [])
        self.assertEqual(result["reviews"]["complaint_count"], 0)
        self.assertEqual(result["reviews"]["written_count"], 1)

    async def test_partial_service(self):
        path = await self.start("service")
        data = await self.finish(path)
        self.assertEqual(data["status"], "partial")
        result = data["result"]
        self.assertEqual(result["pricing"]["coverage"], "not_applicable")
        self.assertEqual(result["reviews"]["coverage"], "unverified")
        self.assertIsNone(result["reviews"]["written_count"])
        self.assertEqual(result["website"]["coverage"], "covered")
        self.assertIn("24 hours", result["evidence"]["policy"]["excerpt"])
        self.assertEqual(result["gaps"][0]["evidence_ids"], ["feedback"])
        for key in ("feedback", "policy"):
            response = await self.http.get(f"{path}/evidence/{key}")
            self.assertEqual(response.status_code, 404)
            self.assertEqual(response.json()["error"], "image_unavailable")

    async def test_run_isolation_and_integrity(self):
        a, b, c = await asyncio.gather(self.start("returns"), self.start("payment"), self.start("returns"))
        self.assertEqual(len({a, b, c}), 3)
        first, _, third = await asyncio.gather(self.finish(a), self.finish(b), self.finish(c))
        for path, code in [("/v1/reviews/unknown", "run_not_found"),
                           (f"{b}/evidence/store-policy", "evidence_not_found"),
                           (f"{a}/evidence/unknown", "evidence_not_found"),
                           ("/v1/reviews/unknown/evidence/store-policy", "run_not_found")]:
            response = await self.http.get(path)
            self.assertEqual(response.status_code, 404)
            self.assertEqual(response.json()["error"], code)
        self.service.images[first["run_id"]]["store-policy"] = b"corrupted"
        self.assertEqual((await self.http.get(f"{a}/evidence/store-policy")).status_code, 404)
        image = await self.http.get(f"{c}/evidence/store-policy")
        self.assertEqual(image.headers["content-type"], "image/png")
        self.assertEqual(sha256(image.content).hexdigest(),
                         third["result"]["evidence"]["store-policy"]["image"]["sha256"])

    async def test_no_live_fallback_or_input_echo(self):
        payload = read("returns.request")
        for change in [{"mode": "live"}, {"case_id": "unknown"}, {"case_id": None},
                       {"merchant_name": "Someone else"}, {"extra": "untrusted"},
                       {"review_urls": ["https://other.example"]}, {"storefront_url": "https://s.example/?key=hidden"}]:
            response = await self.http.post("/v1/reviews", json=payload | change)
            self.assertEqual(response.status_code, 422)
            self.assertNotIn("hidden", response.text)
        response = await self.http.post("/v1/reviews", json={
            "mode": "live", "merchant_name": "Demo", "storefront_url": "https://site.example",
        })
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.json(), {"error": "live_unavailable"})
        self.assertFalse(self.service.runs)

    async def test_local_transport_checks(self):
        for headers, expected in [({"Host": "other.example"}, 421), ({"Origin": "https://other.example"}, 403)]:
            response = await self.http.post("/v1/reviews", json=read("returns.request"), headers=headers)
            self.assertEqual(response.status_code, expected)
        response = await self.http.post("/v1/reviews", json={"name": "a" * 33000})
        self.assertEqual(response.status_code, 413)
        self.assertFalse(self.service.runs)

    async def test_pending_capacity_and_eviction(self):
        self.service.capacity = 1
        with patch("review_api.service.asyncio.to_thread", return_value=None) as worker:
            started, release = asyncio.Event(), asyncio.Event()

            async def pause(*args):
                started.set()
                await release.wait()
                raise RuntimeError("private details")

            worker.side_effect = pause
            path = await self.start("service")
            await asyncio.wait_for(started.wait(), 1)
            self.assertEqual((await self.http.get(path)).json()["status"], "running")
            self.assertEqual((await self.http.get(f"{path}/evidence/policy")).status_code, 409)
            busy = await self.http.post("/v1/reviews", json=read("payment.request"))
            self.assertEqual(busy.status_code, 503)
            release.set()
            data = await self.finish(path)
            self.assertEqual(data["error"], "execution_failed")
            self.assertNotIn("private details", str(data))
        await self.finish(await self.start("payment"))
        self.assertEqual((await self.http.get(path)).status_code, 404)

    async def test_timeout(self):
        self.service.timeout = 0
        data = await self.finish(await self.start("payment"))
        self.assertEqual(data["status"], "failed")
        self.assertEqual(data["error"], "timeout")
        self.assertIsNone(data["result"])

    async def test_same_runs_and_png_across_protocols(self):
        async with Client(self.server) as client:
            started = await client.call_tool("start_review", {"request": read("returns.request")})
            self.assertFalse(started.is_error)
            run_id = started.structured_content["run_id"]
            data = await self.finish(f"/v1/reviews/{run_id}")
            for key in ("store-policy", "seller-policy"):
                image = await client.call_tool("get_review_image", {"run_id": run_id, "evidence_id": key})
                self.assertEqual(image.content[0].mime_type, "image/png")
                png = base64.b64decode(image.content[0].data, validate=True)
                self.assertEqual(png, (ROOT / "images" / f"{key}.png").read_bytes())
                self.assertEqual(sha256(png).hexdigest(), data["result"]["evidence"][key]["image"]["sha256"])
            other = await self.finish(await self.start("service"))
            polled = await client.call_tool("get_review", {"run_id": other["run_id"]})
            self.assertEqual(polled.structured_content, other)
