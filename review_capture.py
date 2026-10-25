"""Locate rendered review sections and save at most three native-size viewports."""

import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field

REVIEW_LABEL = re.compile(
    r"^(?:(?:customer|product|shopper|buyer)\s+)?(?:reviews|ratings\s*(?:and|&)\s*reviews|feedback)"
    r"(?:\s*\([^)]*\)|\s+\d+)?\s*$", re.I,
)
REVIEW_ITEMS = '[itemprop="review"], [data-review], .review, .review-card, .review-item, article, blockquote'


class ReviewScreenshot(BaseModel):
    index: int
    screenshot_file_path: str
    timestamp: str
    scroll_y: float
    visible_review_indices: list[int]
    width: int
    height: int


class ReviewCapture(BaseModel):
    status: Literal["not_attempted", "captured", "section_not_found", "no_visible_reviews", "blocked", "error"] = "not_attempted"
    section_label: str | None = None
    review_items_found: int = 0
    visible_reviews_captured: int = 0
    max_screenshots: int = 2
    screenshots: list[ReviewScreenshot] = Field(default_factory=list)
    truncated: bool = False
    error: str | None = None
    page_content_status: str | None = None


async def review_bodies(section):
    """Require a rendered written body, not just a heading, stars, or review counter."""
    bodies = []
    seen = set()
    items = section.locator(REVIEW_ITEMS)
    for index in range(min(await items.count(), 100)):
        item = items.nth(index)
        if not await item.is_visible():
            continue
        candidates = item.locator('[itemprop="reviewBody"], [data-review-body], p')
        for offset in range(min(await candidates.count(), 5)):
            body = candidates.nth(offset)
            if not await body.is_visible():
                continue
            text = " ".join((await body.inner_text()).split())
            box = await body.bounding_box()
            if len(text) < 60 or len(text.split()) < 10 or not box or box["width"] < 80 or box["height"] < 20:
                continue
            key = (round(box["x"]), round(box["y"]), round(box["height"]))
            if key not in seen:
                seen.add(key)
                bodies.append(body)
            break
    return bodies


async def find_review_section(page):
    # Roles and visible labels avoid mistaking a navigation link for a review section.
    first_label = None
    for labels in (page.get_by_role("heading", name=REVIEW_LABEL), page.get_by_role("region", name=REVIEW_LABEL)):
        for index in range(min(await labels.count(), 10)):
            label = labels.nth(index)
            if not await label.is_visible():
                continue
            if first_label is None:
                first_label = label
            container = label
            for _ in range(5):
                if await container.evaluate("el => ['BODY', 'HTML'].includes(el.tagName)"):
                    break
                bodies = await review_bodies(container)
                if bodies:
                    return label, bodies
                container = container.locator("xpath=..")
    # Distinguish a heading-only/empty section from no review label at all.
    return first_label, []


async def viewport_reviews(bodies, viewport):
    visible = []
    for index, body in enumerate(bodies, 1):
        if not await body.is_visible():
            continue
        box = await body.bounding_box()
        if box:
            vertical = min(box["y"] + box["height"], viewport["height"]) - max(box["y"], 60)
            horizontal = min(box["x"] + box["width"], viewport["width"]) - max(box["x"], 0)
            if vertical >= min(40, box["height"] / 2) and horizontal >= 80:
                visible.append(index)
    return visible


async def capture_reviews(page, directory: Path, prefix: str, maximum: int, check_page) -> ReviewCapture:
    report = ReviewCapture(max_screenshots=maximum)
    try:
        label, bodies = await find_review_section(page)
        if label is None:
            report.status = "section_not_found"
            report.error = "Navigation succeeded, but no visible Reviews/Customer Reviews section was found."
            return report
        report.section_label = await label.evaluate("""el => (
            el.getAttribute('aria-label') ||
            (el.getAttribute('aria-labelledby') || '').split(' ').map(id => document.getElementById(id)?.textContent || '').join(' ').trim() ||
            el.innerText.split('\\n')[0]
        ).trim().slice(0, 160)""")
        report.review_items_found = len(bodies)
        if not bodies:
            report.status = "no_visible_reviews"
            report.error = "A review label was found, but no rendered written review bodies were detected."
            return report

        await label.scroll_into_view_if_needed()
        await label.evaluate("el => el.scrollIntoView({block: 'start', behavior: 'instant'})")
        viewport = page.viewport_size
        seen = set()
        previous_y = None
        for index in range(1, maximum + 1):
            await page.wait_for_timeout(150)
            status, error = await check_page()
            if status != "useful_content":
                report.status = "blocked"
                report.page_content_status = status
                report.error = error
                return report
            visible = await viewport_reviews(bodies, viewport)
            if not visible and index == 1:
                await bodies[0].scroll_into_view_if_needed()
                await bodies[0].evaluate("el => el.scrollIntoView({block: 'start', behavior: 'instant'})")
                visible = await viewport_reviews(bodies, viewport)
            y = await page.evaluate("window.scrollY")
            if not visible or (previous_y is not None and y <= previous_y + 1):
                break  # Never save an empty or duplicate viewport as review evidence.
            path = directory / f"{prefix}-review-{index:02d}.png"
            await page.screenshot(path=str(path), type="png", full_page=False, timeout=10000)
            report.screenshots.append(ReviewScreenshot(
                index=index, screenshot_file_path=str(path),
                timestamp=datetime.now(timezone.utc).isoformat(), scroll_y=y,
                visible_review_indices=visible, width=viewport["width"], height=viewport["height"],
            ))
            seen.update(visible)
            report.visible_reviews_captured = len(seen)
            previous_y = y
            remaining = False
            for body in bodies:
                box = await body.bounding_box()
                if box and box["y"] + box["height"] > viewport["height"]:
                    remaining = True
                    break
            report.truncated = remaining
            if not remaining or index == maximum:
                break
            await page.evaluate("step => window.scrollBy(0, step)", viewport["height"] - 120)

        report.visible_reviews_captured = len(seen)
        if report.screenshots:
            report.status = "captured"
        else:
            report.status = "no_visible_reviews"
            report.error = "Review bodies were detected, but none could be brought into the visible viewport."
    except Exception as exc:
        report.status = "error"
        report.error = f"Review capture failed: {type(exc).__name__}: {exc}"
    return report
