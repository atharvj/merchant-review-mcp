"""Read visible source nodes and keep native viewport evidence. No page scripts or interaction."""

import re
from datetime import date, datetime, timezone
from hashlib import sha256
from urllib.parse import urlsplit

from capture.merchant_capture import inspect_page
from capture.review_capture import CARD, find_review_section
from review_api.contract import ImageRef
from website.browser import document
from website.navigation import public_url
from website.rendering import has_contrast

from .schema import Proof, Review


def normalized(text):
    return " ".join(re.findall(r"[^\W_]+", text.casefold()))


def host(url):
    return urlsplit(url).hostname.removeprefix("www.")


def digest(value):
    return sha256(value.encode()).hexdigest()[:24]


def identify(request, url, info):
    name = normalized(request.merchant_name or "")
    own = host(url) == host(request.storefront_url)
    heading = normalized(info["heading"])
    context = " " + normalized(info["context"]) + " "
    same = name and (heading == name or heading.startswith(name + " ") or heading.endswith(" " + name))
    official = host(request.storefront_url) in info["sites"]
    signals = ["storefront-domain"] if own else []
    if same:
        signals.append("name-in-heading")
    if official:
        signals.append("official-site-linked")
    # Website-only requests need a matching domain link and a listing heading on third-party pages.
    domain_link = not name and official and bool(heading)
    generic_heading = heading in ("", "reviews", "customer reviews", "testimonials", "customer feedback")
    if (
        name
        and official
        and not generic_heading
        and normalized(host(request.storefront_url).split(".")[0]).replace(" ", "") == name.replace(" ", "")
        and re.sub(r"(?:customer )?reviews?$", "", heading).replace(" ", "") == name.replace(" ", "")
    ):
        same = True
        signals.append("domain-brand-in-heading")
    if (
        not same
        and not domain_link
        and not (own and (not name or generic_heading and (" " + name + " ") in context))
    ):
        return ("different" if heading else "uncertain"), signals + ["name-unconfirmed"]
    for field in ("location", "address", "category", "seller_id", "product"):
        expected = getattr(request, field)
        actual = info.get(field)
        if not expected:
            continue
        value = normalized(expected)
        if actual and (" " + value + " ") not in " " + normalized(actual) + " ":
            return "different", signals + ["conflicting-" + field]
        if actual or (" " + value + " ") in context:
            signals.append(field)
        elif field in ("location", "address", "seller_id"):
            return "uncertain", signals + ["unconfirmed-" + field]
    if own or official or any(x in signals for x in ("location", "address", "seller_id")):
        return "matched", signals
    return "uncertain", signals + ["name-only"]


INFO = r"""() => {
 const get=s=>[...document.querySelectorAll(s)].find(e=>e.checkVisibility({checkOpacity:true,checkVisibilityCSS:true}));
 const text=s=>get(s)?.innerText.trim().slice(0,240)||"";
 const outside=e=>!e.closest('article,blockquote,.review,[data-review],[itemprop=review],.bp-bz-review,[itemprop=reviewBody],[data-review-body],[data-review-id],.review-body,.testimonial,.review-card,.review-text');
 const links=[...document.links].filter(e=>outside(e)&&e.checkVisibility({checkOpacity:true,checkVisibilityCSS:true}));
 const heading=text('h1') || text('[itemprop=name]');
 return {heading,context:[heading,...[...document.querySelectorAll('h2,address,[itemprop=address],.location,main p,header,footer')]
    .filter(e=>outside(e)&&e.checkVisibility({checkOpacity:true,checkVisibilityCSS:true})).slice(0,45)
    .map(e=>e.innerText.slice(0,200))].join(' '),
   sites:links.map(e=>e.hostname.replace(/^www\./,'')), location:text('[itemprop=addressLocality],.location'),
   address:text('address,[itemprop=streetAddress]'), seller_id:text('[data-seller-id]'),
   category:text('[itemprop=category]'), product:text('[itemprop=sku]'),
   links:links.filter(e=>/\b(?:reviews?|testimonials?|feedback|ratings)\b/i.test(e.innerText+' '+e.pathname))
     .slice(0,12).map(e=>e.href)};
}"""

