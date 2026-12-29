"""Synthetic product documents and recorded search batches. No expected labels."""

from html import escape
import json

from website.navigation import Reply

ROOT = "https://larkspur.example/"
ITEM = ROOT + "products/h20"
BASE = dict(name="Blue H20 speaker", brand="Grove", manufacturer="Grove Works", model="H20",
            condition="New", color="Blue", pack="1", region="US", sku="LS-876", currency="USD")
CASES = ("h20", "storage", "clothing", "coffee", "bicycle", "service", "no-results", "outage",
         "missing-id", "metadata-conflict", "single", "above", "equal", "camera", "conditional",
         "outdoor", "audio", "zero", "tablet",
         "negated-stock", "pack-title", "payments", "newsletter", "inventory", "packs", "finance",
         "localized", "marketplace", "multipliers")


def html(body):
    return Reply(200, f"""<!doctype html><html lang="en"><meta charset="utf-8"><title>Product listing</title>
    <style>body{{background:#f8f7f2;color:#16302c;font:21px/1.5 Arial;margin:55px auto;max-width:1050px}}
    header{{border-bottom:2px solid #386d64;padding-bottom:14px;font-size:18px}}
    h1{{font:48px Georgia;margin:28px 0 10px}} .price{{font-size:40px;font-weight:bold;color:#165d51}}
    section{{columns:2;margin:24px 0}} p{{margin:4px 0}} footer{{color:#58635e}}
    </style><header>SYNTHETIC CATALOG &nbsp; / &nbsp; Price comparison example</header>
    <main>{body}</main><footer>Offline example. No orders can be placed.</footer></html>""".encode())


def page(seller, price, *, stock="In stock", promo="", mismatch=None, stale=False,
         shipping=None, metadata=True, display=None, extra="", meta_pack=None, **attrs):
    props = dict(attrs)
    currency = props.pop("currency")
    title = props.pop("name")
    schema = {"@context": "https://schema.org", "@type": "Product", "name": title, **props,
              "offers": {"@type": "Offer", "price": mismatch if mismatch else price, "priceCurrency": currency,
                         "seller": {"name": seller}, "availability": "InStock" if stock == "In stock" else "OutOfStock"}}
    if meta_pack:
        schema["numberOfItems"] = meta_pack
    if stale:
        schema["offers"]["priceValidUntil"] = "2000-01-01"
    meta = f'<script type="application/ld+json">{json.dumps(schema)}</script>' if metadata else ""
    lines = "".join(f"<p>{k.title()}: {escape(v)}</p>" for k, v in props.items() if v)
    freight = "" if shipping is None else f"<p>Shipping: {currency} {shipping}</p>"
    return html(f"""{meta}<h1>{escape(title)}</h1><p>Sold by {escape(seller)}</p>
        <div class="price">{display or f"{currency} {price}"}</div><p>{stock}</p>{freight}
        <section>{lines}</section><p>{escape(promo)}</p>{extra}""")


