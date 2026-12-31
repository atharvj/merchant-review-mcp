"""Render the approved response bytes in network-isolated Chromium."""

import re
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
from hashlib import sha256
from urllib.parse import urlsplit

from capture.merchant_capture import inspect_page
from review_api.contract import ImageRef
from website.urls import Evidence

from .language import IDENTIFIERS
from .navigation import public_url
from .policy import Finding, extract, topic
from .rendering import has_contrast
from .urls import site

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
   if (text && links.length < 500 && !/^(?:mailto:|tel:)/i.test(href))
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
    if getattr(context, "public_nav", None):
        from .rendering import rendered

        async with rendered(context, visit, body) as page:
            yield page
        return
    page = await context.new_page()
    page.set_default_timeout(5000)
    sent = False

    async def serve(route):
        nonlocal sent
        req = route.request
        if (
            not sent
            and req.url == visit.final_url
            and req.resource_type == "document"
            and req.method == "GET"
        ):
            sent = True
            await route.fulfill(
                body=body,
                content_type="text/html; charset=utf-8",
                headers={
                    "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; form-action 'none'; base-uri 'none'",
                    "X-DNS-Prefetch-Control": "off",
                },
            )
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
        nav = getattr(context, "public_nav", None)
        if nav and site(visit.final_url) == nav.primary:
            info = await page.evaluate("""() => ({
                single:document.querySelectorAll(".product-card, .product_pod, [itemtype$='/Product']").length<=1 &&
                 !document.querySelector('meta[property="og:type"][content="product.group"]') &&
                 ![...document.querySelectorAll('script[type="application/ld+json"]')].some(s=>s.textContent.includes('"ItemList"') && !s.textContent.includes('"offers"')),
                logo:document.querySelector('header a[href="/"] img[alt],header img.logo[alt]')?.alt?.replace(/ logo$/i,""),
                name:document.querySelector('meta[property="og:site_name"],meta[name="application-name"]')?.content,
                canonical:document.querySelector('link[rel="canonical"]')?.href,
                product:!!document.querySelector('meta[property="og:type"][content*="product"], [itemtype$="/Product"],meta[property="product:price:amount"]') ||
                  [...document.querySelectorAll('script[type="application/ld+json"]')].some(s=>/"@type"\\s*:\\s*"Product"/i.test(s.textContent)),
                title:document.title.slice(0,160)
            })""")
            labels = [x.replace("-", "") for x in nav.primary.split(".")[:-1]]
            labels.append(nav.primary.replace("-", "").replace(".", ""))
            for value in [
                info.get("name"),
                info.get("logo"),
                *re.split(r"\s+[|—–-]\s+", info["title"]),
            ]:
                if (
                    value
                    and len(value) < 70
                    and re.fullmatch(r"[\w .&’'-]+", value)
                    and any(
                        re.sub("[^a-z0-9]", "", candidate.lower()) in labels
                        for candidate in [
                            value,
                            re.sub(r"\s+(?:press|store|shop|ltd|llc|inc|company)$", "", value, flags=re.I),
                        ]
                    )
                ):
                    nav.name = value.strip()
                    break
            identity = nav.normalize(info.get("canonical"))
            if identity and site(identity) == nav.primary and identity != visit.final_url:
                nav.render_notes.add("Declared canonical link (requested selectors preserved): " + identity)
            if visit.purpose in ("product", "storefront") and info["product"] and info["single"]:
                nav.product_urls = [visit.target]
        links = []
        for label, href, product in data["links"]:
            safe = nav.normalize(href) if nav else public_url(href)
            path = urlsplit(safe).path if safe else ""
            purpose = topic(label, path, product)
            if nav:
                if not safe or re.search(
                    r"/(?:guides?|blogs?|news|articles?|examples?|projects?|tutorials?)/", path, re.I
                ):
                    continue
                if (
                    purpose == "checkout"
                    and re.match("check out ", label, re.I)
                    and not re.search("checkout|payment|basket", path)
                ):
                    continue
                if purpose == "returns" and re.search(
                    r"\breturn to\b|\breboxing\b", label + " " + path, re.I
                ):
                    continue
                if re.search(r"/(?:pricing|plans)(?:/|$)", path):
                    purpose = "subscription"
                if re.search(r"/(?:customers|testimonials|customer-stories)/?$", path):
                    nav.review_links.append(safe)
                    continue
                if re.search(
                    r"\b(?:reviews?|testimonials?|customer stories|feedback)\b", label + " " + path, re.I
                ):
                    if safe not in nav.review_links:
                        nav.review_links.append(safe)
                    continue
                if re.search(r"/(?:products?|item|books|p|dp)/[^/]+", path) and purpose != "checkout":
                    purpose = "product"
                if purpose != "checkout" and (site(safe) != nav.primary or nav.refusal(safe, purpose)):
                    continue
                if purpose == "product" and not (
                    product
                    or re.search(
                        r"/(?:products?|items?|books?|p|dp|store|shop|sku|catalogue|merch)/[^/]+|\.html?$",
                        path,
                    )
                    or re.search(r"(?:\$|USD|€|£)\s*\d", label)
                ):
                    continue
                if purpose == "product" and (
                    not path.strip("/")
                    or re.search(r"/(?:products?|collections?|categor(?:y|ies)|shop)/?$", path)
                    or nav.product_urls
                    and nav.entry == nav.product_urls[0]
                ):
                    continue
            if purpose:
                links.append((purpose, safe, label if "://" not in label and "?" not in label else None))

        rows = []
        seen = set()
        for text, top, bottom in data["lines"]:
            fields = extract(text)
            if nav:
                fields = {
                    k: v
                    for k, v in fields.items()
                    if k not in IDENTIFIERS
                    or (
                        visit.purpose in ("product", "checkout")
                        and re.match(
                            r"^(?:model|sku|gtin|brand|size|mpn|color|condition|upc|ean|capacity)(?: number)?\s*[:#]",
                            text,
                            re.I,
                        )
                    )
                }
                if re.search(
                    r"\b(?:carrier|courier|postage|usps|fedex|delivery guarantee|shipping fees?|return to sender|return flights?|return on investment|tax returns?|returns? to stock)\b",
                    text,
                    re.I,
                ):
                    for key in ("refunds_denied", "final_sale", "return_days", "returns_denied"):
                        fields.pop(key, None)
            if (
                nav
                and not fields
                and visit.purpose
                in ("terms", "privacy", "returns", "shipping", "subscription", "contact", "about")
            ):
                if visit.purpose in ("contact", "about") and re.search(
                    r"\b(?:headquarters|founded|based in|registered office|support team|business hours|mailing address)\b",
                    text,
                    re.I,
                ):
                    fields = {"organization_excerpt": text}
                elif len(text) >= 35 and re.search(
                    r"\b(?:refunds?|returns?|delivery|ship(?:ping|ped)?|data|privacy|cancel\w*|subscription|bill(?:ed|ing)|month(?:ly)?|annually|charges?|warrant(?:y|ies)|disputes?|arbitration|renew\w*)\b",
                    text,
                    re.I,
                ):
                    if visit.purpose == "returns" and not re.search(r"refund|return|exchange", text, re.I):
                        continue
                    if visit.purpose in ("contact", "about") and ("|" in text or len(text.split()) < 6):
                        continue
                    fields = {visit.purpose + "_excerpt": text}
            if "://" in text or "token=" in text.lower() or "password" in text.lower():
                continue
            if fields and text not in seen:
                if nav and (top < 0 or bottom - top > 710):
                    continue
                rows.append((text, top, bottom, fields))
                seen.add(text)
        facts = []
        # Start at the first relevant paragraph. A new viewport is needed for distant text.
        for number in range(1, 4):
            if len(images) >= 24:
                visit.outcome = "image-budget"
                break
            start = max(0, rows[0][1] - 165) if rows else 0
            if nav and not rows and visit.purpose in ("storefront", "product"):
                start = await page.evaluate("""() => {
                    const node=[...document.querySelectorAll("main h1,h1,[itemprop=name]")].find(e=>e.checkVisibility()&&e.innerText.trim());
                    return node ? Math.max(0,node.getBoundingClientRect().top+scrollY-100):0
                }""")
            scroll = await page.evaluate(
                "y => {window.scrollTo({top:y,behavior:'instant'}); return scrollY}", start
            )
            visible = [row for row in rows if scroll <= row[1] and row[2] <= scroll + 900]
            if page.url != visit.final_url or (await inspect_page(page, 200))[0] != "useful_content":
                visit.outcome = "content-changed"
                return None
            png = await page.screenshot(type="png", full_page=False, timeout=5000)
            if nav and not has_contrast(png):
                visit.outcome = "blank-viewport"
                break
            if len(png) > 2_000_000:
                visit.outcome = "image-too-large"
                break
            key = f"web-{index:02}-{number}"
            images[key] = png
            visit.evidence_ids.append(key)
            evidence[key] = Evidence(
                source_url=visit.target,
                final_url=visit.final_url,
                captured_at=datetime.now(timezone.utc),
                capture_status="observed",
                excerpt=visible[0][0] if visible else (await page.title())[:300] or visit.purpose,
                image=ImageRef(original=key, sha256=sha256(png).hexdigest()),
            )
            for text, _, _, fields in visible:
                facts.extend(
                    Finding(
                        side=side,
                        scope=visit.purpose,
                        field=field,
                        value=value,
                        excerpt=text,
                        evidence_id=key,
                    )
                    for field, value in fields.items()
                )
            rows = [row for row in rows if row not in visible]
            if not rows or not visible:
                break
        if visit.outcome == "received":
            visit.outcome = "observed" if not rows else "excerpt-limit"
        return PageData(links, data["interactive"], facts)
