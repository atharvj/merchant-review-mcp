"""Render the approved response bytes in network-isolated Chromium."""

from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
from hashlib import sha256
from urllib.parse import urlsplit

from capture.merchant_capture import inspect_page
from review_api.contract import Evidence, ImageRef

from .navigation import public_url
from .policy import Finding, extract, topic

# Page code is disabled. These evaluations are fixed inspector code only.
VISIBLE = r"""() => {
 const visible = el => {
   const r = el.getBoundingClientRect();
   return r.height && r.width && r.right > 0 && r.left < innerWidth &&
     el.checkVisibility({checkOpacity:true, checkVisibilityCSS:true});
 };
 const links = [];
 let interactive = false;
 for (const el of document.querySelectorAll("a,button,input[type=submit],[role=button]")) {
   if (!visible(el)) continue;
   const text = (el.innerText || el.value || el.getAttribute("aria-label") || "").trim();
   const href = el.getAttribute("href");
   if (!href || !el.matches("a") || el.hasAttribute("onclick") || el.hasAttribute("download")
       || /^(#|javascript:)/i.test(href)) {
     if (/buy|cart|checkout|pay now|order now|purchase/i.test(text)) interactive = true;
     continue;
   }
   if (text && links.length < 150 && !/^(?:mailto:|tel:)/i.test(href))
     links.push([text.slice(0,120), el.href, !!el.closest('[itemtype*="Product"],.product_pod,.product-card')]);
 }
 const lines = [];
 const nodes = document.querySelectorAll("p,li,dd,dt,tr,td,th,div,section,article,h1,h2,h3,address,span,footer,main");
 for (const el of Array.from(nodes).slice(0,1800)) {
   if (!visible(el) || el.closest("nav,button") || (el.tagName!=="TR" && el.querySelector("p,li,div,section,article,td,dd"))) continue;
   const r = el.getBoundingClientRect();
   if (r.height > 810 || r.left < 0 || r.right > innerWidth+1) continue;
   for (const line of (el.tagName === "TR" ? [el.innerText.replace("\t",": ")] : el.innerText.split("\n"))) {
     const text = line.replace(/\s+/g, " ").trim();
     if (text && text.length <= 500 && lines.length < 300)
       lines.push([text, Math.ceil(scrollY+r.top), Math.ceil(scrollY+r.bottom)]);
   }
 }
 return {links, interactive, lines};
}"""


@dataclass
class PageData:
    links: list
    interactive: bool
    facts: list[Finding]


@asynccontextmanager
async def document(context, visit, body):
    page = await context.new_page()
    page.set_default_timeout(5000)
    sent = False

    async def serve(route):
        nonlocal sent
        req = route.request
        if not sent and req.url == visit.final_url and req.resource_type == "document" and req.method == "GET":
            sent = True
            await route.fulfill(body=body, content_type="text/html; charset=utf-8", headers={
                "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; form-action 'none'; base-uri 'none'",
                "X-DNS-Prefetch-Control": "off",
            })
        else:
            await route.abort()

    try:
        await page.route("**/*", serve)
        await page.goto(visit.final_url, wait_until="load")
        yield page
    finally:
        await page.close()


async def render(context, visit, body, side, images, evidence, index):
    async with document(context, visit, body) as page:
        status, _ = await inspect_page(page, 200)
        if status != "useful_content":
            visit.outcome = status
            return None
        data = await page.evaluate(VISIBLE)
        links = []
        for label, href, product in data["links"]:
            safe = public_url(href)
            purpose = topic(label, urlsplit(safe).path if safe else "", product)
            if purpose:
                links.append((purpose, safe, label if "://" not in label and "?" not in label else None))

        rows = []
        seen = set()
        for text, top, bottom in data["lines"]:
            fields = extract(text)
            if "://" in text or "token=" in text.lower() or "password" in text.lower():
                continue
            if fields and text not in seen:
                rows.append((text, top, bottom, fields))
                seen.add(text)
        facts = []
        # Start at the first relevant paragraph. A new viewport is needed for distant text.
        for number in range(1, 4):
            if len(images) >= 24:
                visit.outcome = "image-budget"
                break
            start = max(0, rows[0][1] - 165) if rows else 0
            scroll = await page.evaluate("y => {window.scrollTo({top:y,behavior:'instant'}); return scrollY}", start)
            visible = [row for row in rows if scroll <= row[1] and row[2] <= scroll + 900]
            if page.url != visit.final_url or (await inspect_page(page, 200))[0] != "useful_content":
                visit.outcome = "content-changed"
                return None
            png = await page.screenshot(type="png", full_page=False, timeout=5000)
            if len(png) > 2_000_000:
                visit.outcome = "image-too-large"
                break
            key = f"web-{index:02}-{number}"
            images[key] = png
            visit.evidence_ids.append(key)
            evidence[key] = Evidence(
                source_url=visit.target, final_url=visit.final_url, captured_at=datetime.now(timezone.utc),
                capture_status="observed", excerpt=visible[0][0] if visible else (await page.title())[:300] or visit.purpose,
                image=ImageRef(original=key, sha256=sha256(png).hexdigest()),
            )
            for text, _, _, fields in visible:
                facts.extend(Finding(side=side, scope=visit.purpose, field=field, value=value,
                                     excerpt=text, evidence_id=key) for field, value in fields.items())
            rows = [row for row in rows if row not in visible]
            if not rows or not visible:
                break
        if visit.outcome == "received":
            visit.outcome = "observed" if not rows else "excerpt-limit"
        return PageData(links, data["interactive"], facts)
