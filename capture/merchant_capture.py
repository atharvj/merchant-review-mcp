"""One-page browser capture; no review extraction or access-control workarounds."""

import os
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit
from uuid import uuid4

from pydantic import BaseModel

from capture.review_capture import ReviewCapture, capture_reviews, find_review_section

PROJECT_DIR = Path(__file__).resolve().parents[1]
SCREENSHOT_DIR = PROJECT_DIR / "screenshots"
# Owner-authorized synthetic fixture only; never apply this header to merchant sites.
AUTHORIZED_NGROK_FIXTURE_URL = "https://stooge-slinging-divisible.ngrok-free.dev/demo/reviews"
AUTHORIZED_UCI_FIXTURE_URLS = frozenset(
    f"https://stooge-slinging-divisible.ngrok-free.dev/demo/uci-reviews/{page}"
    for page in range(1, 7)
)


def fixture_request_headers(url: str) -> dict[str, str]:
    authorized = url == AUTHORIZED_NGROK_FIXTURE_URL or url in AUTHORIZED_UCI_FIXTURE_URLS
    return {"ngrok-skip-browser-warning": "1"} if authorized else {}


class CaptureResult(BaseModel):
    merchant_name: str
    requested_url: str
    final_url: str | None = None
    screenshot_file_path: str | None = None
    timestamp: str
    success: bool = False
    content_status: Literal[
        "useful_content", "blank", "login_required", "captcha", "access_denied",
        "http_error", "timeout", "disallowed_url", "error",
    ] = "error"
    error: str | None = None
    headless: bool = False
    http_status: int | None = None
    blocked_request_count: int = 0
    review_capture: ReviewCapture | None = None


def allowed_url(url: str, hosts: set[str]) -> bool:
    """Exact permitted HTTPS hosts only, with no credentials or custom ports."""
    try:
        parsed = urlsplit(url)
        return (
            not any(ord(char) < 33 for char in url)
            and parsed.scheme == "https"
            and parsed.hostname in hosts
            and parsed.port in (None, 443)
            and parsed.username is None
            and parsed.password is None
        )
    except ValueError:
        return False


def classify_content(
    title: str, text: str, *, password_visible: bool, captcha_visible: bool,
    body_visible: bool, http_status: int | None,
) -> tuple[str, str | None]:
    """Conservative heuristics, not proof of review access or merchant legitimacy."""
    sample = (title + "\n" + text[:4000]).casefold()
    if captcha_visible or any(phrase in sample for phrase in (
        "captcha", "verify you are human", "verify that you are human",
        "checking your browser", "unusual traffic", "just a moment...",
    )):
        return "captcha", "Possible CAPTCHA or browser challenge; no bypass attempted."
    if http_status in (401, 403, 429) or any(phrase in sample for phrase in (
        "access denied", "request blocked", "403 forbidden", "permission denied",
        "you have been blocked", "too many requests",
    )):
        return "access_denied", "Access denied or rate limited; no retry or bypass attempted."
    if password_visible or re.search(r"\b(log\s*in|sign\s*in)\b", title.casefold()) or any(
        phrase in sample for phrase in ("login required", "log in to continue", "sign in to continue")
    ):
        return "login_required", "Login page detected; no credentials entered."
    if http_status is None or not 200 <= http_status < 300:
        return "http_error", f"The page did not return a successful HTTP response ({http_status})."
    if not body_visible or len(" ".join(text.split())) < 80:
        return "blank", "Page is blank or has too little visible text to confirm useful content."
    return "useful_content", None


async def inspect_page(page, http_status):
    """Shared blocked-page check, including after scrolling in review mode."""
    body = page.locator("body")
    visible = await body.is_visible()
    text = await body.inner_text() if visible else ""
    status, error = classify_content(
        await page.title(), text,
        password_visible=await page.locator('input[type="password"]:visible').count() > 0,
        captcha_visible=await page.locator(
            'iframe[src*="recaptcha"]:visible, iframe[src*="hcaptcha"]:visible, '
            'iframe[src*="challenges.cloudflare.com"]:visible'
        ).count() > 0,
        body_visible=visible, http_status=http_status,
    )
    if status == "blank" and visible and (await find_review_section(page))[1]:
        return "useful_content", None
    return status, error


