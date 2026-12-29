"""Operator-only catalog rules. A search result can never register itself."""

import json
import os
import re
from urllib.parse import urlsplit

from website.navigation import UNSAFE, public_url

# Each pattern consumes exactly one product identifier, never arbitrary descendants.
ROUTES = {"products", "product", "books", "catalog", "catalogue", "item", "p", "listing", "shop", "dp"}
FIELDS = {"{slug}": r"[a-z0-9]+(?:[-_][a-z0-9]+)*", "{id}": r"[0-9]{1,18}", "{isbn}": r"97[89]\d{10}"}
ACTION = re.compile(r"(?:^|[/_-])(?:add|remove|update|change|edit|create|save|send|buy|pay|order|"
                    r"checkout|subscribe|reset|register|reserve|wishlist|redeem|activate|post|download|"
                    r"payment|logout|login|apply|cancel|return|submit|accept|reject)(?:$|[/_-])", re.I)


def registry():
    try:
        config = json.loads(os.getenv("PRICING_CATALOGS", "{}"))
        if not isinstance(config, dict) or len(config) > 40:
            raise ValueError
        rules = {}
        for host, paths in config.items():
            if (not public_url(f"https://{host}/") or "/" in host or not isinstance(paths, list)
                    or not 1 <= len(paths) <= 10):
                raise ValueError
            patterns = []
            for path in paths:
                prefix, route, field = path.split("/")
                if prefix or route not in ROUTES or field not in FIELDS:
                    raise ValueError
                patterns.append(re.compile(f"/{route}/" + FIELDS[field]))
            rules[host] = patterns
    except (ValueError, TypeError, AttributeError) as exc:
        raise ValueError("Invalid PRICING_CATALOGS configuration") from exc

    def approved(url):
        if not public_url(url):
            return False
        parts = urlsplit(url)
        if UNSAFE.search(parts.path) or ACTION.search(parts.path):
            return False
        return any(rule.fullmatch(parts.path) for rule in rules.get(parts.hostname, ()))

    return approved
