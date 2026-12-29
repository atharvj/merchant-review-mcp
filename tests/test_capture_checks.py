"""Offline failure cases using real Chromium and intercepted fixture pages."""

import os
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from playwright.async_api import BrowserContext, Page, Route, TimeoutError as BrowserTimeout

from capture.merchant_capture import capture_page


class CaptureChecks(unittest.IsolatedAsyncioTestCase):
    async def test_blocked_and_blank_pages_are_failures_even_when_saved(self):
        original_route = BrowserContext.route
        cases = (
            ("blank", 200, "<html><body></body></html>"),
            ("login_required", 200, '<title>Sign in</title><input type="password">'),
            ("captcha", 200, "<h1>Verify you are human</h1><p>CAPTCHA challenge</p>"),
            ("access_denied", 403, "<h1>Access denied</h1>"),
        )
        for expected, status, html in cases:
            with self.subTest(expected=expected):
                async def register_fixture(context, pattern, handler):
                    async def serve_fixture(route):
                        await route.fulfill(status=status, content_type="text/html", body=html)
                    await original_route(context, pattern, serve_fixture)

                # No live website is contacted for these blocked-page scenarios.
                with patch.dict(os.environ, {"MCP_BROWSER_HEADLESS": "1"}), patch.object(
                    BrowserContext, "route", register_fixture
                ):
                    result = await capture_page("Offline fixture", "https://books.toscrape.com/")
                self.assertFalse(result.success)
                self.assertEqual(result.content_status, expected)
                self.assertTrue(result.error)
                self.assertIsNotNone(result.screenshot_file_path)
                self.assertEqual(Path(result.screenshot_file_path).read_bytes()[:8], b"\x89PNG\r\n\x1a\n")

    async def test_timeout_is_not_success(self):
        with patch.dict(os.environ, {"MCP_BROWSER_HEADLESS": "1"}), patch.object(
            Page, "goto", AsyncMock(side_effect=BrowserTimeout("fixture timeout"))
        ):
            result = await capture_page("Timeout fixture", "https://books.toscrape.com/")
        self.assertFalse(result.success)
        self.assertEqual(result.content_status, "timeout")
        self.assertTrue(result.error)

    async def test_redirect_to_unapproved_host_is_blocked(self):
        response = SimpleNamespace(status=302, headers={"location": "https://unapproved.example/"})
        with patch.dict(os.environ, {"MCP_BROWSER_HEADLESS": "1", "MCP_SCREENSHOT_ALLOWED_HOSTS": ""}), patch.object(
            Route, "fetch", AsyncMock(return_value=response)
        ) as fetch:
            result = await capture_page("Redirect fixture", "https://books.toscrape.com/")
        self.assertFalse(result.success)
        self.assertEqual(result.blocked_request_count, 1)
        self.assertEqual(result.content_status, "disallowed_url")
        fetch.assert_awaited_once_with(max_redirects=0, timeout=15000)

    async def test_unapproved_urls_never_launch_a_browser(self):
        with patch.dict(os.environ, {"MCP_SCREENSHOT_ALLOWED_HOSTS": ""}), patch(
            "playwright.async_api.async_playwright"
        ) as browser_factory:
            for url in (
                "http://books.toscrape.com/", "https://unapproved.example/",
                "https://127.0.0.1/", "https://books.toscrape.com.evil.example/",
                "https://user:secret@books.toscrape.com/", "https://books.toscrape.com:8443/",
            ):
                result = await capture_page("Invalid URL fixture", url)
                self.assertFalse(result.success)
                self.assertEqual(result.content_status, "disallowed_url")
                self.assertIsNone(result.screenshot_file_path)
            browser_factory.assert_not_called()


if __name__ == "__main__":
    unittest.main(verbosity=2)
