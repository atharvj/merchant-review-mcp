"""Interpret one visible retail offer. Structured data can disagree or help identify it."""

import json
import re
from datetime import date, datetime, timezone
from decimal import Decimal, InvalidOperation
from hashlib import sha256
from urllib.parse import urlsplit

from capture.merchant_capture import inspect_page
from product_identity import Identity, code, gtin
from review_api.contract import ImageRef
from website.browser import VISIBLE, document
from website.navigation import public_url
from website.policy import topic
from website.rendering import has_contrast
from website.urls import Evidence

from .compare import Listing
from .terms import amount, contradicts, financing, inventory, quantities

PROMOS = {
    "membership": r"members?[- ]only|members? price|membership required|club price",
    "subscription": r"subscription(?:s)?\b|subscribe (?:and|&) save|subscribe to buy|auto[- ]?renew",
    "carrier-contract": r"carrier contract|with activation|service plan|with contract",
    "trade-in": r"trade[- ]?in",
    "conditional": r"with (?:code|coupon|rebate)|after rebate|minimum purchase|when you buy|starting at|"
    r"after coupon|save with|with discount code|new customers only|with qualifying purchase|first order only",
    "authenticity-unverified": r"counterfeit|replica|knock[- ]?off|authenticity (?:unknown|unverified)",
}


def products(nodes):
    for text in nodes:
        try:
            data = json.loads(text, parse_float=Decimal)
        except (ValueError, RecursionError):
            continue
        for obj in data if isinstance(data, list) else [data]:
            if not isinstance(obj, dict):
                continue
            children = obj.get("@graph", [])
            for row in [obj, *(children if isinstance(children, list) else [])]:
                if isinstance(row, dict) and (
                    row.get("@type") in ("Product", "Book")
                    or isinstance(row.get("@type"), list)
                    and any(t in ("Book", "Product") for t in row["@type"])
                ):
                    yield row


def label(value):
    if isinstance(value, dict):
        value = value.get("name", "")
    return str(value).strip()[:180] if isinstance(value, (str, int, Decimal)) else ""


def structured(raw, issues, url=None):
    rows = list(products(raw))
    if url and len(rows) > 1:
        selected = [r for r in rows if r.get("url") == url]
        if len(selected) == 1:
            rows = selected
    if len(rows) != 1:
        if rows:
            issues.append("multiple-products")
        return {}
    product = rows[0]
    offer = product.get("offers", {})
    if isinstance(offer, list):
        selected = [r for r in offer if isinstance(r, dict) and url and r.get("url") == url]
        if len(selected) == 1 and all(isinstance(r, dict) and r.get("url") for r in offer):
            offer = selected
        if len(offer) > 1:
            issues.append("multiple-offers")
        offer = offer[0] if offer else {}
    if not isinstance(offer, dict):
        offer = {}
    data = {
        field: label(product.get(field))
        for field in ("name", "brand", "manufacturer", "color", "model", "mpn", "size", "sku")
    }
    for key in ("numberOfItems", "packQuantity", "pack"):
        if label(product.get(key)):
            if data.get("pack") and data["pack"] != label(product[key]):
                issues.append("quantity-disagreement")
            data["pack"] = label(product[key])
    codes = [
        label(product[k]) for k in ("gtin", "gtin8", "gtin12", "gtin13", "gtin14", "isbn") if product.get(k)
    ]
    if len({gtin(c) or c for c in codes}) > 1:
        issues.append("contradictory-barcodes")
    data["gtin"] = next(iter(codes), "")
    for key, field in (
        ("price", "price"),
        ("priceCurrency", "currency"),
        ("seller", "seller"),
        ("availability", "stock"),
        ("itemCondition", "condition"),
    ):
        data[field] = label(offer.get(key))
    data["condition"] = data["condition"].split("/")[-1].lower().removesuffix("condition")
    data["stock"] = data["stock"].split("/")[-1].lower()
    if offer.get("priceValidUntil"):
        try:
            if date.fromisoformat(str(offer["priceValidUntil"])[:10]) < datetime.now(timezone.utc).date():
                issues.append("stale-metadata")
        except ValueError:
            issues.append("invalid-expiry")
    return {k: v for k, v in data.items() if v}


