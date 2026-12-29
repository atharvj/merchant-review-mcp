"""MCP image/metadata contract tests; fixtures only, no browser or network."""

import base64
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

from mcp import Client
from mcp.types import ImageContent, TextContent
from PIL import Image, ImageChops, ImageDraw

from capture.capture_output import MAX_PNG_BYTES, MAX_PREVIEW_HEIGHT, MAX_PREVIEW_WIDTH
from capture.merchant_capture import SCREENSHOT_DIR, CaptureResult
from server import mcp


class CaptureImageTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        SCREENSHOT_DIR.mkdir(exist_ok=True)
        self.directory = tempfile.TemporaryDirectory(dir=SCREENSHOT_DIR)
        self.addCleanup(self.directory.cleanup)
        self.path = Path(self.directory.name) / "capture.png"
        self.original = Image.new("RGB", (1280, 2000), "white")
        draw = ImageDraw.Draw(self.original)
        draw.text((30, 30), "Merchant screenshot fixture: readable text", fill="black", font_size=24)
        draw.rectangle((20, 100, 300, 500), fill="navy")
        self.original.save(self.path)
        self.capture = CaptureResult(
            merchant_name="Test merchant", requested_url="https://books.toscrape.com/",
            final_url="https://books.toscrape.com/", screenshot_file_path=str(self.path),
            timestamp="2026-10-24T00:00:00+00:00", success=True,
            http_status=200, content_status="useful_content",
        )

    async def call(self, include_image=None):
        arguments = {"merchant_name": self.capture.merchant_name, "page_url": self.capture.requested_url}
        if include_image is not None:
            arguments["include_image"] = include_image
        with patch("server.capture_page", AsyncMock(return_value=self.capture)) as capture:
            async with Client(mcp) as client:
                response = await client.call_tool("capture_merchant_page", arguments)
        capture.assert_awaited_once_with(self.capture.merchant_name, self.capture.requested_url)
        self.assertFalse(response.is_error)
        self.assertEqual(response.structured_content, self.capture.model_dump(mode="json"))
        self.assertEqual(json.loads(response.content[0].text), response.structured_content)
        return response

    async def test_default_and_explicit_false_keep_metadata_only(self):
        for value in (None, False):
            with self.subTest(include_image=value):
                response = await self.call(value)
                self.assertEqual(len(response.content), 1)
                self.assertIsInstance(response.content[0], TextContent)
                # The SDK may add its own server-info _meta on every response.
                self.assertNotIn("image_output", response.meta or {})

    async def test_actual_png_block_preserves_metadata_and_readable_pixels(self):
        response = await self.call(True)
        images = [block for block in response.content if isinstance(block, ImageContent)]
        self.assertEqual(len(images), 1)
        image = images[0]
        self.assertEqual(image.mime_type, "image/png")
        wire = response.model_dump(mode="json", by_alias=True)
        self.assertEqual(wire["content"][-1]["type"], "image")
        self.assertEqual(wire["content"][-1]["mimeType"], "image/png")
        png = base64.b64decode(image.data, validate=True)
        self.assertEqual(png[:8], b"\x89PNG\r\n\x1a\n")
        self.assertLessEqual(len(png), MAX_PNG_BYTES)
        with Image.open(io.BytesIO(png)) as received:
            received.load()  # Actually decode the MCP image, not just its header.
            self.assertEqual(received.size, (MAX_PREVIEW_WIDTH, MAX_PREVIEW_HEIGHT))
            expected = self.original.crop((0, 0, MAX_PREVIEW_WIDTH, MAX_PREVIEW_HEIGHT))
            self.assertIsNone(ImageChops.difference(received, expected).getbbox())
        info = response.meta["image_output"]
        self.assertTrue(info["included"])
        self.assertTrue(info["cropped"])
        self.assertEqual(info["purpose"], "page_preview")
        self.assertEqual(info["byte_size"], len(png))
        # Original full-page file has not been cropped or overwritten.
        with Image.open(self.path) as original:
            self.assertEqual(original.size, (1280, 2000))

    async def test_small_image_is_not_enlarged_or_cropped(self):
        Image.new("RGB", (400, 300), "white").save(self.path)
        response = await self.call(True)
        info = response.meta["image_output"]
        self.assertTrue(info["included"])
        self.assertFalse(info["cropped"])
        self.assertEqual((info["width"], info["height"]), (400, 300))

    async def test_blocked_capture_image_is_explicitly_diagnostic(self):
        for status in ("captcha", "login_required", "access_denied", "blank", "timeout"):
            with self.subTest(status=status):
                self.capture.success = False
                self.capture.content_status = status
                self.capture.error = "Blocked or unusable capture; no useful review content retrieved."
                response = await self.call(True)
                self.assertFalse(response.structured_content["success"])
                self.assertTrue(response.meta["image_output"]["included"])
                self.assertEqual(response.meta["image_output"]["purpose"], "diagnostic_only")
                info = json.loads(response.content[1].text)["image_output"]
                self.assertEqual(info["purpose"], "diagnostic_only")

    async def test_failed_capture_with_no_screenshot_keeps_error(self):
        self.capture.success = False
        self.capture.screenshot_file_path = None
        self.capture.content_status = "error"
        self.capture.error = "Browser launch failed."
        response = await self.call(True)
        self.assertFalse(response.meta["image_output"]["included"])
        self.assertTrue(response.meta["image_output"]["error"])
        self.assertFalse(any(isinstance(block, ImageContent) for block in response.content))

    async def test_missing_png_does_not_destroy_successful_capture_metadata(self):
        self.path.unlink()
        response = await self.call(True)
        self.assertTrue(response.structured_content["success"])
        self.assertFalse(response.meta["image_output"]["included"])
        self.assertIn("FileNotFoundError", response.meta["image_output"]["error"])

    async def test_oversize_preview_is_reported_without_unreadable_downscaling(self):
        with patch("capture.capture_output.MAX_PNG_BYTES", 16):
            response = await self.call(True)
        self.assertFalse(response.meta["image_output"]["included"])
        self.assertIn("attachment limit", response.meta["image_output"]["error"])
        self.assertFalse(any(isinstance(block, ImageContent) for block in response.content))

    async def test_files_outside_screenshot_directory_cannot_be_attached(self):
        with tempfile.TemporaryDirectory() as outside:
            external_path = Path(outside) / "private.png"
            self.original.save(external_path)
            self.capture.screenshot_file_path = str(external_path)
            response = await self.call(True)
        self.assertFalse(response.meta["image_output"]["included"])
        self.assertIn("screenshots directory", response.meta["image_output"]["error"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
