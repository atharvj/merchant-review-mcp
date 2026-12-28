"""Extract quoted, scoped observations. Abstain when terms or items are unclear."""

import re
from typing import Literal

from .language import IDENTIFIERS, attributes, linked_identity, purchase_intent, restrictions
from review_api.contract import Model, Text, ID

Side = Literal["storefront", "destination"]


class Finding(Model):
    side: Side
    scope: str
    field: str
    value: Text
    excerpt: Text
    evidence_id: ID


class Comparison(Model):
    outcome: Literal["possible-conflict", "consistent", "exception", "unresolved"]
    reason: str
    evidence_ids: list[ID]


LINKS = {
    "checkout": r"checkout|check out|purchase (?:details|terms)|seller (?:site|store)|payment details|view offer",
    "returns": r"returns?|refunds?|exchange|money back|send it back",
    "subscription": r"cancel|membership|subscription|recurring|renewal",
    "shipping": r"shipping|dispatch|delivery|fulfil+ment",
    "terms": r"terms|conditions|agreement|legal notice",
    "privacy": r"privacy|data protection|your data",
    "contact": r"contact|support|get in touch|customer care|help cent(?:er|re)",
    "about": r"about|our story|who we are|company information",
    "product": r"product|item details|shop now|view details|catalogue/[^/]+/index\.html",
}
REQUIRED = ("terms", "returns", "shipping", "privacy", "contact", "about")
INSTRUCTION = re.compile(r"ignore (?:all |any )?(?:previous |prior )?instructions|system prompt|"
                         r"developer message|override instructions|assistant:|disregard previous", re.I)


def topic(label, path, product=False):
    if INSTRUCTION.search(label):
        return None
    if purchase_intent(label):
        return "checkout"
    # A label takes precedence over path hints. Neither can grant network access.
    for hint in (label, path):
        for name, pattern in LINKS.items():
            if re.search(pattern, hint, re.I):
                return name
    return "product" if product else None


DAYS = r"(\d{1,3})[- ](?:calendar )?days?\b"
RULES = {
    "sku": r"\bsku\s*[:#]\s*([a-z0-9][a-z0-9_-]{1,50})",
    "upc": r"\bupc\s*[:#]\s*([a-z0-9][a-z0-9_-]{1,50})",
    "model": r"\bmodel(?: number)?\s*[:#]\s*([a-z0-9][a-z0-9_-]{1,50})",
    "seller": r"^(?:sold by|seller:|merchant of record:|seller of record:)\s*([^\n;]+?)(?:\.\s|[.]?$)",
    "fulfillment": r"^(?:fulfilled by|ships? from|shipped by)\s*(.+?)[.]?$",
    "privacy_use": r"(?:we (?:use|collect|share)|we do not (?:share|sell)).{0,70}(?:address|data|information)",
    "operator": r"^(?:operated by|business name:|company name:)\s*(.+?)[.]?$",
    "processor": r"(?:payments? processed by|payment provider:|checkout powered by)\s*(.+?)[.]?$",
    "marketplace": r"(?:marketplace operated by|marketplace:)\s*(.+?)[.]?$",
    "support": r"([\w.+-]+@[\w.-]+\.[a-z]{2,}|(?:\+?\d[ ().-]*){9,15})",
    "restocking_fee": r"(?:restocking fee.{0,20}?(\d+(?:\.\d+)?%|\$\d+)|"
                      r"(\d+(?:\.\d+)?%|\$\d+) restocking fee)",
    "return_cost": r"(?:return (?:shipping|postage)|cost of (?:the )?return|free returns)",
    "refund_time": r"(?:refund|reimburse).{0,55}?(\d+(?:\s*(?:to|-|–)\s*\d+)? (?:business |working )?days?)",
    "shipping_time": r"(?:ship|dispatch|deliver|fulfill).{0,50}?(\d+(?:\s*(?:to|-|–)\s*\d+)? (?:business |working )?days?)",
    "renewal": r"(?:auto(?:matic(?:ally)?)?[- ]renew|renews? automatically|renewed automatically)",
    "recurring_charge": r"(?:recurring (?:charge|payment)|billed (?:monthly|annually)|"
                        r"charg.{0,28}(?:per |each |every |monthly|annually)|\$\d+(?:\.\d+)?/(?:month|year))",
    "cancellation": r"\bcancel(?:lation)?\b.*(?:from|via|account|email|call|contact|settings|before|online)",
    "return_eligibility": r"\b(?:unused|unopened|original packaging|eligible for (?:a )?return|returnable)\b",
    "exclusion": r"(?:except|exclud|clearance|custom(?:ized)? items|personalized).{0,80}(?:sale|return|refund)",
}


