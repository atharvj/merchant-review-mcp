"""Intent and clause scope are independent of transport authorization."""

import re
from product_identity import Identity, match, normalize

IDENTIFIERS = {
    "sku": "sku", "gtin": "gtin", "ean": "gtin", "upc": "gtin", "model": "model",
    "mpn": "mpn", "brand": "brand", "color": "color", "colour": "color", "size": "size",
    "capacity": "capacity", "generation": "generation", "condition": "condition",
}
LABEL = re.compile(r"\b(" + "|".join(IDENTIFIERS) + r")(?: number)?(?:\s*[:#]\s*|\s+)([a-z0-9_-]+)", re.I)


def purchase_intent(label):
    words = normalize(label).split()
    if not words:
        return False
    if words[0] in ("buy", "purchase", "order", "shop", "get"):
        if set(words[1:]) & {"history", "tracking", "help", "policy", "guide", "status", "support"}:
            return False
        return words[0] in ("buy", "purchase") or bool(
            set(words[1:]) & {"item", "this", "here", "via", "from", "on", "at", "today"}
            or (words[0] == "order" and "now" in words)
        )
    return False


def attributes(text):
    fields = {key.lower(): val for key, val in LABEL.findall(text)}
    if "sku" in fields:
        # Use the description *outside* the stock code for corroboration.
        description = LABEL.sub("", text)
        model = re.search(r"\b[A-Za-z]{1,8}\d{1,6}[A-Za-z0-9-]*\b", description)
        color = re.search(r"\b(blue|red|black|white|silver|green|yellow|gray|gold)\b", description, re.I)
        if model:
            fields.setdefault("model", model.group())
        if color:
            fields.setdefault("color", color.group())
    return fields


def linked_identity(facts):
    sides = []
    for side in ("storefront", "destination"):
        data = {}
        for row in facts:
            if row.side != side or row.field not in IDENTIFIERS:
                continue
            key = IDENTIFIERS[row.field]
            if key in data and normalize(data[key]) != normalize(row.value):
                return "contradictory-" + key
            data[key] = row.value
        sides.append(Identity(**data))
    result = match(*sides, linked=True)
    return None if result.status == "accepted" else result.reason


def restrictions(text):
    """Scope prohibitions to their object. Silence about returns says nothing about refunds."""
    phrase = normalize(text.replace("n't", " not").replace("n’t", " not"))
    if not re.search(r"\b(?:return\w*|refund\w*|nonrefund\w*|nonreturn\w*|final sale)\b", phrase):
        return {}
    if re.search(r"\b(?:unless|except|excluding|only if|subject to|may|might|discretion|case by case|"
                 r"not (?:a |considered )?final sale|not nonrefundable|not nonreturnable|if approved)\b", phrase):
        return {"uncertain_terms": text}
    if "final sale" in phrase:
        return {"final_sale": text}
    result = {}
    for root, key in (("return", "returns_denied"), ("refund", "refunds_denied")):
        obj = rf"{root}(?:s|ed|able)?"
        negation = rf"(?:no {root}s?\b|non ?{root}able|(?:cannot|can not|not|never) (?:be |accept |issue |provide |offer |allow |give |process )?{obj}\b|{root}s? (?:are |will be |will |is )?(?:not |never )(?:be )?(?:accepted|issued|allowed|offered|provided|available|permitted))"
        if re.search(r"\b"+negation+r"\b", phrase):
            result[key] = text
    return result