async def capture_page(
    merchant_name: str, page_url: str, *, capture_mode: Literal["page", "reviews"] = "page",
    max_review_screenshots: int = 2,
) -> CaptureResult:
    result = CaptureResult(
        merchant_name=merchant_name, requested_url=page_url,
        timestamp=datetime.now(timezone.utc).isoformat(),
    )
    if capture_mode not in ("page", "reviews") or not 1 <= max_review_screenshots <= 3:
        result.error = "Use capture_mode page/reviews and max_review_screenshots between 1 and 3."
        return result
    if capture_mode == "reviews":
        result.review_capture = ReviewCapture(max_screenshots=max_review_screenshots)
    hosts = {"books.toscrape.com"} | {
        host.strip().lower() for host in os.environ.get("MCP_SCREENSHOT_ALLOWED_HOSTS", "").split(",")
        if host.strip()
    }
    if not allowed_url(page_url, hosts):
        result.content_status = "disallowed_url"
        result.error = "Use HTTPS on books.toscrape.com or an explicitly permitted hostname."
        return result

    try:
        # Lazy import keeps the existing risk tool usable before Playwright is installed.
        from playwright.async_api import TimeoutError as BrowserTimeout
        from playwright.async_api import async_playwright

        mode = os.environ.get("MCP_BROWSER_HEADLESS", "0")
        if mode not in ("0", "1"):
            raise ValueError("MCP_BROWSER_HEADLESS must be 0 (visible) or 1 (headless).")
        result.headless = mode == "1"
        os.environ.setdefault("PLAYWRIGHT_BROWSERS_PATH", str(PROJECT_DIR / ".playwright-browsers"))

        async with async_playwright() as playwright:
            browser = await playwright.chromium.launch(headless=result.headless, timeout=15000)
            try:
                context = await browser.new_context(
                    viewport={"width": 1280, "height": 900},
                    accept_downloads=False, service_workers="block",
                )

                async def restrict_requests(route):
                    if not allowed_url(route.request.url, hosts) or route.request.method not in ("GET", "HEAD"):
                        result.blocked_request_count += 1
                        await route.abort()
                        return
                    # Browser routing can skip subsequent redirect hops. Fetch each
                    # response without following redirects, then pass it to Chromium.
                    try:
                        fixture_headers = fixture_request_headers(route.request.url)
                        options = {"headers": {**route.request.headers, **fixture_headers}} if fixture_headers else {}
                        response = await route.fetch(max_redirects=0, timeout=15000, **options)
                        if 300 <= response.status < 400 and response.headers.get("location"):
                            result.blocked_request_count += 1
                            if route.request.is_navigation_request():
                                result.content_status = "disallowed_url"
                                result.error = "Redirects are stopped in this POC. Use the final permitted HTTPS URL directly."
                            await route.abort()
                        else:
                            await route.fulfill(response=response)
                    except Exception as exc:
                        result.error = f"Page resource request failed: {type(exc).__name__}: {exc}"
                        await route.abort()

                await context.route("**/*", restrict_requests)
                await context.route_web_socket("**/*", lambda socket: socket.close())
                page = await context.new_page()
                page.set_default_timeout(10000)
                try:
                    response = await page.goto(page_url, wait_until="load", timeout=30000)
                    result.http_status = response.status if response else None
                    # A short settling interval for rendering, not a guarantee for every dynamic site.
                    await page.wait_for_timeout(1000)
                    status, error = await inspect_page(page, result.http_status)
                    result.content_status = status
                    result.error = error
                except BrowserTimeout:
                    result.content_status = "timeout"
                    result.error = "Navigation or rendering timed out; any screenshot is diagnostic only."
                except Exception as exc:
                    detail = f"Navigation/rendering failed: {type(exc).__name__}: {exc}"
                    result.error = f"{result.error + ' ' if result.error else ''}{detail}"

                result.final_url = page.url if page.url != "about:blank" else None
                if result.final_url and not allowed_url(result.final_url, hosts):
                    result.content_status = "disallowed_url"
                    result.error = "The final URL is outside the permitted HTTPS hosts."
                # Save evidence even for a challenge, login, blank page, or timeout.
                SCREENSHOT_DIR.mkdir(exist_ok=True)
                filename = f"merchant-page-{datetime.now(timezone.utc):%Y%m%dT%H%M%S}-{uuid4().hex[:8]}.png"
                screenshot_path = SCREENSHOT_DIR / filename
                await page.screenshot(path=str(screenshot_path), type="png", full_page=True, timeout=10000)
                result.screenshot_file_path = str(screenshot_path)
                result.timestamp = datetime.now(timezone.utc).isoformat()
                result.success = result.content_status == "useful_content" and result.error is None
                if capture_mode == "reviews":
                    if result.success:
                        result.review_capture = await capture_reviews(
                            page, SCREENSHOT_DIR, screenshot_path.stem, max_review_screenshots,
                            lambda: inspect_page(page, result.http_status),
                        )
                        result.success = result.review_capture.status == "captured"
                        result.error = result.review_capture.error
                        if result.review_capture.page_content_status:
                            result.content_status = result.review_capture.page_content_status
                    else:
                        result.review_capture.status = "blocked" if result.content_status in (
                            "captcha", "login_required", "access_denied", "blank", "http_error"
                        ) else "not_attempted"
                        result.review_capture.error = result.error
            finally:
                await browser.close()
    except Exception as exc:
        result.success = False
        result.content_status = "error"
        result.error = f"{result.error + ' ' if result.error else ''}{type(exc).__name__}: {exc}"
    return result
