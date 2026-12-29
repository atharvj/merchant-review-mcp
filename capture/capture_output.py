"""Keep capture metadata intact while optionally attaching a genuine MCP PNG."""

import io
import json
from pathlib import Path

from mcp.server.mcpserver import Image as MCPImage
from mcp.types import CallToolResult, TextContent

from capture.merchant_capture import SCREENSHOT_DIR, CaptureResult

MAX_PREVIEW_WIDTH = 1280
MAX_PREVIEW_HEIGHT = 1280
MAX_PNG_BYTES = 1024 * 1024  # At most 1 MiB before MCP's base64 encoding.


def png_attachment(screenshot_path, purpose):
    image_info = {
        "included": False,
        "mime_type": "image/png",
        "purpose": purpose,
        "width": None,
        "height": None,
        "cropped": None,
        "byte_size": None,
        "error": None,
        "note": "Top-left preview at original pixel scale; original PNG remains at screenshot_file_path. "
                "An image does not establish review retrieval or merchant legitimacy.",
    }
    try:
        if not screenshot_path:
            raise ValueError("Capture produced no screenshot to attach.")
        path = Path(screenshot_path).resolve()
        if not path.is_relative_to(SCREENSHOT_DIR.resolve()):
            raise ValueError("Only files inside this project's screenshots directory can be attached.")

        # Optional dependency: metadata-only calls still work without Pillow.
        from PIL import Image

        with Image.open(path) as original:
            if original.format != "PNG":
                raise ValueError("Captured file is not a PNG.")
            width = min(original.width, MAX_PREVIEW_WIDTH)
            height = min(original.height, MAX_PREVIEW_HEIGHT)
            # Crop rather than shrink a long page until its text is unreadable.
            preview = original.crop((0, 0, width, height))
            buffer = io.BytesIO()
            preview.save(buffer, format="PNG", optimize=True)
            png = buffer.getvalue()
            if len(png) > MAX_PNG_BYTES:
                raise ValueError("Readable PNG preview exceeds the 1 MiB attachment limit; use the local full PNG.")
            image_info.update(
                included=True, width=width, height=height,
                cropped=preview.size != original.size, byte_size=len(png),
            )
        image = MCPImage(data=png, format="png").to_image_content()
    except Exception as exc:
        image_info["included"] = False
        image_info["error"] = f"{type(exc).__name__}: {exc}"
        image = None
    return image_info, image


def capture_output(result: CaptureResult, include_image: bool) -> CallToolResult:
    metadata = result.model_dump(mode="json")
    content = [TextContent(type="text", text=json.dumps(metadata, indent=2))]
    image_info = None
    if include_image:
        images = []
        if result.review_capture is not None:
            details = []
            for screenshot in result.review_capture.screenshots:
                info, image = png_attachment(
                    screenshot.screenshot_file_path,
                    "review_viewport" if result.success else "diagnostic_only",
                )
                info.update(
                    screenshot_index=screenshot.index, screenshot_file_path=screenshot.screenshot_file_path,
                    content_index=2 + len(images) if image is not None else None,
                )
                details.append(info)
                if image is not None:
                    images.append(image)
            image_info = {
                "included": bool(images), "image_count": len(images), "images": details,
                "error": None if details and all(info["included"] for info in details)
                else "No review images were captured, or one or more image attachments failed.",
            }
        else:
            image_info, image = png_attachment(
                result.screenshot_file_path, "page_preview" if result.success else "diagnostic_only",
            )
            if image is not None:
                images.append(image)
        # Text makes image status visible to the model; _meta makes it easy for clients to inspect.
        content.append(TextContent(type="text", text=json.dumps({"image_output": image_info}, indent=2)))
        content.extend(images)
    return CallToolResult(
        content=content, structured_content=metadata,
        meta={"image_output": image_info} if include_image else None,
    )