def parse(data, url, origin):
    issues = []
    text = data["text"]
    title = data["title"][:180]
    meta = structured(data["json"], issues, data.get("selected_url"))
    for key, value in data.get("tags", {}).items():
        value = label(value)
        if not value:
            continue
        if key == "stock":
            value = value.lower().split("/")[-1].replace(" ", "").replace("_", "")
        if key == "condition":
            value = value.lower().split("/")[-1].removesuffix("condition")
        if key in meta:
            try:
                agrees = (
                    Decimal(meta[key]) == Decimal(value)
                    if key == "price"
                    else code(meta[key]) == code(value)
                )
            except InvalidOperation:
                agrees = False
            if not agrees:
                issues.append(key + "-metadata-conflict")
        else:
            meta[key] = value
    price, currency = amount(data["price"])
    if price is None:
        issues.append("price-not-visible")
    if not title:
        issues.append("name-not-visible")
    if "price" in meta:
        try:
            if Decimal(meta["price"]) != price:
                issues.append("price-disagreement")
        except InvalidOperation:
            issues.append("invalid-price")
    if (currency and meta.get("currency", currency) != currency) or contradicts(
        data["price"], meta.get("currency")
    ):
        issues.append("currency-disagreement")
    currency = currency or meta.get("currency", "")
    if not re.fullmatch("[A-Z]{3}", currency):
        currency = ""
    attrs = {"name": title}
    for line in text.splitlines():
        m = re.fullmatch(
            r"(brand|manufacturer|model(?: number)?|gtin|upc|ean|isbn(?:-13)?|mpn|sku|condition|size|"
            r"storage|capacity|color|colour|generation|pack(?: quantity)?|region|bundle|"
            r"variant|kind|seller|sold by)\s*[:#]?\s+(.{1,120})",
            line.strip(),
            re.I,
        )
        if not m:
            continue
        key = m[1].lower()
        if key == "manufacturer" and re.match(r"part number\b", m[2], re.I):
            continue
        value = re.split(
            r"\s+(?:category|categories|brand|tags?|sku|mpn):\s*", m[2], maxsplit=1, flags=re.I
        )[0].strip()
        key = {
            "isbn": "gtin",
            "isbn-13": "gtin",
            "upc": "gtin",
            "ean": "gtin",
            "colour": "color",
            "storage": "capacity",
            "model number": "model",
            "sold by": "seller",
            "pack quantity": "pack",
        }.get(key, key)
        # A prose headline such as "Model F? More like Model A+" is not a part number.
        if key == "model" and ("?" in value or len(value.split()) > 6):
            continue
        if key in attrs and code(attrs[key]) != code(value):
            issues.append("contradictory-" + key)
        attrs[key] = value
    for key, pattern in {
        "condition": r"\b(new|used|refurbished|renewed|pre-owned|open box)\b",
        "capacity": r"\b(\d+\s*(?:GB|TB|MB))\b",
        "generation": r"\b(?:gen(?:eration)?\s*)(\d+)\b",
        "size": r"\bsize\s*[:#-]?\s*(\d+(?:\.\d+)?|XX?L|[SML])\b",
        "color": r"\b(red|blue|silver|black|green|white|pink|gold)\b",
        "kind": r"\b(case for|cover for|compatible with|accessory for|replacement for)\b",
        "bundle": r"\b(bundle|kit|with accessories)\b",
    }.items():
        m = re.search(pattern, title, re.I)
        if m:
            if key in attrs and code(attrs[key]) != code(m[1]):
                issues.append("title-" + key + "-disagreement")
            attrs.setdefault(key, m[1])
    # A shorter catalog name can omit an explicit variant suffix. Preserve it
    # as a required match field when a visible product ID corroborates the SKU.
    if (
        data.get("selected_url")
        and meta.get("name")
        and meta.get("sku")
        and title.startswith(meta["name"] + " - ")
    ):
        suffix = title[len(meta["name"]) + 3 :].strip()
        if (
            suffix
            and re.search(r"(?im)^product id:\s*" + re.escape(meta["sku"]) + r"\s*$", text)
            and not attrs.get("variant")
        ):
            attrs["variant"] = suffix
            meta.pop("name")
    from_meta = []
    for key in (*Identity.model_fields, "seller"):
        if key == "pack" or key not in meta:
            continue
        if attrs.get(key):
            if code(meta[key]) != code(attrs[key]):
                issues.append(key + "-disagreement")
        elif key != "name":
            attrs[key] = meta[key]
            from_meta.append(key)
    quantities(attrs, meta, issues)
    explicit = re.search(r"\bmodel(?: number)?\s*[:#]?\s+([a-z0-9_-]+(?:\.[a-z0-9_-]+)*)", title, re.I)
    if explicit and any(c.isdigit() for c in explicit[1]):
        if attrs.get("model") and code(explicit[1]) != code(attrs["model"]):
            issues.append("title-model-disagreement")
        attrs.setdefault("model", explicit[1])
    seller = attrs.pop("seller", "")
    if (
        not seller
        and data.get("site_label")
        and not re.search(r"\b(marketplace|sold by|third.party seller)\b", text, re.I)
    ):
        seller = data["site_label"]
        from_meta.append("storefront-name")
    if data.get("selected_url") and not attrs.get("sku"):
        catalog_id = re.search(r"(?im)^(?:product id|[\w .-]+ item #):\s*(\w[\w.-]{0,38})\b", text)
        if catalog_id:
            attrs["sku"] = catalog_id[1]
    available = inventory(data.get("stock_text", text), meta.get("stock"), issues, from_meta)
    shipping = None
    for line in text.splitlines():
        if re.fullmatch(r"free shipping|shipping:\s*free", line, re.I):
            shipping = Decimal(0)
        elif line.lower().startswith("shipping:"):
            cost, unit = amount(line.split(":", 1)[1])
            if unit == currency:
                shipping = cost
    terms = re.sub(
        r"\b(?:subscribe to (?:our |the )?)?(?:newsletter|email updates) subscription\b",
        "",
        text,
        flags=re.I,
    )
    restrictions = [k for k, pattern in PROMOS.items() if re.search(pattern, terms, re.I)]
    if financing(terms):
        restrictions.append("installment")
    return Listing(
        url=url,
        origin=origin,
        product=Identity(**attrs),
        seller=seller,
        price=price,
        currency=currency,
        available=available,
        shipping=shipping,
        issues=issues,
        metadata_fields=from_meta,
        restrictions=restrictions,
    )


