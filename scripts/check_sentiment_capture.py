"""Request all six fixture screenshots through real HTTP MCP. No predictions or scores."""

import argparse
import asyncio
import base64
import io
import json

from mcp import Client
from mcp.types import ImageContent
from PIL import Image, ImageChops

from evaluation.prepare_sentiment_fixture import ROOT

FIXTURE_BASE = "https://stooge-slinging-divisible.ngrok-free.dev/demo/uci-reviews"


async def check(mcp_url):
    records = []
    async with Client(mcp_url, read_timeout_seconds=90) as client:
        for page in range(1, 7):
            url = f"{FIXTURE_BASE}/{page}"
            response = await client.call_tool("capture_merchant_page", {
                "merchant_name": "Historical UCI restaurant excerpts — merchant unspecified",
                "page_url": url, "capture_mode": "page", "include_image": True,
            })
            if response.is_error:
                raise RuntimeError(f"Page {page}: MCP tool error: {response.content}")
            data = response.structured_content
            if not data["success"] or data["http_status"] != 200 or data["content_status"] != "useful_content":
                raise RuntimeError(f"Page {page}: capture failed: {data}")
            if data["final_url"] != url or data["blocked_request_count"] != 0:
                raise RuntimeError(f"Page {page}: unexpected URL or blocked resources: {data}")
            images = [c for c in response.content if isinstance(c, ImageContent)]
            if len(images) != 1 or images[0].mime_type != "image/png":
                raise RuntimeError(f"Page {page}: missing genuine MCP image/png block")
            info = response.meta["image_output"]
            raw = base64.b64decode(images[0].data, validate=True)
            if info["cropped"] or len(raw) > 1024 * 1024:
                raise RuntimeError(f"Page {page}: oversized/cropped image; investigate layout")
            with Image.open(io.BytesIO(raw)) as image, Image.open(data["screenshot_file_path"]) as original:
                if image.format != "PNG" or image.size != (1280, 900):
                    raise RuntimeError(f"Page {page}: unexpected image dimensions/format")
                if ImageChops.difference(image.convert("RGB"), original.convert("RGB")).getbbox():
                    raise RuntimeError(f"Page {page}: MCP image differs from full original")
            path = ROOT / "screenshots" / f"uci-live-page-{page}-received.png"
            path.write_bytes(raw)
            records.append({"page": page, **data, "mcp_image_path": str(path), "image_bytes": len(raw)})
            print(f"PASS page {page}: received image/png ({len(raw)} bytes), full 1280x900. Inspect {path}")
    destination = ROOT / "diagnostics" / "uci-capture-check.json"
    destination.parent.mkdir(exist_ok=True)
    destination.write_text(json.dumps({
        "mcp_url": mcp_url, "captures": records,
        "note": "PNG delivery verified. No sentiment predictions or evaluation performed. Human inspection required for visual readability.",
    }, indent=2) + "\n")
    print(f"Saved transport/capture evidence: {destination}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mcp-url", default="http://127.0.0.1:8000/mcp")
    asyncio.run(check(parser.parse_args().mcp_url))