DETAIL = r"""(el,card)=>{
 const parent=el.closest(card)||el.closest('article,blockquote')||el;
 const visible=e=>e && e.checkVisibility({checkOpacity:true,checkVisibilityCSS:true});
 const inside=e=>{
   if(!visible(e)) return false;
   const r=e.getBoundingClientRect();
   if(r.left<0||r.top<0||r.right>innerWidth||r.bottom>innerHeight||r.width<10||r.height<8||
      e.scrollHeight>e.clientHeight+2 && e.clientHeight>0 || parseFloat(getComputedStyle(e).fontSize)<11) return false;
   for(const x of [.1,.5,.9]) for(const y of [.1,.5,.9]){
     const top=document.elementFromPoint(r.left+r.width*x,r.top+r.height*y);
     if(!top||!e.contains(top)) return false;
   }
   return true;
 };
 const get=s=>parent.querySelector(s);
 const reply=get('.owner-response,.merchant-response,.merchant-reply,[data-reply],.reply');
 const date=get('time,[itemprop=datePublished],.bp-bz-review-top,.pf-quote figcaption');
 const rating=get('[itemprop=ratingValue],.rating,[aria-label*="out of 5"]');
 const box=el.getBoundingClientRect();
 const text=el.innerText.trim();
 const partial=/…$|\.{3}["”]?$|read more$|show more$/i.test(text) ||
    !!get('[aria-expanded=false],.read-more,.truncated') ||
    (el.matches('p') && [...parent.querySelectorAll('p')].some(p=>p!==el &&
        !p.closest('.rating,.author,.reply,[data-reply],.merchant-response,.merchant-reply,.owner-response') &&
        visible(p) && p.innerText.trim().length>35));
 return {text,full:inside(el)&&!partial,partial,
   box:[box.left,box.top,box.width,box.height].map(Math.round),
   id:parent.getAttribute('data-review-id')||parent.id||'',
   rating:inside(rating)?rating.innerText||rating.getAttribute("aria-label")||'':'',
   date:inside(date)?date.getAttribute('datetime')||date.innerText:'',
   response:inside(reply)?reply.innerText.slice(0,500):null,
   heading:parent.closest('section,[role=region]')?.querySelector(':scope > h2,:scope > h3,:scope > [role=heading]')?.innerText?.slice(0,100),
   scope:parent.closest('[data-scope]')?.dataset.scope,
   testimonial:!!parent.closest('.testimonial,[data-testimonial],[class*="testimonial"],[id*="testimonial"]')};
}"""


def date_label(raw):
    m = re.search(
        r"(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\s+20\d\d|\d{4}-\d\d-\d\d", raw
    )
    return m[0] if m else None


def parse_date(raw):
    try:
        value = date.fromisoformat(raw[:10])
        if value <= datetime.now(timezone.utc).date():
            return value
    except ValueError:
        pass
    return None


def source_kind(req, url, heading):
    if re.search(r"marketplace(?:-wide)? (?:reviews|feedback)", heading, re.I):
        return "marketplace"
    if re.search(r"manufacturer (?:reviews|feedback)", heading, re.I):
        return "manufacturer"
    if re.search("product reviews", heading, re.I) or re.search(
        r"/(?:products?|items?)/", urlsplit(url).path
    ):
        return "product"
    if re.search("seller (feedback|reviews)", heading, re.I):
        return "marketplace-seller"
    if re.search(
        "testimonials|what (our )?(customers|clients|patients|buyers) (say|are saying)", heading, re.I
    ):
        return "testimonial"
    if host(url) == host(req.storefront_url):
        return "merchant-hosted"
    return "independent-directory"