# The title and the advertised amount must fit together in the captured viewport.
OFFER = r"""() => {
 const ignored = 'nav,aside,footer,header,.cart,.cart-block,.cart-summary,[class*="mini-cart"],[id*="cart-block"],.shopping-cart,[role=banner],.recommendations,.related-products,[data-recommendations],.newsletter,.site-banner,del,s,strike';
 const inactive = e => {
   const option=e.closest('[role=option],li[id*="option_"],[data-variant-option]');
   if(!option) return false;
   const selected='[aria-selected=true],.ui-selected,[data-selected=true]';
   return !!option.parentElement.querySelector(selected) && !option.matches(selected) && !option.querySelector(selected);
 };
 const visible = e => !inactive(e) && !e.closest(ignored) && e.checkVisibility({checkOpacity:true,checkVisibilityCSS:true})
   && e.getBoundingClientRect().height > 0 && parseFloat(getComputedStyle(e).fontSize)>=11;
 const root=document.querySelector("main") || document.body;
 const first = s => [...root.querySelectorAll(s)].find(visible);
 const h=first("h1") || first("[itemprop=name],.product-title");
 const tiers=[];
 for(const t of root.querySelectorAll('table')) {
   const rows=[...t.rows].filter(visible);
   const headers=[...(rows[0]?.cells || [])].map(c=>c.innerText.trim());
   if(headers.length!==2 || !/^(qty\.?|quantity|price break)$/i.test(headers[0]) || !/^(?:unit )?price/i.test(headers[1])) continue;
   const single=rows.slice(1).filter(r=>r.cells.length===2 && /^1(?:\+|\s*[-–]\s*\d+)?$/.test(r.cells[0].innerText.trim()));
   if(single.length===1 && visible(single[0].cells[1])) {
     const currency=headers[1].match(/USD|US\$|GBP|EUR|CAD|AUD/i)?.[0]?.toUpperCase()?.replace("US$","USD")||"";
     tiers.push({cell:single[0].cells[1],currency,header:rows[0],table:t});
   }
 }
 const tier=tiers.length===1?tiers[0]:null;
 const prices=[...root.querySelectorAll("[itemprop=price],.price,.price_color,[data-price],.product-price")]
   .filter(e=>visible(e) && !e.closest('del,s,strike,.compare-at-price,.old-price,.list-price') && (!tier || !tier.table.contains(e)));
 if(tier) prices.unshift(tier.cell);
 const p=tier?.cell || prices.find(e=>!h || (h.compareDocumentPosition(e)&4)) || prices[0] || [...root.querySelectorAll('p,span,strong,div')].find(e=>
   visible(e) && e.innerText.length<45 && /^(?:(?:sale |item )?price\s*:\s*)?(?:(?:USD|EUR|CAD|GBP|AUD|NZD|CHF|INR|JPY)\s*|[$€£])\d/i.test(e.innerText));
 if(h && p) window.scrollTo({top:Math.min(h.getBoundingClientRect().top,p.getBoundingClientRect().top)+scrollY-70,
                              behavior:'instant'});
 const inFrame = e=>{
   const r=e.getBoundingClientRect(), at=document.elementFromPoint(r.x+r.width/2,r.y+r.height/2);
   return r.left>=0 && r.right<=innerWidth && r.top>=0 && r.bottom<=innerHeight && at && e.contains(at);
 };
 // Collect rendered text by block without changing the captured DOM.
 const lines = new Map(), walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
 for(let n, i=0; (n=walker.nextNode()) && i++<10000;) {
   const e=n.parentElement;
   if (!n.textContent.trim() || !visible(e)) continue;
   let block=e.closest('p,li,dd,dt,tr,div,section,article,h1,h2,h3,main') || e;
   // A labelled table cell can sit next to an unrelated link or widget.
   const cell=e.closest('td,th');
   if(cell && /^(brand|manufacturer|sku|model|mpn|isbn|upc|ean|gtin)\s*:\s*\S/i.test(cell.innerText.trim())) block=cell;
   lines.set(block,(lines.get(block)||'')+' '+n.textContent.trim());
 }
 const unitPrice=p?.innerText.trim() || "";
 const prefix=tier?.currency && !/^[A-Z]{3}/.test(unitPrice)?tier.currency+" ":"";
 const listing=document.querySelector('meta[property="og:site_name"]')?.content;
 const siteLabel=[listing,...document.title.split(/\s+[|—–:-]\s+/),document.querySelector('header img[alt*="logo" i]')?.alt]
    .filter(Boolean).map(s=>s.split(/[,·]/)[0].replace(/\s+(industries|store|shop|inc\.?|logo|ltd\.?)$/i,"").trim())
    .find(s=>s.toLowerCase().replace(/[^a-z0-9]/g,'')===location.hostname.replace(/^www\./,'').split('.')[0]);
 return {title:h?.innerText.trim() || "", price:prefix+unitPrice,siteLabel,
   tierVisible:!tier || (inFrame(tier.header) && inFrame(tier.cell.parentElement.cells[0])),
   category:!tier && root.querySelectorAll('.product-card,.product_pod,[itemtype$="/Product"]').length>1 && !h?.closest('[itemtype$="/Product"]'),
   together:!!(h && p && inFrame(h) && inFrame(p)), multiple:new Set(prices.map(e=>e.innerText)).size>1,
   text:[...lines.values()].map(s=>s.trim()).join('\n').slice(0,16000), json:[...document.querySelectorAll('script[type="application/ld+json"]')]
   .slice(0,8).map(e=>e.textContent.slice(0,64000))};
}"""


