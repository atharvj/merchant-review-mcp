"""Offline security and MCP-image tests for operator-approved ingestion."""

import base64
import hashlib
import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

from mcp import Client
from mcp.types import ImageContent
from PIL import Image, ImageDraw

from capture import review_ingestion as ingestion
from server import mcp

SYNTHETIC_PNG = Path(__file__).resolve().parents[1] / "fixtures" / "ingestion" / "synthetic-reviews.png"


class ReviewIngestionTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name) / "approved"
        self.root.mkdir()
        self.patch = patch.object(ingestion, "APPROVED_DIR", self.root)
        self.patch.start()
        self.addCleanup(self.patch.stop)
        self.identifier = "sample-01"
        self.metadata = {
            "approved": True, "merchant_name": "Synthetic Maple Lane Fixture",
            "declared_review_source": "Project-owned synthetic review fixture, not genuine reviews",
            "source_url": "https://stooge-slinging-divisible.ngrok-free.dev/demo/reviews",
            "capture_date": "2026-10-24",
            "permission_basis": "User-authorized test using this project's own synthetic fixture.",
            "sha256": "", "evidence_kind": "synthetic_fixture",
        }
        self.write_image(SYNTHETIC_PNG.read_bytes())

    def save_metadata(self):
        (self.root / (self.identifier + ".json")).write_text(json.dumps(self.metadata))

    def write_image(self, data, extension="png"):
        path = self.root / (self.identifier + "." + extension)
        path.write_bytes(data)
        self.metadata["sha256"] = hashlib.sha256(data).hexdigest()
        self.save_metadata()
        return path

    def local_image(self, dimensions=(320, 200), format="PNG"):
        image = Image.new("RGB", dimensions, "white")
        ImageDraw.Draw(image).text((10, 15), "AUTHORIZED TEST IMAGE\nNo customer reviews", fill="black")
        buffer = io.BytesIO()
        image.save(buffer, format=format)
        return buffer.getvalue()

    async def call(self, merchant=None, identifier=None):
        with patch("server.capture_page", AsyncMock()) as browser_capture:
            async with Client(mcp) as client:
                result = await client.call_tool("load_review_screenshot", {
                    "merchant_name": merchant or self.metadata["merchant_name"],
                    "screenshot_id": identifier if identifier is not None else self.identifier,
                })
            browser_capture.assert_not_called()
        self.assertFalse(result.is_error)
        self.assertEqual(json.loads(result.content[0].text), result.structured_content)
        return result

    def assert_rejected(self, response, code=None):
        self.assertFalse(response.structured_content["success"])
        self.assertTrue(response.structured_content["error"])
        if code:
            self.assertEqual(response.structured_content["error_code"], code)
        self.assertFalse(any(isinstance(block, ImageContent) for block in response.content))

    async def test_owned_synthetic_screenshot_is_delivered_whole_through_mcp(self):
        result = await self.call()
        data = result.structured_content
        self.assertTrue(data["success"], data["error"])
        self.assertEqual(data["evidence_origin"], "operator_supplied")
        self.assertFalse(data["automatic_capture_performed"])
        self.assertFalse(data["review_content_verified"])
        for key in ("merchant_name", "declared_review_source", "source_url", "capture_date", "permission_basis", "evidence_kind"):
            self.assertEqual(data[key], self.metadata[key])
        self.assertEqual((data["width"], data["height"]), (1280, 900))
        self.assertEqual(data["mime_type"], "image/png")
        image = result.content[1]
        self.assertIsInstance(image, ImageContent)
        png = base64.b64decode(image.data, validate=True)
        self.assertEqual(png, SYNTHETIC_PNG.read_bytes())
        self.assertEqual(data["sha256"], hashlib.sha256(png).hexdigest())
        self.assertEqual(result.model_dump(by_alias=True)["content"][1]["mimeType"], "image/png")
        with Image.open(io.BytesIO(png)) as decoded:
            decoded.load()
            self.assertEqual(decoded.size, (1280, 900))

    async def test_authorized_neutral_jpeg_and_jpeg_suffix(self):
        (self.root / (self.identifier + ".png")).unlink()
        self.metadata["evidence_kind"] = "authorized_validation_sample"
        self.metadata["declared_review_source"] = "Locally created neutral validation card; no reviews"
        jpeg = self.local_image(format="JPEG")
        for extension in ("jpg", "jpeg"):
            with self.subTest(extension=extension):
                path = self.write_image(jpeg, extension)
                result = await self.call()
                self.assertTrue(result.structured_content["success"])
                self.assertEqual(result.content[1].mime_type, "image/jpeg")
                self.assertEqual(base64.b64decode(result.content[1].data), jpeg)
                path.unlink()

    async def test_paths_urls_traversal_and_invalid_ids_are_rejected_before_io(self):
        for value in ("../secret", "/etc/passwd", "https://example.com/a.png", "file:///tmp/a", "sample.png", "a/b", "a\\b", "..", "", "A", "a" * 65, "a%2fb", "a\nb"):
            with self.subTest(identifier=value), patch("capture.review_ingestion.os.open") as opener:
                response = ingestion.load_approved_image(self.metadata["merchant_name"], value)
                self.assert_rejected(response, "invalid_identifier")
                opener.assert_not_called()

    async def test_unknown_identifier(self):
        self.assert_rejected(await self.call(identifier="not-approved"), "not_found")

    async def test_mcp_schema_rejects_path_before_loader_execution(self):
        with patch("server.load_approved_image") as loader:
            async with Client(mcp) as client:
                result = await client.call_tool("load_review_screenshot", {
                    "merchant_name": self.metadata["merchant_name"], "screenshot_id": "../../private.png",
                })
            self.assertTrue(result.is_error)
            loader.assert_not_called()

    async def test_merchant_mismatch(self):
        self.assert_rejected(await self.call(merchant="Caffe Paradiso"), "merchant_mismatch")

    async def test_merchant_case_and_whitespace_match_canonical_label(self):
        result = await self.call(merchant=" synthetic   maple lane fixture ")
        self.assertTrue(result.structured_content["success"])
        self.assertEqual(result.structured_content["merchant_name"], self.metadata["merchant_name"])

    async def test_approval_must_be_explicit_true(self):
        for value in (False, 1, "true", None):
            self.metadata["approved"] = value
            self.save_metadata()
            self.assert_rejected(await self.call(), "invalid_metadata")

    async def test_invalid_provenance_and_arbitrary_metadata_paths(self):
        for key, value in (
            ("source_url", "file:///etc/passwd"), ("source_url", "https://user:secret@example.com"),
            ("capture_date", "not-a-date"), ("permission_basis", ""),
            ("evidence_kind", "guaranteed_genuine"), ("filename", "../../private.png"),
        ):
            original = dict(self.metadata)
            self.metadata[key] = value
            self.save_metadata()
            self.assert_rejected(await self.call(), "invalid_metadata")
            self.metadata = original
        (self.root / (self.identifier + ".json")).write_text("not json")
        self.assert_rejected(await self.call(), "invalid_metadata")

    async def test_changed_image_invalidates_approval(self):
        (self.root / (self.identifier + ".png")).write_bytes(self.local_image())
        self.assert_rejected(await self.call(), "approval_hash_mismatch")

    async def test_image_symlink_escape_is_rejected(self):
        path = self.root / (self.identifier + ".png")
        outside = self.root.parent / "outside.png"
        path.rename(outside)
        path.symlink_to(outside)
        self.assert_rejected(await self.call(), "unsafe_or_unreadable_file")

    async def test_metadata_symlink_escape_is_rejected(self):
        path = self.root / (self.identifier + ".json")
        outside = self.root.parent / "outside.json"
        path.rename(outside)
        path.symlink_to(outside)
        self.assert_rejected(await self.call(), "unsafe_or_unreadable_file")

    async def test_directory_symlink_escape_is_rejected(self):
        link = self.root.parent / "linked-root"
        link.symlink_to(self.root, target_is_directory=True)
        with patch.object(ingestion, "APPROVED_DIR", link):
            self.assert_rejected(await self.call(), "unsafe_or_unreadable_file")

    async def test_hardlink_and_special_files_are_rejected_without_blocking(self):
        path = self.root / (self.identifier + ".png")
        os.link(path, self.root.parent / "hardlink.png")
        self.assert_rejected(await self.call(), "unsafe_file")
        path.unlink()
        os.mkfifo(path)
        self.assert_rejected(await self.call(), "unsafe_file")
        path.unlink()
        path.mkdir()
        self.assert_rejected(await self.call(), "unsafe_file")

    async def test_image_and_metadata_size_limits(self):
        self.write_image(b"x" * (ingestion.MAX_IMAGE_BYTES + 1))
        self.assert_rejected(await self.call(), "file_size_limit")
        (self.root / (self.identifier + ".json")).write_bytes(b" " * (ingestion.MAX_METADATA_BYTES + 1))
        self.assert_rejected(await self.call(), "file_size_limit")

    async def test_minimum_maximum_dimensions_and_pixel_limit(self):
        for dimensions in ((63, 100), (100, 63), (2049, 100), (100, 4097), (2048, 4000)):
            with self.subTest(dimensions=dimensions):
                self.write_image(self.local_image(dimensions))
                self.assert_rejected(await self.call(), "dimension_limit")

    async def test_malformed_truncated_wrong_format_and_animation(self):
        self.write_image(b"not a PNG")
        self.assert_rejected(await self.call(), "invalid_image")
        self.write_image(self.local_image(format="JPEG"))
        self.assert_rejected(await self.call(), "invalid_format")
        (self.root / (self.identifier + ".png")).unlink()
        self.write_image(self.local_image(format="JPEG")[:-25], "jpg")
        self.assert_rejected(await self.call(), "invalid_image")
        (self.root / (self.identifier + ".jpg")).unlink()
        buffer = io.BytesIO()
        Image.new("RGB", (100, 100), "red").save(buffer, format="PNG", save_all=True, append_images=[Image.new("RGB", (100, 100), "blue")])
        self.write_image(buffer.getvalue())
        self.assert_rejected(await self.call(), "invalid_format")

    async def test_duplicate_image_extensions_are_ambiguous(self):
        (self.root / (self.identifier + ".jpg")).write_bytes(self.local_image(format="JPEG"))
        self.assert_rejected(await self.call(), "image_not_unique")


if __name__ == "__main__":
    unittest.main(verbosity=2)