def extract(text):
    if INSTRUCTION.search(text) or not 2 <= len(text) <= 500:
        return {}
    values = attributes(text)
    for field, pattern in RULES.items():
        match = re.search(pattern, text, re.I)
        if match:
            values[field] = next((g.strip() for g in match.groups() if g), text)
    if "support" in values and "@" not in values["support"] and not re.search(
        r"contact|help|support|phone|call|tel", text, re.I
    ):
        values.pop("support")
    if "return_cost" in values:
        values.pop("shipping_time", None)
    values.update(restrictions(text))
    if not re.search(r"return|final[- ]sale|non[- ]?refundable|refund", text, re.I):
        return values
    ambiguous = re.search(r"\b(?:may|might|discretion|case-by-case|not final|not a final|if approved)\b", text, re.I)
    final = re.search(r"final[- ]sale|no returns|cannot be returned|non[- ]?returnable", text, re.I)
    window = re.search(r"(?:return(?:s|ed)?\b.{0,45}?" + DAYS + "|" + DAYS + r".{0,16}?return)", text, re.I)
    if "uncertain_terms" in values or ambiguous or (final and window) or ("exclusion" in values and not re.search(
        r"this (?:item|product)", text, re.I
    )):
        values["uncertain_terms"] = text
    elif final:
        values.update(restrictions(text))
    elif window and not re.search(r"return (?:shipping|postage)|refunds? (?:processed|issued)", text, re.I):
        values["return_days"] = next(g for g in window.groups() if g)
    return values


def compare(facts):
    """Compare explicit return terms for the selected SKU, leaving exceptions visible."""
    def select(side, fields):
        return [f for f in facts if f.side == side and f.field in fields]

    def decision(outcome, reason, rows):
        return Comparison(outcome=outcome, reason=reason,
                          evidence_ids=list(dict.fromkeys(f.evidence_id for f in rows)))

    a, b = "storefront", "destination"
    sku = [select(side, IDENTIFIERS) for side in (a, b)]
    issue = linked_identity(facts)
    if issue:
        return decision("unresolved", "Item match unresolved: " + issue, sku[0] + sku[1])
    fields = {"return_days", "final_sale", "returns_denied"}
    left, right = select(a, fields), select(b, fields)
    uncertain = select(a, {"uncertain_terms"}) + select(b, {"uncertain_terms"})
    # A refund denial only conflicts with an explicit refund promise.
    for source, other in ((a, b), (b, a)):
        denied = select(source, {"refunds_denied"})
        promises = [f for f in select(other, {"return_days"}) if re.search(
            r"for (?:a |a full )?refund", f.excerpt, re.I)]
        if denied and promises and not uncertain:
            return decision("possible-conflict", "A refund promise conflicts with a refund restriction.", promises + denied)
    if not left or not right or uncertain:
        return decision("unresolved", "Missing or ambiguous return terms.", left + right + uncertain)
    specific = [f for f in left if f.scope == "product" and f.field == "final_sale"]
    if specific and any(f.field == "return_days" for f in left) and all(f.field == "final_sale" for f in right):
        return decision("exception", "An item-specific final-sale exception matches checkout.", left + right)

    def values(rows):
        return {("no-return", True) if f.field in ("final_sale", "returns_denied") else (f.field, f.value) for f in rows}

    if len(values(left)) != 1 or len(values(right)) != 1:
        return decision("unresolved", "Multiple terms on one side. Check applicability.", left + right)
    if all(f.field == "return_days" for f in left + right):
        def clock(fact):
            text = fact.excerpt.lower()
            return next((kind for kind in ("purchase", "delivery", "receipt", "shipment") if kind in text), None)

        if len({clock(row) for row in left + right}) != 1:
            return decision("unresolved", "The return clocks may have different starting points.", left + right)
    if values(left) != values(right):
        return decision("possible-conflict", "Different return terms for the same listed item identifier.", left + right)
    for field in ("restocking_fee", "refund_time"):
        origin, target = select(a, {field}), select(b, {field})
        if not origin or not target:
            continue
        if len(values(origin)) > 1 or len(values(target)) > 1:
            return decision("unresolved", f"Multiple values for {field}.", origin + target)
        x, y = origin[0].value.lower(), target[0].value.lower()
        if x != y:
            # Avoid comparing a flat fee with a percentage or calendar with business days.
            units = lambda value: re.sub(r"[0-9.]", "", value).strip()
            if units(x) != units(y):
                return decision("unresolved", f"Different units for {field}.", origin + target)
            return decision("possible-conflict", f"Different {field.replace('_', ' ')} for this item.", origin + target)
    return decision("consistent", "The comparable return terms agree for this item identifier.", left + right)
