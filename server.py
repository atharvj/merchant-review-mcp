"""A fictional merchant-risk demonstration using the official MCP SDK."""

import json
import logging
import os
from pathlib import Path
from typing import Annotated, Literal

from mcp.server import MCPServer
from mcp.server.transport_security import TransportSecuritySettings
from mcp.types import CallToolResult, ToolAnnotations
from pydantic import BaseModel, Field
from starlette.responses import FileResponse, PlainTextResponse

from capture.merchant_capture import CaptureResult, capture_page
from capture.capture_output import capture_output
from capture.review_ingestion import LoadedReviewScreenshot, load_approved_image

mcp = MCPServer("Merchant Risk Evaluation Demo", version="0.1.0")

# A separate local log proves that the Python function executed.
logger = logging.getLogger("merchant_risk.invocations")
logger.setLevel(logging.INFO)
logger.propagate = False
handler = logging.FileHandler(
    Path(__file__).with_name("invocations.log"), encoding="utf-8", delay=True
)
handler.setFormatter(logging.Formatter("%(asctime)s %(message)s"))
logger.addHandler(handler)

DEMO_RISKS = {
    "Demo Safe Store": "LOW",
    "Demo Review Store": "MEDIUM",
    "Demo Risk Store": "HIGH",
}


class RiskResult(BaseModel):
    merchant_name: str
    risk_level: Literal["LOW", "MEDIUM", "HIGH", "UNKNOWN"]
    reason: str
    demo_only: Literal[True] = True


@mcp.tool(
    annotations=ToolAnnotations(read_only_hint=True, open_world_hint=False),
)
def evaluate_merchant_risk(
    merchant_name: Annotated[str, Field(description="Merchant name to look up.")],
    website_url: Annotated[
        str | None, Field(description="Optional website URL; never visited or assessed.")
    ] = None,
) -> RiskResult:
    """Call when the user asks to evaluate merchant risk.

    Returns fictional, hardcoded demonstration results only: Demo Safe Store
    is LOW, Demo Review Store is MEDIUM, and Demo Risk Store is HIGH.
    Names must match exactly; all other names return UNKNOWN.
    The optional website URL is ignored. No research or real risk assessment
    takes place. Never present these results as evidence of safety or fraud.
    """
    risk_level = DEMO_RISKS.get(merchant_name, "UNKNOWN")
    reason = (
        f"Fictional demo: this example merchant is hardcoded as {risk_level}. "
        "No real risk assessment was performed."
        if risk_level != "UNKNOWN"
        else "No fictional demo entry exists for this name. "
        "No real risk assessment was performed."
    )
    result = RiskResult(merchant_name=merchant_name, risk_level=risk_level, reason=reason)
    logger.info(json.dumps({"tool": "evaluate_merchant_risk", **result.model_dump()}))
    return result


@mcp.tool(
    annotations=ToolAnnotations(
        read_only_hint=False, destructive_hint=False, open_world_hint=True,
    ),
)
async def capture_merchant_page(
    merchant_name: Annotated[str, Field(description="Merchant label for this screenshot.")],
    page_url: Annotated[str, Field(description="HTTPS page URL on an explicitly permitted host.")],
    include_image: Annotated[
        bool, Field(description="Attach an actual PNG preview as MCP image content; default false.")
    ] = False,
    capture_mode: Annotated[
        Literal["page", "reviews"], Field(description="Page preview (default) or visible written review sections.")
    ] = "page",
    max_review_screenshots: Annotated[
        int, Field(ge=1, le=3, description="Maximum review viewport screenshots, 1 to 3; used in reviews mode.")
    ] = 2,
) -> Annotated[CallToolResult, CaptureResult]:
    """Capture one permitted public merchant page using local Chromium.

    Use for a browser screenshot demonstration, starting with https://books.toscrape.com/.
    Other sites require operator configuration and permission for automated access.
    Opens a visible browser by default and saves a local PNG. A saved image alone
    is not success: blank pages, detected login screens, CAPTCHA/challenges and
    access-denied pages return success=false. Content checks are conservative
    heuristics; success never proves reviews were retrieved or a merchant is legitimate.
    No review text is returned as data, no login is attempted, and no LLM is called.
    Set include_image=true to receive a PNG image block plus the same metadata.
    Images are readable top-left previews, up to 1280x1280, not necessarily the
    full page. On failed/blocked captures an available image is diagnostic only.
    Set capture_mode=reviews to locate a rendered review heading and written
    review bodies, scroll them into view, and save up to max_review_screenshots
    readable viewports. Use include_image=true to receive those PNG images.
    Missing review sections are reported separately from navigation failures.
    Review detection is structural, not proof that reviews are authentic.
    """
    if capture_mode == "reviews":
        result = await capture_page(
            merchant_name, page_url, capture_mode="reviews", max_review_screenshots=max_review_screenshots,
        )
    else:
        result = await capture_page(merchant_name, page_url)
    logger.info(json.dumps({
        "tool": "capture_merchant_page", "merchant_name": merchant_name,
        "success": result.success, "content_status": result.content_status,
        "screenshot_file_path": result.screenshot_file_path,
    }))
    return capture_output(result, include_image)


