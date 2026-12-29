"""Locate rendered review sections and save at most three native-size viewports."""

import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field

REVIEW_LABEL = re.compile(
    r"^(?:what (?:our )?(?:customers|clients|patients|buyers) (?:say|are saying)|testimonials|"
    r"what patients praise and complain about|(?:most recent |recent )?(?:google )?reviews|"
    r"(?:(?:customer|product|shopper|buyer|seller|verified|client|patient) )?"
    r"(?:reviews|ratings\s*(?:and|&)\s*reviews|feedback|testimonials))(?:\s*\([^)]*\)|\s+\d+)?\s*$", re.I,
)
CARD = ('[itemprop="review"],[itemtype$="/Review"],[data-review],[data-review-id],'
        '.review,.review-card,.review-item,.cp-rv-card,.bp-bz-review,.pf-quote,.testimonial')
BODY = '[itemprop="reviewBody"],[data-review-body],.review-text,.review-body,.bp-bz-review-text'
EXCLUDE = ('.merchant-response,.merchant-reply,.owner-response,[data-reply],.reply,.advertisement,'
           '.faq,.related-products,.recommendations,.product-description,nav,[hidden],[aria-hidden=true]')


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


async def find_review_section(page):
    """Use explicit cards or quotes inside the nearest review region. Never climb into the page."""
    labels = page.get_by_role("heading", name=REVIEW_LABEL).or_(page.get_by_role("region", name=REVIEW_LABEL))
    label, headings = None, []
    for item in (await labels.all())[:12]:
        if await item.is_visible():
            if label is None:
                label = item
            headings.append((await item.inner_text()).strip().lower())
    nodes = page.locator(f"{BODY}, {CARD}, blockquote")
    indices = await nodes.evaluate_all(r"""(nodes, cfg) => {
      const {card, body, exclude, headings}=cfg;
      const written = [], seen = new Set();
      for (const [i,node] of nodes.slice(0,250).entries()) {
        const item=node.closest(card), explicit=node.matches(body);
        if(node.closest(exclude) || !node.checkVisibility({checkOpacity:true,checkVisibilityCSS:true})) continue;
        if(!item && !explicit) {
          const section=node.closest('section,[role=region],.testimonials,.reviews') || node.parentElement;
          const head=[...section.querySelectorAll('h1,h2,h3,h4,[role=heading]')]
            .filter(h=>h.compareDocumentPosition(node)&4).pop();
          if(!head || !headings.includes(head.innerText.trim().toLowerCase())) continue;
        }
        const target=explicit ? node : node.querySelector(body) ||
          node.querySelector('blockquote p') || node.querySelector('blockquote,p') || node;
        if (target.closest(exclude) || seen.has(target) || !target.checkVisibility({checkOpacity:true,checkVisibilityCSS:true})) continue;
        const text=target.innerText.trim();
        if(!text || !/\p{L}{2}/u.test(text) || /^(?:no (?:written )?reviews?|write a review|read more|[\d./ ]+ (?:stars?|ratings?|reviews?))\b/i.test(text)) continue;
        if(target===node && !explicit && node.children.length && !node.matches("blockquote")) continue;
        if(target===node && node.querySelector('p') && node.matches("blockquote") && !explicit) continue;
        if(!explicit && !item && text.split(/\s+/).length<3) continue;
        seen.add(target);
        written.push([i,target===node ? -1 : [...node.querySelectorAll("*")].indexOf(target)]);
      }
      return written;
    }""", dict(card=CARD, body=BODY, exclude=EXCLUDE, headings=headings))
    bodies = [nodes.nth(i) if j < 0 else nodes.nth(i).locator("*").nth(j) for i, j in indices[:100]]
    return label if label is not None else (bodies[0] if bodies else None), bodies


async def viewport_reviews(bodies, viewport):
    visible = []
    for index, body in enumerate(bodies, 1):
        if not await body.is_visible():
            continue
        box = await body.bounding_box()
        if box:
            vertical = min(box["y"] + box["height"], viewport["height"]) - max(box["y"], 60)
            horizontal = min(box["x"] + box["width"], viewport["width"]) - max(box["x"], 0)
            if vertical >= min(40, box["height"] / 2) and horizontal >= min(40, box['width']):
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
            !el.matches('h1,h2,h3,h4,h5,h6,[role=heading],[role=region],section') ? 'Written reviews' : el.getAttribute('aria-label') ||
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
