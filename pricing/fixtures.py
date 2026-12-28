"""Synthetic product documents and recorded search batches. No expected labels."""

from html import escape
import json

from website.navigation import Reply

ROOT = "https://larkspur.example/"
ITEM = ROOT + "products/h20"
BASE = dict(name="Blue H20 speaker", brand="Grove", manufacturer="Grove Works", model="H20",
            condition="New", color="Blue", pack="1", region="US", sku="LS-876", currency="USD")
CASES = ("h20", "storage", "clothing", "coffee", "bicycle", "service", "no-results", "outage",
         "missing-id", "metadata-conflict", "single", "above", "equal", "camera", "conditional")


def html(body):
    return Reply(200, f"""<!doctype html><html lang="en"><meta charset="utf-8"><title>Product listing</title>
    <style>body{{background:#f8f7f2;color:#16302c;font:21px/1.5 Arial;margin:55px auto;max-width:1050px}}
    header{{border-bottom:2px solid #386d64;padding-bottom:14px;font-size:18px}}
    h1{{font:48px Georgia;margin:28px 0 10px}} .price{{font-size:40px;font-weight:bold;color:#165d51}}
    section{{columns:2;margin:24px 0}} p{{margin:4px 0}} footer{{color:#58635e}}
    </style><header>SYNTHETIC CATALOG &nbsp; / &nbsp; Price comparison example</header>
    <main>{body}</main><footer>Offline example. No orders can be placed.</footer></html>""".encode())


def page(seller, price, *, stock="In stock", promo="", mismatch=None, stale=False,
         shipping=None, metadata=True, **attrs):
    props = dict(attrs)
    currency = props.pop("currency")
    title = props.pop("name")
    schema = {"@context": "https://schema.org", "@type": "Product", "name": title, **props,
              "offers": {"@type": "Offer", "price": mismatch if mismatch else price, "priceCurrency": currency,
                         "seller": {"name": seller}, "availability": "InStock" if stock == "In stock" else "OutOfStock"}}
    if stale:
        schema["offers"]["priceValidUntil"] = "2000-01-01"
    meta = f'<script type="application/ld+json">{json.dumps(schema)}</script>' if metadata else ""
    lines = "".join(f"<p>{k.title()}: {escape(v)}</p>" for k, v in props.items() if v)
    freight = "" if shipping is None else f"<p>Shipping: {currency} {shipping}</p>"
    return html(f"""{meta}<h1>{escape(title)}</h1><p>Sold by {escape(seller)}</p>
        <div class="price">{currency} {price}</div><p>{stock}</p>{freight}
        <section>{lines}</section><p>{escape(promo)}</p>""")


def catalog(case):
    """Return HTML and search leads in retrieval order. Prices must come from rendered pages."""
    if case not in CASES:
        raise ValueError("Unknown replay")
    site = {ROOT: html('<h1>Shop</h1><div class="product-card"><a href="/products/h20">See our featured item</a></div>')}
    if case == "service":
        return {ROOT: html("<h1>Repair studio</h1><p>Request a quote for custom work.</p>")}, []
    attrs, price = BASE.copy(), "64"
    rows = []
    if case == "h20":
        rows = [("Reed", "98", {"shipping": "4"}), ("Elm", "39", {"condition": "Refurbished"}),
                ("Birch", "102", {"shipping": "0"})]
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
