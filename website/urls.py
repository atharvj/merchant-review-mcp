"""Public evidence URLs. Only non-secret, inert product selectors survive."""

import re
from typing import Annotated
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from pydantic import AfterValidator, Field

from review_api.contract import Evidence as LegacyEvidence

HOST = r"(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}"
PATH = r"(?:/[A-Za-z0-9_~-]+(?:\.[A-Za-z0-9_~-]+)*)*/?"
SELECTOR = r"(?:variant|variant_id|sku|id|pid|product_id|product|item|isbn|model|style|size|size_id|color|colour|color_id|capacity|option|currency|lang|locale|v)"
PAIR = r"[A-Za-z_]+=[A-Za-z0-9._~+-]{1,64}"
PATTERN = r"^https://" + HOST + PATH + r"(?:\?" + PAIR + "(?:&" + PAIR + r"){0,7})?$"
TRACK = re.compile(r"(?:utm_[a-z0-9_]+|gclid|fbclid|msclkid|srsltid|mc_cid|mc_eid|src|ref_src)", re.I)


def canonical(value):
    if not isinstance(value, str) or len(value) > 2048 or re.search(r"[\x00-\x20\\\x7f]", value):
        raise ValueError("Invalid URL")
    p = urlsplit(value)
    if (
        p.scheme != "https"
        or not p.hostname
        or p.netloc.lower() not in (p.hostname, p.hostname + ":443")
        or len(p.hostname) > 253
        or not re.fullmatch(HOST, p.hostname)
    ):
        raise ValueError("Use a public HTTPS domain without credentials")
    if not re.fullmatch(PATH, p.path) or re.search(
        r"session|token|secret|password|[a-zA-Z0-9_]{48}", p.path, re.I
    ):
        raise ValueError("Unsupported path")
    query = []
    seen = set()
    for key, val in parse_qsl(p.query, keep_blank_values=True, strict_parsing=True, max_num_fields=24):
        if TRACK.fullmatch(key):
            continue
        if (
            key.lower() in seen
            or not re.fullmatch(SELECTOR, key, re.I)
            or not re.fullmatch(r"[A-Za-z0-9._~ -]{1,64}", val)
        ):
            raise ValueError("Unsupported or repeated product selector")
        seen.add(key.lower())
        query.append((key, val))
    if len(query) > 8:
        raise ValueError("Too many selectors")
    return urlunsplit(("https", p.hostname, p.path or "/", urlencode(query), ""))


def checked(value):
    if canonical(value) != value and not re.fullmatch("https://" + HOST, value):
        raise ValueError("Use a normalized product URL")
    return value


# Use JSON Schema compatible syntax for public response types.
URL = Annotated[str, Field(max_length=2048, pattern=PATTERN), AfterValidator(checked)]


class Evidence(LegacyEvidence):
    source_url: URL
    final_url: URL | None


def site(url):
    return urlsplit(url).hostname.removeprefix("www.")