@mcp.tool(annotations=ToolAnnotations(read_only_hint=True, open_world_hint=False))
def load_review_screenshot(
    merchant_name: Annotated[str, Field(min_length=1, max_length=200, description="Merchant label matching the operator's approval record.")],
    screenshot_id: Annotated[str, Field(
        min_length=1, max_length=64, pattern=r"^[a-z0-9][a-z0-9_-]{0,63}$",
        description="Approved screenshot identifier, not a filename, path, or URL.",
    )],
) -> Annotated[CallToolResult, LoadedReviewScreenshot]:
    """Load an operator-approved local PNG/JPEG and return its actual MCP image content.

    Use for human-assisted review-image evidence that the operator has permission
    to provide. Accepts only an identifier from approved_review_images, with a
    matching approval record and SHA-256 hash. Never visits source URLs, launches
    a browser, copies files, or approves images. Metadata is operator-declared;
    success means image validation/delivery, not verified reviews or merchant risk.
    Synthetic/validation samples are explicitly labeled. No sentiment or LLM call.
    """
    response = load_approved_image(merchant_name, screenshot_id)
    logger.info(json.dumps({
        "tool": "load_review_screenshot", "merchant_name": merchant_name,
        "screenshot_id": screenshot_id, "success": response.structured_content["success"],
        "error_code": response.structured_content["error_code"],
    }))
    return response


@mcp.custom_route("/demo/reviews", methods=["GET"])
async def synthetic_reviews_fixture(request):
    """One fixed synthetic HTML file; never an arbitrary local-file endpoint."""
    return FileResponse(Path(__file__).with_name("fixtures") / "reviews.html", media_type="text/html")


@mcp.custom_route("/demo/uci-reviews/{page_number:int}", methods=["GET"])
async def historical_reviews_fixture(request):
    """Six fixed, unlabeled dataset pages only; no source/labels/predictions file access."""
    page = request.path_params["page_number"]
    if page not in range(1, 7):
        return PlainTextResponse("Not found", status_code=404)
    return FileResponse(
        Path(__file__).with_name("fixtures") / "uci_reviews" / f"{page}.html",
        media_type="text/html", headers={"Cache-Control": "no-store"},
    )


if __name__ == "__main__":
    # Permit localhost, this exact ngrok host, and an optional configured tunnel host.
    allowed_hosts = ["127.0.0.1:*", "localhost:*"]
    allowed_origins = ["http://127.0.0.1:*", "http://localhost:*"]
    allowed_hosts.extend([
        "stooge-slinging-divisible.ngrok-free.dev",
        "stooge-slinging-divisible.ngrok-free.dev:443",
    ])
    allowed_origins.append("https://stooge-slinging-divisible.ngrok-free.dev")
    public_host = os.environ.get("MCP_PUBLIC_HOST", "").strip()
    if public_host:
        allowed_hosts.append(public_host)
        allowed_origins.append(f"https://{public_host}")
    mcp.run(
        transport="streamable-http",
        host="127.0.0.1",
        port=8000,
        streamable_http_path="/mcp",
        stateless_http=True,
        json_response=True,
        transport_security=TransportSecuritySettings(
            enable_dns_rebinding_protection=True,
            allowed_hosts=allowed_hosts, allowed_origins=allowed_origins
        ),
    )
