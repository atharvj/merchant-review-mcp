"""Real browser/MCP test: python -m scripts.check_capture [--headless] [--include-image]."""

import argparse
import asyncio
import base64
import json
import os
import struct
from datetime import datetime
from pathlib import Path

from mcp import Client
from mcp.types import ImageContent

from capture.capture_output import MAX_PNG_BYTES, MAX_PREVIEW_HEIGHT, MAX_PREVIEW_WIDTH
from capture.merchant_capture import SCREENSHOT_DIR
from server import mcp


async def main(
    include_image=False, mcp_url=None, capture_mode="page", max_review_screenshots=2,
    page_url="https://books.toscrape.com/", merchant_name="Books to Scrape Demo",
):
    # The official SDK's in-process transport calls the real registered tool.
    # No additional HTTP server, tunnel, or API key is needed.
    async with Client(mcp_url or mcp, read_timeout_seconds=60) as client:
        arguments = {
            "merchant_name": merchant_name,
            "page_url": page_url,
        }
        if include_image:
            arguments["include_image"] = True
        if capture_mode == "reviews":
            arguments.update(capture_mode="reviews", max_review_screenshots=max_review_screenshots)
        response = await client.call_tool("capture_merchant_page", arguments)
        assert not response.is_error, response
        data = response.structured_content
        print(json.dumps(data, indent=2))
        assert data["success"] is True, data["error"]
        assert data["content_status"] == "useful_content"
        assert data["http_status"] == 200
        assert data["final_url"] == page_url
        datetime.fromisoformat(data["timestamp"])
        path = Path(data["screenshot_file_path"])
        assert path.parent == SCREENSHOT_DIR
        png = path.read_bytes()
        assert png[:8] == b"\x89PNG\r\n\x1a\n" and png[12:16] == b"IHDR"
        width, height = struct.unpack(">II", png[16:24])
        assert width == 1280 and height >= 900 and len(png) > 10000
        print(f"PASS: PNG saved ({width} x {height}, {len(png)} bytes). Inspect it visually: {path}")
        images = [block for block in response.content if isinstance(block, ImageContent)]
        if include_image:
            output = response.meta["image_output"]
            if capture_mode == "reviews":
                assert data["review_capture"]["status"] == "captured"
                entries = output["images"]
                assert len(images) == len(data["review_capture"]["screenshots"])
                purpose = "review_viewport"
            else:
                assert len(images) == 1, "Requested image was not attached; check image_output in the tool's text."
                entries = [output]
                purpose = "page_preview"
            for image, info in zip(images, entries):
                assert image.mime_type == "image/png"
                image_png = base64.b64decode(image.data, validate=True)
                assert image_png[:8] == b"\x89PNG\r\n\x1a\n"
                image_width, image_height = struct.unpack(">II", image_png[16:24])
                assert image_width <= MAX_PREVIEW_WIDTH and image_height <= MAX_PREVIEW_HEIGHT
                assert len(image_png) <= MAX_PNG_BYTES
                assert info["included"] is True and info["purpose"] == purpose
                assert info["width"] == image_width and info["height"] == image_height
                # Save exactly the bytes RECEIVED from the MCP client for visual inspection.
                source_path = Path(info.get("screenshot_file_path", str(path)))
                received_path = source_path.with_name(source_path.stem + "-received-mcp-image.png")
                received_path.write_bytes(image_png)
                print(f"PASS: received actual image/png MCP block ({len(image_png)} bytes); cropped={info['cropped']}")
                print(f"Received MCP image saved to: {received_path}")
        else:
            assert not images, "Metadata-only calls must not attach an image by default."


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--headless", action="store_true", help="Run Chromium without a visible window.")
    parser.add_argument("--include-image", action="store_true", help="Request and verify a genuine MCP PNG image block.")
    parser.add_argument("--mcp-url", help="Test a running MCP HTTP endpoint instead of the in-process connection.")
    parser.add_argument("--capture-mode", choices=("page", "reviews"), default="page")
    parser.add_argument("--max-review-screenshots", type=int, choices=(1, 2, 3), default=2)
    parser.add_argument("--page-url", default="https://books.toscrape.com/")
    parser.add_argument("--merchant-name", default="Books to Scrape Demo")
    args = parser.parse_args()
    os.environ["MCP_BROWSER_HEADLESS"] = "1" if args.headless else "0"
    asyncio.run(main(
        include_image=args.include_image, mcp_url=args.mcp_url,
        capture_mode=args.capture_mode, max_review_screenshots=args.max_review_screenshots,
        page_url=args.page_url, merchant_name=args.merchant_name,
    ))
