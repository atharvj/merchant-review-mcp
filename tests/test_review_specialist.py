"""Behavioral tests independent of provider availability."""

import base64
import os
import unittest
from datetime import date, timedelta
from hashlib import sha256
from unittest.mock import AsyncMock, patch

from httpx2 import ASGITransport, AsyncClient
from mcp import Client
from mcp.server import MCPServer
from pydantic import ValidationError

from review_api.__main__ import install, settings
from review_api.service import ReviewService
from reviews.agent import investigate
from reviews.browser import identify
from reviews.fixtures import OTHER, ROOT, SHOP, page
from reviews.interpret import Suggestions, interpret, rules
from reviews.report import aggregate
from reviews.schema import Report, Request, Review, synthetic
from website.navigation import Reply


class Behavior(unittest.IsolatedAsyncioTestCase):
    def test_request_guards(self):
        for data in (dict(review_urls=[OTHER]), dict(merchant_name="other"), dict(screenshot_ids=["../s"])):
            with self.assertRaises(ValidationError):
                Request.model_validate(synthetic("short").model_dump() | data)
        with self.assertRaises(ValidationError):
            Request(
                mode="manual", storefront_url=ROOT, merchant_name=SHOP, review_urls=["http://127.0.0.1/"]
            )
        with self.assertRaises(ValidationError):
            Request(mode="images", storefront_url=ROOT, merchant_name=SHOP, screenshot_ids=["/tmp/a.png"])

    def test_identity_needs_corroboration(self):
        data = dict(heading=SHOP, context=SHOP, sites=[])
        req = Request(mode="manual", storefront_url=ROOT, merchant_name=SHOP, review_urls=[OTHER])
        self.assertEqual(identify(req, OTHER, data)[0], "uncertain")
        data["sites"] = ["larkspur.example"]
        self.assertEqual(identify(req, OTHER, data)[0], "matched")
        for key in ["category", "product", "seller_id", "address", "location"]:
            changed = req.model_copy(update={key: "expected"})
            self.assertEqual(identify(changed, OTHER, data | {key: "different"})[0], "different")

    def test_website_only_requires_official_domain(self):
        req = Request(mode="automatic", storefront_url=ROOT)
        data = dict(heading=SHOP, context=SHOP, sites=[])
        self.assertNotEqual(identify(req, OTHER, data)[0], "matched")
        data["sites"] = ["larkspur.example"]
        self.assertEqual(identify(req, OTHER, data)[0], "matched")
        req.merchant_name = SHOP
        self.assertEqual(identify(req, ROOT, data | {"heading": "Customer reviews"})[0], "matched")

    def test_negation_and_resolution(self):
        self.assertNotIn("missing-refund", rules("I never had any problems getting a refund.")[0])
        self.assertNotIn("resolution", rules("I never received my refund.")[0])
        self.assertNotIn("missing-refund", rules("If they never received my refund, I would ask.")[0])
        self.assertEqual(rules("They sent the wrong item, but refunded me immediately.")[1], "resolved")

    async def test_model_cannot_add_unsupported_claim(self):
        row = Review(
            review_id="a",
            evidence_id="image",
            body="Great service!",
            kind="independent-directory",
            box=(1, 2, 100, 25),
            origin="browser-text",
        )
        provider = AsyncMock()
        provider.suggest.return_value = Suggestions(
            findings=[
                dict(category="positive", evidence_id="other", quote="Great service!"),
                dict(category="non-delivery", evidence_id="image", quote="Never arrived."),
                dict(category="missing-refund", evidence_id="image", quote="Great service!"),
            ]
        )
        await interpret(row, provider)
        self.assertEqual(row.method, "rules")
        self.assertEqual([f.category for f in row.findings], ["positive"])

    async def test_periods_do_not_mix_targets(self):
        report, _ = await investigate(synthetic("refund-disputes"))
        today = date(2026, 6, 1)
        rows = [
            report.records[0].model_copy(
                update=dict(review_id=str(i), posted=today - timedelta(days=15 * i))
            )
            for i in range(12)
        ]
        summary, _ = aggregate(rows, report.evidence, today)
        self.assertEqual(summary.recent["windows"][0]["last_90"], 6)
        for row in rows[:4]:
            row.sample = "targeted"
        summary, section = aggregate(rows, report.evidence, today)
        self.assertFalse(summary.recent["windows"])
        self.assertEqual(summary.targeted, 4)
        self.assertEqual(section.written_count, 8)

    async def test_adaptive_search_filters_and_stops(self):
        fallback = "https://listings.example/business/other"
        pages = {
            ROOT: page("short", ["Still no refund.", "Never received my refund."]),
            OTHER: Reply(403),
            fallback: page("short", ["My refund was refused."]),
        }
        ruleset = {
            "MCP_SCREENSHOT_ALLOWED_HOSTS": "larkspur.example,listings.example",
            "WEBSITE_READ_ONLY_URLS": OTHER + " " + fallback,
            "REVIEW_WEB_SEARCH": "1",
            "REVIEW_INDEX_URLS": "[]",
            "REVIEWS_LOCAL_MODEL": "",
        }
        results = [[{"url": OTHER}, {"url": "https://unapproved.example/feedback"}], [{"url": fallback}]]
        with (
            patch.dict(os.environ, ruleset),
            patch("pricing.providers.Sources.web_results", side_effect=results) as search,
            patch("website.navigation.get_document", side_effect=pages.__getitem__) as send,
        ):
            report, _ = await investigate(
                Request(mode="automatic", merchant_name=SHOP, storefront_url=ROOT, location="Oak Hill")
            )
        self.assertEqual(search.await_count, 2)
        self.assertIn("refund", search.await_args.args[0])
        self.assertEqual(send.call_count, 2)
        self.assertIn("host-stopped", [r.status for r in report.attempts])

    async def test_run_integrity_and_original_images(self):
        server = MCPServer("test")
        install(server, ReviewService(capacity=1), settings(8010), analysis=True)
        async with (
            AsyncClient(
                transport=ASGITransport(app=server.streamable_http_app()), base_url="http://127.0.0.1:8010"
            ) as http,
            Client(server, read_timeout_seconds=60) as client,
        ):
            req = synthetic("refund-disputes").model_dump(mode="json")
            result = await client.call_tool("investigate_reviews", dict(request=req))
            self.assertFalse(result.is_error, str(result.content)[:100])
            data = result.structured_content
            run = data["run_id"]
            url = "/v1/review-analysis"
            self.assertEqual((await http.get(url + "/" + run)).json(), data)
            self.assertEqual(data["reviews"]["complaint_count"], 3)
            path = f"/v1/reviews/{run}/evidence/review-01"
            img = await client.call_tool("get_review_image", dict(run_id=run, evidence_id="review-01"))
            raw = base64.b64decode(img.content[0].data)
            self.assertEqual(raw, (await http.get(path)).content)
            self.assertEqual(sha256(raw).hexdigest(), data["evidence"]["review-01"]["image"]["sha256"])
            data["records"][0]["findings"][0]["quote"] = "unsupported statement"
            with self.assertRaises(ValidationError):
                Report.model_validate(data)
            self.assertEqual(
                (await http.post(url, json=req, headers={"Host": "evil.example"})).status_code, 421
            )
            self.assertEqual((await http.post(url, json=req | dict(case_id="bad"))).status_code, 422)
            self.assertEqual((await http.post(url, json=req)).status_code, 200)
            self.assertEqual((await http.get(path)).status_code, 404)