TAGS = r"""() => {
 const tag=(...keys)=>{
  for(const key of keys) {
   const el=document.querySelector('meta[property="'+key+'"],meta[name="'+key+'"],[itemprop="'+key+'"]');
   if(el) return (el.content||el.href||el.innerText||'').trim().slice(0,180);
  }
  return '';
 };
 return {brand:tag('product:brand','brand'),model:tag('product:model','model'),manufacturer:tag('manufacturer'),
   price:tag('product:price:amount','og:price:amount','price'),currency:tag('product:price:currency','og:price:currency','priceCurrency'),
   stock:tag('product:availability','availability'),condition:tag('product:condition','itemCondition'),
   sku:tag('product:retailer_item_id','sku'),mpn:tag('product:mpn','mpn'),
   gtin:tag('book:isbn','product:gtin','gtin','gtin13','gtin12','gtin14','isbn'),
   color:tag('product:color','color'),size:tag('product:size','size'), seller:tag('seller')};
}"""


async def inspect(context, visit, body, origin, images, evidence):
    async with document(context, visit, body) as page:
        status, _ = await inspect_page(page, 200)
        if status != "useful_content" or page.url != visit.final_url:
            visit.outcome = status if status != "useful_content" else "changed"
            return None, []
        data = await page.evaluate(OFFER)
        nav = getattr(context, "public_nav", None)
        if nav:
            data["tags"] = await page.evaluate(TAGS)
            data["selected_url"] = visit.final_url
            label_text = data.get("siteLabel") or ""
            if (
                label_text
                and len(label_text) < 70
                and re.sub("[^a-z0-9]", "", label_text.lower())
                in urlsplit(visit.final_url).hostname.replace("-", "").split(".")
            ):
                data["site_label"] = label_text.strip()
            data["stock_text"] = re.sub(r"(?i)\bbackorders allowed\b", "", data["text"])
        links = []
        for title, href, hint in (await page.evaluate(VISIBLE))["links"]:
            safe = nav.normalize(href) if nav else public_url(href)
            if safe and (
                hint or topic(title, safe) == "product" or "/products/" in safe or "/books/" in safe
            ):
                links.append(safe)
        if not data["price"] and re.search(r"custom quote|request a quote|quote only", data["text"], re.I):
            return Listing(url=visit.target, origin=origin, issues=["custom-service"]), []
        item = parse(data, visit.target, origin)
        item.final_url = visit.final_url
        if nav and urlsplit(visit.final_url).query:
            from urllib.parse import parse_qsl

            for key, value in parse_qsl(urlsplit(visit.final_url).query):
                if key.lower() in ("lang", "locale", "currency", "v"):
                    continue
                attr = {"variant_id": "variant", "colour": "color", "isbn": "gtin"}.get(
                    key.lower(), key.lower()
                )
                if code(getattr(item.product, attr, "")) != code(value):
                    item.issues.append("unconfirmed-selector")
                    break
        if nav and data["category"]:
            item.issues.append("category-page")
            return item, links
        if nav and not data["tierVisible"]:
            item.issues.append("tier-not-in-frame")
            return item, links
        if data["multiple"]:
            item.issues.append("multiple-visible-prices")
        if not data["together"] or item.price is None:
            item.issues.append("insufficient-visible-evidence")
            return item, links
        png = await page.screenshot(type="png", full_page=False)
        if nav and not has_contrast(png):
            item.issues.append("blank-viewport")
            return item, links
        if len(png) > 2_000_000:
            item.issues.append("image-too-large")
            return item, links
        key = f"price-{len(images) + 1:02}"
        images[key] = png
        evidence[key] = Evidence(
            source_url=visit.target,
            final_url=visit.final_url,
            captured_at=datetime.now(timezone.utc),
            capture_status="observed",
            excerpt=f"{item.product.name} — {data['price'][:90]}",
            image=ImageRef(original=key, sha256=sha256(png).hexdigest()),
        )
        item.source = "browser"
        item.evidence_id = key
        return item, links
