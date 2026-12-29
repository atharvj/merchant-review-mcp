"""Conservative, shared identity rules. A seller's stock code is local to its catalog."""

import re
import unicodedata
from typing import Literal

from review_api.contract import Model


def normalize(value):
    return " ".join(re.findall(r"\w+", unicodedata.normalize("NFKC", str(value)).casefold()))


def code(value):
    # Preserve significant punctuation and decimal points (size 1.5 vs 15).
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", str(value)).casefold())


def gtin(value):
    digits = re.sub(r"[- ]", "", value)
    if not digits.isascii() or not digits.isdigit() or len(digits) not in (8, 12, 13, 14):
        return None
    if sum(int(n) * (1 if i % 2 == 0 else 3) for i, n in enumerate(reversed(digits))) % 10:
        return None
    return digits.zfill(14) if int(digits) else None


class Identity(Model):
    name: str = ""
    brand: str = ""
    manufacturer: str = ""
    model: str = ""
    gtin: str = ""
    mpn: str = ""
    sku: str = ""
    condition: str = ""
    size: str = ""
    capacity: str = ""
    color: str = ""
    generation: str = ""
    pack: str = ""
    region: str = ""
    bundle: str = ""
    kind: str = ""
    variant: str = ""


class Match(Model):
    status: Literal["accepted", "rejected", "uncertain"]
    reason: str


VARIANTS = ("condition", "generation", "size", "capacity", "color", "pack", "region",
            "kind", "bundle", "variant")


def match(left: Identity, right: Identity, *, linked=False) -> Match:
    """Check contradictions before positive signals, even for a shared barcode."""
    missing = []
    for key in ("brand", "manufacturer", "model", "mpn", *VARIANTS):
        a, b = getattr(left, key), getattr(right, key)
        if a and b and code(a) != code(b):
            return Match(status="rejected", reason=f"different-{key}")
        if key in VARIANTS and bool(a) != bool(b):
            missing.append(key)
    a, b = gtin(left.gtin), gtin(right.gtin)
    if a and b and a != b:
        return Match(status="rejected", reason="different-gtin")
    if (left.gtin and not a) or (right.gtin and not b):
        return Match(status="uncertain", reason="invalid-gtin")
    if right.kind and not left.kind and any(word in right.kind.lower() for word in (
        "case for", "cover for", "replacement for", "accessory for"
    )):
        return Match(status="rejected", reason="accessory")
    if missing:
        return Match(status="uncertain", reason="missing-" + missing[0])
    if a and a == b:
        return Match(status="accepted", reason="matching-gtin")
    if left.brand and right.brand:
        if left.mpn and right.mpn:
            return Match(status="accepted", reason="matching-brand-mpn")
        if left.model and right.model:
            return Match(status="accepted", reason="matching-brand-model")
    # A linked purchase page can corroborate an item by explicit model and variant.
    # Cross-store price comparisons always require stronger independent signals.
    if linked and left.model and right.model and any(getattr(left, key) for key in ("color", "capacity", "size")):
        return Match(status="accepted", reason="linked-model-variant")
    if left.brand and right.brand and left.name and normalize(left.name) == normalize(right.name):
        if len(normalize(left.name).split()) >= 3 and sum(bool(getattr(left, k)) for k in (
            "size", "capacity", "color", "generation", "variant"
        )) >= 2:
            return Match(status="accepted", reason="matching-brand-name-variants")
    return Match(status="uncertain", reason="insufficient-identity")
