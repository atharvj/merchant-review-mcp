"""Verify approved-image delivery through in-process MCP or a running HTTP server."""

import argparse
import asyncio
import base64
import hashlib
import io
import json
from pathlib import Path

from mcp import Client
from mcp.types import ImageContent
from PIL import Image

from capture.merchant_capture import SCREENSHOT_DIR
from capture.review_ingestion import IDENTIFIER, MAX_IMAGE_BYTES
from server import mcp


async def main(merchant_name, screenshot_id, mcp_url):
    async with Client(mcp_url or mcp, read_timeout_seconds=20) as client:
        response = await client.call_tool("load_review_screenshot", {
            "merchant_name": merchant_name, "screenshot_id": screenshot_id,
        })
    assert not response.is_error, "MCP rejected this tool call; check the refreshed server and identifier."
    data = response.structured_content
    print(json.dumps(data, indent=2))
    assert data["success"], data["error"]
    assert data["evidence_origin"] == "operator_supplied"
    assert data["automatic_capture_performed"] is False
    assert data["review_content_verified"] is False
    images = [block for block in response.content if isinstance(block, ImageContent)]
    assert len(images) == 1
    image = images[0]
    assert image.mime_type == data["mime_type"] and image.mime_type in ("image/png", "image/jpeg")
    pixels = base64.b64decode(image.data, validate=True)
    assert len(pixels) == data["file_size_bytes"] and len(pixels) <= MAX_IMAGE_BYTES
    assert hashlib.sha256(pixels).hexdigest() == data["sha256"]
    with Image.open(io.BytesIO(pixels)) as received:
        received.load()
        assert received.size == (data["width"], data["height"])
    # Save actual client-returned bytes only for inspection; never into the approval directory.
    assert IDENTIFIER.fullmatch(screenshot_id)
    SCREENSHOT_DIR.mkdir(exist_ok=True)
    extension = "png" if image.mime_type == "image/png" else "jpg"
    destination = SCREENSHOT_DIR / f"ingested-{screenshot_id}-received.{extension}"
    destination.write_bytes(pixels)
    print(f"PASS: received a genuine {image.mime_type} MCP image; source={data['evidence_kind']}")
    print(f"Received image saved to: {destination}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--merchant-name", required=True)
    parser.add_argument("--screenshot-id", required=True)
    parser.add_argument("--mcp-url", help="Existing local/public MCP endpoint; omit for an in-process test.")
    args = parser.parse_args()
    asyncio.run(main(args.merchant_name, args.screenshot_id, args.mcp_url))
