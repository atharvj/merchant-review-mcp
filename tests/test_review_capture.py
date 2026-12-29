"""Offline Chromium/MCP tests using our synthetic review fixture, never a live review site."""

import base64
import io
import json
import os
import sys
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

from mcp import Client
from mcp.types import ImageContent
from PIL import Image, ImageChops
from playwright.async_api import BrowserContext, Page, TimeoutError as BrowserTimeout

from capture.merchant_capture import PROJECT_DIR
from server import mcp

HTML = (PROJECT_DIR / "fixtures" / "reviews.html").read_text()
FIXTURE_URL = "https://books.toscrape.com/__local_synthetic_review_fixture__"
HEADLESS = "1"


class ReviewCaptureTests(unittest.IsolatedAsyncioTestCase):
    async def capture(self, html=HTML, maximum=2, include_image=True):
        original_route = BrowserContext.route
        original_screenshot = Page.screenshot
        observations = []

        async def register_fixture(context, pattern, handler):
            async def serve_fixture(route):
                if route.request.url == FIXTURE_URL:
                    await route.fulfill(status=200, content_type="text/html", body=html)
                else:
                    await handler(route)
            await original_route(context, pattern, serve_fixture)

        async def observe_screenshot(page, *args, **kwargs):
            if kwargs.get("full_page") is False:
                observations.append(await page.evaluate("""() => ({
                    scrollY: window.scrollY,
                    bodies: [...document.querySelectorAll('[itemprop="reviewBody"]')]
                        .filter(el => { const r = el.getBoundingClientRect(); return r.bottom > 100 && r.top < 850; })
                        .map(el => ({text: el.innerText, font: parseFloat(getComputedStyle(el).fontSize)}))
                })"""))
            return await original_screenshot(page, *args, **kwargs)

        with patch.dict(os.environ, {"MCP_BROWSER_HEADLESS": HEADLESS}), patch.object(
            BrowserContext, "route", register_fixture
        ), patch.object(Page, "screenshot", observe_screenshot):
            async with Client(mcp, read_timeout_seconds=60) as client:
                response = await client.call_tool("capture_merchant_page", {
                    "merchant_name": "Synthetic Maple Lane Fixture", "page_url": FIXTURE_URL,
                    "capture_mode": "reviews", "max_review_screenshots": maximum,
                    "include_image": include_image,
                })
        self.assertFalse(response.is_error)
        self.assertEqual(json.loads(response.content[0].text), response.structured_content)
        return response, observations

    async def test_multiple_viewports_and_mcp_images(self):
        response, observations = await self.capture(maximum=3)
        data = response.structured_content
        report = data["review_capture"]
        self.assertTrue(data["success"], data["error"])
        self.assertEqual(data["content_status"], "useful_content")
        self.assertEqual(data["http_status"], 200)
        self.assertEqual(report["status"], "captured")
        self.assertEqual(report["section_label"], "Customer Reviews")
        self.assertEqual(report["review_items_found"], 5)
        self.assertEqual(report["visible_reviews_captured"], 5)
        self.assertEqual(len(report["screenshots"]), 3)
        self.assertFalse(report["truncated"])
        ys = [frame["scroll_y"] for frame in report["screenshots"]]
        self.assertGreater(ys[0], 1000)  # The reviews were below the initial viewport.
        self.assertTrue(all(b > a for a, b in zip(ys, ys[1:])))
        self.assertEqual(len(observations), 3)
        for observation in observations:
            self.assertTrue(observation["bodies"])
            self.assertTrue(all(body["font"] >= 18 and len(body["text"]) >= 60 for body in observation["bodies"]))

        info = response.meta["image_output"]
        self.assertEqual(info["image_count"], 3)
        self.assertEqual(len([block for block in response.content if isinstance(block, ImageContent)]), 3)
        for frame, attachment in zip(report["screenshots"], info["images"]):
            self.assertTrue(frame["visible_review_indices"])
            self.assertEqual(attachment["screenshot_index"], frame["index"])
            self.assertEqual(attachment["purpose"], "review_viewport")
            block = response.content[attachment["content_index"]]
            self.assertIsInstance(block, ImageContent)
            self.assertEqual(block.mime_type, "image/png")
            png = base64.b64decode(block.data, validate=True)
            path = Path(frame["screenshot_file_path"])
            with Image.open(io.BytesIO(png)) as received, Image.open(path) as original:
                self.assertEqual(received.size, (1280, 900))
                self.assertIsNone(ImageChops.difference(received, original).getbbox())
            received_path = path.with_name(path.stem + "-received-mcp-image.png")
            received_path.write_bytes(png)
            print(f"Review image received through MCP: {received_path}")
        self.assertTrue(Path(data["screenshot_file_path"]).is_file())  # Full-page evidence is retained too.

    async def test_two_screenshot_limit_reports_partial_coverage(self):
        response, _ = await self.capture(maximum=2, include_image=False)
        data = response.structured_content
        self.assertTrue(data["success"])
        self.assertEqual(len(data["review_capture"]["screenshots"]), 2)
        self.assertTrue(data["review_capture"]["truncated"])
        self.assertFalse(any(isinstance(block, ImageContent) for block in response.content))

    async def test_similar_heading_and_single_screenshot(self):
        response, _ = await self.capture(html=HTML.replace(">Customer Reviews</h2>", ">Ratings and Reviews (5)</h2>"), maximum=1)
        self.assertTrue(response.structured_content["success"])
        self.assertEqual(len(response.structured_content["review_capture"]["screenshots"]), 1)

    async def test_heading_or_star_counter_alone_is_not_review_retrieval(self):
        html = HTML.split('<section id="customer-reviews"')[0] + (
            '<section><h2>Customer Reviews</h2><p>Five stars, 100 ratings. No written comments available.</p></section></main></body></html>'
        )
        response, _ = await self.capture(html=html)
        data = response.structured_content
        self.assertFalse(data["success"])
        self.assertEqual(data["review_capture"]["status"], "no_visible_reviews")
        self.assertEqual(data["content_status"], "useful_content")
        self.assertFalse(response.meta["image_output"]["included"])

    async def test_missing_or_hidden_section_is_separate_from_navigation_failure(self):
        for html in (
            HTML.split('<section id="customer-reviews"')[0] + '</main></body></html>',
            HTML.replace('<section id="customer-reviews"', '<section style="display:none" id="customer-reviews"'),
        ):
            response, _ = await self.capture(html=html)
            data = response.structured_content
            self.assertFalse(data["success"])
            self.assertEqual(data["http_status"], 200)
            self.assertEqual(data["content_status"], "useful_content")
            self.assertEqual(data["review_capture"]["status"], "section_not_found")

    async def test_blocked_page_is_never_review_success(self):
        response, observations = await self.capture(html='<title>Blocked</title><h1>Verify you are human</h1>')
        data = response.structured_content
        self.assertFalse(data["success"])
        self.assertEqual(data["content_status"], "captcha")
        self.assertEqual(data["review_capture"]["status"], "blocked")
        self.assertFalse(observations)

    async def test_blocker_after_scrolling_stops_further_review_images(self):
        with patch("capture.merchant_capture.inspect_page", AsyncMock(side_effect=(
            ("useful_content", None), ("useful_content", None),
            ("captcha", "A challenge appeared while scrolling; no bypass attempted."),
        ))):
            response, _ = await self.capture(maximum=3)
        data = response.structured_content
        self.assertFalse(data["success"])
        self.assertEqual(data["content_status"], "captcha")
        self.assertEqual(data["review_capture"]["status"], "blocked")
        self.assertEqual(len(data["review_capture"]["screenshots"]), 1)
        self.assertEqual(response.meta["image_output"]["images"][0]["purpose"], "diagnostic_only")

    async def test_navigation_timeout_does_not_become_section_not_found(self):
        with patch.object(Page, "goto", AsyncMock(side_effect=BrowserTimeout("Fixture timeout"))):
            response, _ = await self.capture()
        data = response.structured_content
        self.assertFalse(data["success"])
        self.assertEqual(data["content_status"], "timeout")
        self.assertEqual(data["review_capture"]["status"], "not_attempted")

    async def test_screenshot_bounds_are_validated_by_mcp(self):
        with patch("playwright.async_api.async_playwright") as browser:
            async with Client(mcp) as client:
                for limit in (0, 4):
                    response = await client.call_tool("capture_merchant_page", {
                        "merchant_name": "Fixture", "page_url": FIXTURE_URL,
                        "capture_mode": "reviews", "max_review_screenshots": limit,
                    })
                    self.assertTrue(response.is_error)
            browser.assert_not_called()

    async def test_fixed_fixture_http_route(self):
        from httpx2 import ASGITransport, AsyncClient
        async with AsyncClient(transport=ASGITransport(app=mcp.streamable_http_app()), base_url="http://127.0.0.1:8000") as client:
            response = await client.get("/demo/reviews")
        self.assertEqual(response.status_code, 200)
        self.assertIn("SYNTHETIC TEST CONTENT", response.text)
        self.assertIn("Customer Reviews", response.text)


if __name__ == "__main__":
    if "--headed" in sys.argv:
        sys.argv.remove("--headed")
        HEADLESS = "0"
    unittest.main(verbosity=2)
