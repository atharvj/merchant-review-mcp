"""Regressions for narrowly scoped, owner-authorized ngrok fixture access."""

import os
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from playwright.async_api import Route

from capture.merchant_capture import AUTHORIZED_NGROK_FIXTURE_URL, PROJECT_DIR, capture_page, fixture_request_headers


class NgrokFixtureTests(unittest.IsolatedAsyncioTestCase):
    def test_warning_header_is_limited_to_exact_authorized_fixture(self):
        self.assertEqual(fixture_request_headers(AUTHORIZED_NGROK_FIXTURE_URL), {"ngrok-skip-browser-warning": "1"})
        for url in (
            "https://stooge-slinging-divisible.ngrok-free.dev/",
            "https://stooge-slinging-divisible.ngrok-free.dev/mcp",
            AUTHORIZED_NGROK_FIXTURE_URL + "?next=https://unapproved.example/",
            AUTHORIZED_NGROK_FIXTURE_URL + "/elsewhere",
            "https://another.ngrok-free.dev/demo/reviews",
            "https://books.toscrape.com/demo/reviews",
            "http://stooge-slinging-divisible.ngrok-free.dev/demo/reviews",
        ):
            with self.subTest(url=url):
                self.assertEqual(fixture_request_headers(url), {})

    async def test_fixture_still_requires_explicit_permitted_host(self):
        with patch.dict(os.environ, {"MCP_SCREENSHOT_ALLOWED_HOSTS": ""}), patch(
            "playwright.async_api.async_playwright"
        ) as browser:
            result = await capture_page("Synthetic fixture", AUTHORIZED_NGROK_FIXTURE_URL, capture_mode="reviews")
        self.assertFalse(result.success)
        self.assertEqual(result.content_status, "disallowed_url")
        browser.assert_not_called()

    async def test_request_keeps_user_agent_and_redirect_checks(self):
        # Real Chromium with a local response fixture: no external network request.
        html = (PROJECT_DIR / "fixtures" / "reviews.html").read_text()
        sentinel = SimpleNamespace(status=200, headers={"content-type": "text/html"})
        original_fulfill = Route.fulfill

        async def fulfill_fixture(route, *args, **kwargs):
            self.assertIs(kwargs.pop("response"), sentinel)
            return await original_fulfill(route, status=200, content_type="text/html", body=html)

        with patch.dict(os.environ, {
            "MCP_SCREENSHOT_ALLOWED_HOSTS": "stooge-slinging-divisible.ngrok-free.dev",
            "MCP_BROWSER_HEADLESS": "1",
        }), patch.object(Route, "fetch", AsyncMock(return_value=sentinel)) as fetch, patch.object(
            Route, "fulfill", fulfill_fixture
        ):
            result = await capture_page("Synthetic fixture", AUTHORIZED_NGROK_FIXTURE_URL, capture_mode="reviews", max_review_screenshots=1)
        self.assertTrue(result.success, result.error)
        self.assertEqual(result.blocked_request_count, 0)
        fetch.assert_awaited_once()
        options = fetch.call_args.kwargs
        self.assertEqual(options["max_redirects"], 0)
        self.assertEqual(options["timeout"], 15000)
        self.assertEqual(options["headers"]["ngrok-skip-browser-warning"], "1")
        self.assertIn("Chrome/", options["headers"]["user-agent"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
