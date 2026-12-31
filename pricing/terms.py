"""Interpret only the selected offer. Unknown or contradictory terms stay out of the median."""

from decimal import Decimal
import re


def amount(text):
    token = re.sub(r"^(?:(?:sale|item|our|current|full|total) )?price\s*:?\s*", "", text.strip(), flags=re.I)
    match = re.fullmatch(r"([A-Z]{3})?\s*([£€$¥])?\s*(\d[\d., \u00a0\u202f]*?)\s*([A-Z]{3})?", token)
    if not match:
        return None, ""
    prefix, symbol, raw, suffix = match.groups()
    if {prefix,suffix} & {"SKU","MPN","EAN","UPC","QTY","VAT","PID","RRP","MSP"}:
        return None, ""
    unit = prefix or suffix or {"£": "GBP", "€": "EUR"}.get(symbol, "")
    if (prefix and suffix and prefix != suffix) or contradicts(symbol or "", unit):
        return None, ""
    # Require regular grouping. A single separator with three trailing digits is ambiguous.
    if re.fullmatch(r"\d{1,3}(?:[ \u00a0\u202f]\d{3})+(?:[.,]\d{1,2})?", raw):
        raw = re.sub(r"\s", "", raw)
    if re.fullmatch(r"\d{1,3}(?:,\d{3})+\.\d{1,2}", raw):
        raw = raw.replace(",", "")
    elif re.fullmatch(r"\d{1,3}(?:\.\d{3})+,\d{1,2}", raw):
        raw = raw.replace(".", "")
    if not re.fullmatch(r"\d{1,9}(?:[.,]\d{1,2})?", raw):
        return None, ""
    return Decimal(raw.replace(",", ".")), unit


def contradicts(text, unit):
    units = {"£": {"GBP"}, "€": {"EUR"}, "$": {"USD", "AUD", "CAD", "NZD", "SGD", "HKD", "MXN"},
             "¥": {"JPY", "CNY"}}
    return bool(unit and any(s in text and unit not in valid for s, valid in units.items()))


def inventory(text, stock, issues, from_meta):
    text = text.lower().replace("’", "'")
    unavailable = re.search(
        r"\b(?:not (?:currently |yet )?(?:in[- ]stock|available)|isn't (?:in stock|available)|"
        r"out of stock|sold out|unavailable|back[- ]?order\w*|pre[- ]?order\w*|discontinued|"
        r"no longer available|no stock|0 (?:left|in stock)|coming soon)\b", text)
    unclear = re.search(r"\b(?:stock (?:unknown|varies|unconfirmed)|check (?:local )?(?:stock|availability)|"
                        r"may be (?:in stock|available)|availability (?:varies|unknown)|if in stock|"
                        r"expected (?:back )?in stock|in stock (?:soon|next|on)|call for availability)\b", text)
    if unclear and not unavailable:
        issues.append("ambiguous-stock")
        return None
    visible = False if unavailable else True if re.search(r"\b(in[- ]stock|available now)\b", text) else None
    if not stock:
        return visible
    if stock not in {"instock", "outofstock", "soldout", "discontinued", "preorder", "backorder", "presale"}:
        issues.append("ambiguous-stock")
        return None
    if visible is None:
        from_meta.append("availability")
        return stock == "instock"
    if visible != (stock == "instock"):
        issues.append("stock-disagreement")
    return visible


NUMBERS = dict(zip("one two three four five six seven eight nine ten eleven twelve".split(), range(1, 13)))
NUMBER = r"(?:\d+|" + "|".join(NUMBERS) + ")"
COUNT = re.compile(rf"\b(?:(?:pack|case|set|box|bundle) of (?P<after>{NUMBER})|"
                   rf"(?P<before>{NUMBER})[- ]?(?:pack|count|ct|pcs|pieces|units)|"
                   rf"(?P<mult>{NUMBER})\s*[x×]\s*(?P<size>\d+(?:[.,]\d+)?\s*(?:ml|l|g|kg|oz))|"
                   r"(?P<twin>twin[- ]pack))\b", re.I)


def quantities(attrs, meta, issues):
    counts = set()
    for raw in (attrs.get("pack"), meta.get("pack")):
        if raw:
            raw = re.sub(r"[- ]?pack$", "", raw.lower())
            counts.add(str(NUMBERS.get(raw, raw)))
    title = attrs["name"].lower()
    for m in COUNT.finditer(title):
        word = m["after"] or m["before"] or m["mult"] or "two"
        counts.add(str(NUMBERS.get(word, word)))
        if m["size"]:
            value = m["size"].replace(",", ".").replace(" ", "")
            if attrs.get("size") and attrs["size"].lower().replace(" ", "") != value:
                issues.append("title-size-disagreement")
            attrs.setdefault("size", value)
    if len(counts) > 1:
        issues.append("quantity-disagreement")
    elif counts:
        attrs["pack"] = next(iter(counts))
        if not re.fullmatch(r"[1-9]\d{0,5}", attrs["pack"]):
            issues.append("ambiguous-quantity")
    if re.search(r"\b(?:multi[- ]?pack|assorted set|pack of \w+ (?:or|to) \w+|pack of \d+[-/]\d+)\b", title):
        issues.append("ambiguous-quantity")


def financing(text):
    # Explicit component prices take precedence over generic offers of credit.
    if re.search(r"per (?:payment|installment|instalment)|down[- ]payment|deposit required|"
                 r"price (?:shown )?is (?:a )?deposit|due today|financing required|price shown (?:per|monthly)|payment only", text, re.I):
        return True
    if re.search(r"full (?:purchase )?price|one[- ]time price|pay in full|financing (?:also )?(?:available|optional)|"
                 r"optional financing", text, re.I):
        return False
    return bool(re.search(r"install?ments?|per month|/\s*mo\b|monthly payments?|pay in \w+|"
                          r"\d+ (?:equal )?payments|financed price|on finance|per week|per fortnight", text, re.I))