async def collect(ctx, req, attempt, body, records, evidence, images):
    visit = attempt.visit
    url = visit.final_url
    async with document(ctx, visit, body) as page:
        status, _ = await inspect_page(page, 200)
        if status != "useful_content" or page.url != url:
            attempt.status = status if status != "useful_content" else "changed"
            return []
        info = await page.evaluate(INFO)
        attempt.identity, attempt.signals = identify(req, url, info)
        nav = getattr(ctx, "public_nav", None)
        links = [u for u in info["links"] if public_url(u)]
        if (
            nav
            and host(url) == nav.primary
            and not req.location
            and (
                normalized(req.merchant_name).replace(" ", "")
                in [p.replace("-", "") for p in nav.primary.split(".")[:-1]]
                or nav.name
                and normalized(nav.name) == normalized(req.merchant_name)
            )
        ):
            attempt.identity = "matched"
            attempt.signals = ["storefront-domain"]
        if nav:
            links = [v for u in info["links"] if (v := nav.normalize(u))]
        if attempt.identity != "matched":
            attempt.status = "identity-" + attempt.identity
            return []
        label, bodies = await find_review_section(page)
        if not bodies and nav:
            # Require an explicit quote or review body within a review region.
            locator = page.locator(
                '[itemtype$="/Review"] [itemprop=reviewBody], [data-review-id] [data-review-content], .review-card .review-content, .jdgm-rev__body, .yotpo-review-content, [data-testid="review-body"], .testimonial-text, [data-testimonial] blockquote, .testimonials blockquote, [class*="testimonial"] blockquote, [class*="testimonial"] q, [id*="testimonial"] blockquote'
            )
            for node in (await locator.all())[:30]:
                if not await node.is_visible():
                    continue
                if await node.evaluate("n=>n.matches('q') && !!n.closest('blockquote')"):
                    continue
                inner = node.locator("q")
                if await inner.count() == 1:
                    node = inner.first
                bodies.append(node)
        if not bodies:
            attempt.status = "empty-section" if label else "section-not-found"
            return links
        heading = (
            "Testimonials"
            if label is None
            else await label.evaluate(
                "e=>e.matches('h1,h2,h3,h4,[role=heading]')?e.innerText:e.getAttribute('aria-label')||''"
            )
        )
        product_page = bool(
            nav
            and (
                visit.target in nav.product_urls
                or await page.locator(
                    'meta[property="og:type"][content*="product"], [itemtype$="/Product"]'
                ).count()
            )
        )
        attempt.kind = "product" if product_page else source_kind(req, url, heading)
        attempt.located = len(bodies)
        remaining = list(range(min(30, len(bodies))))
        while remaining and len(attempt.evidence_ids) < 3 and len(images) < 9:
            first = remaining[0]
            await bodies[first].evaluate("e=>window.scrollTo(0,scrollY+e.getBoundingClientRect().top-180)")
            if (await inspect_page(page, 200))[0] != "useful_content":
                attempt.status = "blocked"
                return []
            rows = []
            key = f"review-{len(images) + 1:02}"
            for index in remaining[:12]:
                item = await bodies[index].evaluate(DETAIL, CARD)
                if not item["full"] or not 1 <= len(item["text"]) <= 4000:
                    continue
                scope = item.get("scope")
                if scope not in (
                    "product",
                    "manufacturer",
                    "marketplace",
                    "other-seller",
                    "merchant-reply",
                ):
                    local_kind = source_kind(req, url, item.get("heading") or heading)
                    scope = "testimonial" if item["testimonial"] else local_kind
                if product_page or (
                    nav and item.get("heading") and "product reviews" in item["heading"].lower()
                ):
                    scope = "product"
                if nav and (len(item["text"].split()) < 3 or not re.search(r"[a-zA-Z]{3}", item["text"])):
                    continue
                rating = re.fullmatch(
                    r"(?:.*?rating: )?([1-5])(?:\s*(?:/|out of)\s*5| stars?)?", item["rating"].strip(), re.I
                )
                source_id = item["id"] if re.fullmatch(r"[a-zA-Z0-9_-]{1,90}", item["id"]) else None
                identifier = digest(url + "|" + (source_id or str(index)) + "|" + normalized(item["text"]))
                rows.append(
                    (
                        index,
                        Review(
                            review_id=identifier,
                            source_id=source_id,
                            evidence_id=key,
                            box=item["box"],
                            body=item["text"],
                            date_label=date_label(item["date"]),
                            posted=parse_date(item["date"]),
                            rating=int(rating[1]) if rating else None,
                            response=item["response"],
                            origin="browser-text",
                            sample=attempt.sample,
                            kind=scope,
                            status="out-of-scope"
                            if scope
                            in ("product", "manufacturer", "marketplace", "other-seller", "merchant-reply")
                            else "included",
                        ),
                    )
                )
            remaining = [i for i in remaining if i != first and all(j != i for j, _ in rows)]
            if not rows:
                continue
            png = await page.screenshot(type="png", full_page=False, timeout=5000)
            if nav and not has_contrast(png):
                attempt.status = "blank-viewport"
                return []
            if len(png) > 2_000_000:
                attempt.status = "oversize"
                return []
            images[key] = png
            evidence[key] = Proof(
                source_url=visit.target,
                final_url=url,
                platform=host(url),
                captured_at=datetime.now(timezone.utc),
                capture_status="observed",
                excerpt=rows[0][1].body[:460],
                origin="browser",
                scroll_y=round(await page.evaluate("scrollY")),
                image=ImageRef(original=key, sha256=sha256(png).hexdigest()),
            )
            attempt.evidence_ids.append(key)
            records.extend(r for _, r in rows)
        attempt.incomplete = len(bodies) - sum(r.evidence_id in attempt.evidence_ids for r in records)
        attempt.status = "written" if attempt.evidence_ids else "incomplete"
        return links