def catalog(case):
    """Return HTML and search leads in retrieval order. Prices must come from rendered pages."""
    if case not in CASES:
        raise ValueError("Unknown replay")
    site = {ROOT: html('<h1>Shop</h1><div class="product-card"><a href="/products/h20">See our featured item</a></div>')}
    if case == "service":
        return {ROOT: html("<h1>Repair studio</h1><p>Request a quote for custom work.</p>")}, []
    attrs, price = BASE.copy(), "64"
    rows = []
    if case in ("h20", "negated-stock", "pack-title", "payments", "newsletter"):
        change = {
            "negated-stock": dict(stock="Not in stock", metadata=False),
            "pack-title": dict(name="Blue H20 speaker (Pack of 2)"),
            "payments": dict(promo="Pay in 4 equal payments. Price shown per payment."),
            "newsletter": dict(promo="Subscribe to our newsletter for updates."),
        }.get(case, {})
        rows = [("Reed", "98", {"shipping": "4", **change}), ("Elm", "39", {"condition": "Refurbished"}),
                ("Birch", "102", {"shipping": "0"})]
    elif case == "inventory":
        rows = [(f"Goods {i}", "50", dict(stock=message, metadata=False)) for i, message in enumerate((
            "Temporarily unavailable", "On backorder", "Pre-order now", "Discontinued",
            "May be in stock", "Not currently in stock", "In stock soon"))]
    elif case == "packs":
        rows = [(f"Store {i}", "20", dict(name="Speaker " + term)) for i, term in enumerate((
            "Set of two", "2-pack", "Twin pack", "3 count", "Case of 12", "Multipack"))]
        rows.append(("Boxes", "48", {"meta_pack": 4}))
    elif case == "multipliers":
        attrs.update(name="Amber oil 2 x 500 mL", pack="2", model="L3")
        rows = [("Smaller", "31", dict(name="Amber oil 2 × 250 mL")),
                ("One", "50", dict(name="Amber oil 1 x 1 L", pack="1")),
                ("West", "90", {}), ("Central", "110", {})]
    elif case == "finance":
        rows = [("Deposit", "9", dict(promo="Down payment. Balance due later.")),
                ("Plan", "17", dict(promo="Pay in 4 installments")),
                ("Alpha", "88", dict(promo="Full price shown. Optional financing in 4 installments.")),
                ("Beta", "112", dict(promo="Financing available. Pay in full or in 3 payments."))]
    elif case == "localized":
        attrs.update(currency="EUR", display="EUR 1.280,00")
        price = "1280"
        rows = [("French", "1500", dict(display="1 500,00 EUR")),
                ("Confused", "1000", dict(display="$1000")),
                ("German", "1700", dict(display="€1.700,00"))]
    elif case == "marketplace":
        rows = [("Swift & Co", "98", dict(extra='<aside>Subscription required <span class="price">USD 2</span></aside>')),
                ("Swift and Co LLC", "50", {}), ("Sale", "29", dict(promo="Save with coupon")),
                ("Shop", "102", dict(extra='<div class="recommendations">Sold out. Members only</div>'))]
    elif case == "outdoor":
        attrs.update(name="Grove Alpine rain shell", model="", size="L", color="Green")
        rows = [("Fog", "25", {"size": "M"}), ("Stone", "22", {"brand": "Other"}),
                ("Cloud", "69", {"sku": "DIFFERENT"}), ("Park", "71", {"sku": "X20"})]
    elif case == "audio":
        attrs.update(name="Stone studio monitors", variant="Balanced", generation="2")
        rows = [("Wrong", "20", {"variant": "Unbalanced"}), ("Single", "24", {"pack": "2"}),
                ("Bargain", "13", {"promo": "First order only"}), ("Set", "48", {"name": "Stone bundle"}),
                ("Lease", "11", {"promo": "Monthly payments required"})]
    elif case == "zero":
        rows = [("Broken", "0", {}), ("One", "54", {})]
    elif case == "tablet":
        attrs.update(name="Pilot tablet", model="T3", capacity="64 GB", gtin="4006381333931")
        rows = [("Pad", "40", {"name": "Pilot tablet 128 GB"}),
                ("Counter", "45", {"name": "Pilot tablet Model T4"}),
                ("Stock", "53", {"gtin": "4006381333930"}),
                ("Renew", "34", {"condition": "Refurbished"}),
                ("Badge", "55", {"name": "Pilot tablet 64GB"})]
    elif case == "storage":
        attrs.update(name="Slate phone", model="P6", capacity="256 GB", generation="6")
        rows = [("Old", "50", {"generation": "5"}), ("Small", "62", {"capacity": "128 GB"}),
                ("Used", "49", {"condition": "Used"}), ("Right", "71", {}),
                ("Mobile", "25", {"promo": "With activation on a carrier contract"})]
    elif case == "clothing":
        attrs.update(name="Hill running shoe", model="Trail 4", color="White", size="42", currency="EUR")
        rows = [("Runner", "80", {"size": "43"}), ("Track", "60", {"color": "Black"}),
                ("Feet", "72.50", {"metadata": False}), ("Sound", "63.50", {}), ("Local", "15", {"region": "EU"})]
    elif case == "coffee":
        attrs.update(name="Roast pods", model="R7", pack="12")
        rows = [("Mini", "5", {"pack": "6"}), ("Plan", "31", {"promo": "Subscription required"}),
                ("Box", "48", {"bundle": "With a mug"}), ("Club", "40", {"promo": "Members only price"})]
    elif case == "bicycle":
        attrs.update(name="Cascade road bike", model="Ridge", gtin="036000291452")
        rows = [("North", "109", {}), ("North Ltd", "79", {}), ("West", "89", {}),
                ("Larkspur Demo Shop", "40", {}), ("Sport", "55", {"gtin": "4006381333931"}),
                ("Red", "59", {"color": "Red"})]
    elif case == "camera":
        attrs.update(name="Pocket camera", model="", mpn="CAM-225")
        rows = [("Lens", "17", {"name": "Case for Pocket camera"}), ("Zoom", "109", {"sku": "another"}),
                ("Light", "95", {}), ("Copy", "15", {"promo": "Replica, authenticity unverified"}),
                ("Flash", "74", {"mpn": "CAM-224"})]
    elif case == "conditional":
        rows = [("Trade", "12", {"promo": "After trade-in"}), ("Loan", "9", {"promo": "12 installments"}),
                ("Euro", "81", {"currency": "EUR"}), ("Unavailable", "21", {"stock": "Sold out"}),
                ("Code", "18", {"promo": "With code SPRING"}), ("Dead", "11", {"blocked": True})]
    elif case == "metadata-conflict":
        rows = [("Stale", "15", {"stale": True}), ("Mismatch", "39", {"mismatch": "22"}),
                ("Retail", "90", {"metadata": False})]
    elif case == "missing-id":
        attrs.update(model="", brand="", sku="123")
        rows = [("Someone", "100", {}), ("Another", "200", {})]
    elif case in ("above", "equal", "single"):
        price = "125" if case == "above" else "100"
        rows = [("Reed", "98", {})]
        if case != "single":
            rows.append(("Birch", "102", {}))
    site[ITEM] = page("Larkspur Demo Shop", price, shipping="5", **attrs)
    urls = []
    for i, (seller, money, fields) in enumerate(rows):
        url = f"https://shop{i}.example/listing"
        site[url] = Reply(403) if fields.get("blocked") else page(seller, money, **(attrs | fields))
        urls.append(url)
    return site, [urls[:2], urls[2:]]
