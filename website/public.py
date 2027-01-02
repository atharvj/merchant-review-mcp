"""Per-run, fail-closed transport for the local URL command. No ambient HTTP client."""

import asyncio
import re
from collections import defaultdict
from html.parser import HTMLParser
from time import monotonic
from urllib.parse import urljoin, urlsplit

from protego import Protego

from .navigation import MAX_BODY, UNSAFE, Navigator, Stopped, get_document
from .urls import canonical, site

# Default exclusions for platforms with separate access programs. Additional
# site-specific restrictions can be applied by the local operator.
EXCLUDED = (
    "sparkfun.com",
    "transistor.fm",
    "baratza.com",
    "darntough.com",
    "capterra.com",
    "patagonia.com",
    "fellowproducts.com",
    "microcenter.com",
    "bestbuy.com",
    "target.com",
    "newegg.com",
    "bbb.org",
    "sitejabber.com",
    "reviews.io",
    "glassdoor.com",
    "quora.com",
    "x.com",
    "youtube.com",
    "yelp.com",
    "trustpilot.com",
    "tripadvisor.com",
    "google.com",
    "amazon.com",
    "facebook.com",
    "instagram.com",
    "linkedin.com",
    "ebay.com",
    "walmart.com",
    "reddit.com",
    "tiktok.com",
    "kingarthurbaking.com",
    "american-giant.com",
    "deathwishcoffee.com",
    "allbirds.com",
    "tombihn.com",
    "pinterest.com",
    "g2.com",
    "indeed.com",
    "apple.com",
    "etsy.com",
    "localhost",
    "local",
    "internal",
    "home.arpa",
    "onion",
    "localdomain",
    "test",
    "invalid",
)
ACTION = re.compile(
    r"(?:^|[/_.-])(?:admin|account|accounts|auth|api|wp-admin|wp-json|graphql|cgi-bin|"
    r"checkout|payment|pay|buy|purchase|continue|orders?|track|subscribe|unsubscribe|register|signup|"
    r"add|apply|modify|update|post|edit|create|remove|delete|destroy|save|send|email|"
    r"reset|activate|redeem|claim|accept|reject|wishlist|reserve|book-now|download|upload|"
    r"callback|redirect|click|out|go|webhook|cancel|vote|follow|unfollow|join|invite|verify|sendmail)(?:$|[/_.-])",
    re.I,
)
TERMS = re.compile(
    r"(?:terms[-_ /]*(?:of[-_ /]*)?(?:use|service|conditions)|/terms/?$|/policies/terms-of-service)", re.I
)
DENIAL = re.compile(
    r"(?:not to|prohibit|forbid|not (?:use|permitted|allowed)|may not|shall not|must not|without .{0,40}permission|agree not|unauthorized|do not).{0,270}\b(?:spiders?|robots?|scrap(?:e|er|ing)s?|crawl(?:ing|ers?)?|automated (?:access|means|tools?|systems?|agents?|process|methods?)|data mining)\b"
    r"|\b(?:spiders?|robots?|scrap(?:e|er|ing)s?|crawl(?:ing|ers?)?|automated access|data mining)\b.{0,175}(?:prohibited|forbidden|not permitted|without .{0,40}(?:consent|permission)|not allowed)",
    re.I,
)
CHALLENGE = re.compile(
    r"<title[^>]*>\s*(?:just a moment|attention required|access denied|verify you|captcha|robot check)|(?:please verify you are human|complete the security check|slide to verify)",
    re.I,
)


def safe(value):
    try:
        return canonical(value)
    except (ValueError, TypeError):
        return None


def denied(url):
    host = urlsplit(url).hostname
    if any(host == d or host.endswith("." + d) for d in EXCLUDED):
        return "platform-restricted"
    path = urlsplit(url).path
    if UNSAFE.search(path) or ACTION.search(path):
        return "unsafe-action"


class Hints(HTMLParser):
    def __init__(self, body):
        super().__init__()
        self.terms = None
        self.assets = []
        self.text = []
        self.hidden = 0
        self.feed(body.decode("utf-8", "replace"))

    def handle_starttag(self, tag, attrs):
        row = dict(attrs)
        if tag in ("script", "style"):
            self.hidden += 1
        link = row.get("href") or ""
        if tag == "a" and not self.terms and TERMS.search(link):
            self.terms = link
        kind = {"script": "script", "img": "image"}.get(tag)
        if tag == "link" and (row.get("rel") or "").lower() == "stylesheet":
            kind = "stylesheet"
        if kind and len(self.assets) < 180:
            self.assets.append((kind, link if tag == "link" else row.get("src") or ""))

    def handle_endtag(self, tag):
        if tag in ("script", "style"):
            self.hidden = max(0, self.hidden - 1)

    def handle_data(self, data):
        if not self.hidden:
            self.text.append(data)

    def forbids(self):
        content = " ".join(" ".join(self.text).split())
        return bool(
            DENIAL.search(content)
            or re.search(
                r"\b(?:data mining|spiders?, robots?|automated collection|scrape or crawl|screen scraping)\b",
                content,
                re.I,
            )
        )


class PublicNavigator(Navigator):
    public = True
    normalize = staticmethod(safe)

    def __init__(self, root, entry, *, search=True, reader=None):
        super().__init__(root)
        self.reader = reader or get_document
        self.entry = entry
        self.search = search
        self.primary = site(root)
        self.locks = defaultdict(asyncio.Lock)
        self.next = defaultdict(float)
        self.policies = {}
        self.terms_checked = set()
        self.cache = {}
        self.cache_hits = 0
        self.attempts = 0
        self.requests = 0
        self.bytes = 0
        self.assets = 0
        self.reasons = {}
        self.product_urls = []
        self.name = None
        self.review_links = []
        self.render_notes = set()
        self.dynamic = set()
        self.sandboxed = False

    def refusal(self, url, purpose):
        if not url or safe(url) != url:
            return "unsafe-link"
        host = urlsplit(url).hostname
        if host in self.blocked:
            return self.reasons.get(host, "host-stopped")
        if why := denied(url):
            return why
        if purpose not in ("reviews", "product", "checkout") and site(url) != self.primary:
            return "outside-storefront"
        if purpose == "checkout":
            return "external-handoff-only" if site(url) != self.primary else "handoff-only"

    def redirect_allowed(self, old, new):
        return site(old) == site(new) and not (
            urlsplit(old).query and urlsplit(old).query != urlsplit(new).query
        )

    def stop(self, host, reason):
        self.blocked.add(host)
        self.reasons[host] = reason
        raise Stopped(reason)

    async def raw(self, url, delay=1):
        host = urlsplit(url).hostname
        if self.requests >= 60 or self.bytes >= 20_000_000:
            raise Stopped("request-budget")
        pause = self.next[host] - monotonic()
        if pause > 0:
            await asyncio.sleep(pause)
        if self.requests >= 60:
            raise Stopped("request-budget")
        self.requests += 1
        self.next[host] = monotonic() + delay
        reply = await asyncio.wait_for(asyncio.to_thread(self.reader, url), 9)
        self.bytes += len(reply.body)
        if reply.status in (401, 403, 429, 451):
            self.blocked.add(host)
            self.reasons[host] = "rate-limited" if reply.status == 429 else "access-denied"
        if len(reply.body) > MAX_BODY:
            raise Stopped("response-too-large")
        return reply

    async def rules(self, host):
        if host not in self.policies:
            if len(self.policies) >= 12:
                raise Stopped("host-budget")
            url = f"https://{host}/robots.txt"
            reply = await self.raw(url)
            # Some sites canonicalize only the trailing slash. Never follow
            # a cross-origin redirect or treat a broken redirect as permission.
            if reply.status in (301,302,307,308) and reply.location in ("/robots.txt/",url+"/"):
                reply = await self.raw(url+"/")
                if reply.status != 200:
                    self.stop(host, "robots-unavailable")
            if reply.status in (404, 410):
                parser = Protego.parse("")
            elif reply.status == 200 and reply.mime == "text/plain" and len(reply.body) <= 512000:
                parser = Protego.parse(reply.body.decode("utf-8-sig", "replace"))
            else:
                self.stop(host, "robots-unavailable")
            delay = max(1, parser.crawl_delay("WebsiteReview") or 0)
            rate = parser.request_rate("WebsiteReview")
            if rate:
                delay = max(delay, rate.seconds / max(1, rate.requests))
            if delay > 10 or parser.visit_time("WebsiteReview"):
                self.stop(host, "schedule-restricted")
            self.next[host] = max(self.next[host], monotonic() + delay)
            self.policies[host] = (parser, delay)
        return self.policies[host]

    async def fetch(self, url):
        return await self.read(url, False)

    async def read(self, url, asset):
        if not url or safe(url) != url or denied(url):
            raise Stopped("unsafe-link")
        host = urlsplit(url).hostname
        async with self.locks[host]:
            if host in self.blocked:
                raise Stopped(self.reasons.get(host, "host-stopped"))
            if url in self.cache:
                self.cache_hits += 1
                return self.cache[url]
            if not asset and self.attempts >= 25:
                raise Stopped("document-budget")
            rules, delay = await self.rules(host)
            if not rules.can_fetch(url, "WebsiteReview"):
                raise Stopped("robots-disallowed")
            if asset:
                if self.assets >= 16:
                    raise Stopped("asset-budget")
                self.assets += 1
            else:
                self.attempts += 1
            reply = await self.raw(url, delay)
            if not asset and reply.status == 202:
                self.stop(host, "pending-or-challenge")
            if asset and reply.mime == "text/html":
                # An HTML asset response must never become a document from cache.
                raise Stopped("unsupported-asset")
            if reply.status == 200 and reply.mime == "text/html":
                if CHALLENGE.search(reply.body[:60000].decode("utf-8", "ignore")):
                    self.stop(host, "captcha")
                if not asset:
                    hints = Hints(reply.body)
                    if hints.forbids():
                        self.stop(host, "terms-restricted")
                    if host not in self.terms_checked and hints.terms:
                        target = safe(urljoin(url, hints.terms))
                        if not target or denied(target) or urlsplit(target).hostname != host:
                            self.stop(host, "terms-out-of-scope")
                        if target != url:
                            if not rules.can_fetch(target, "WebsiteReview"):
                                self.stop(host, "terms-unavailable")
                            if self.attempts >= 25:
                                self.stop(host, "document-budget")
                            self.attempts += 1
                            terms = await self.raw(target, delay)
                            if terms.status == 200 and terms.mime == "text/html":
                                if Hints(terms.body).forbids():
                                    self.stop(host, "terms-restricted")
                                if CHALLENGE.search(terms.body.decode("utf-8", "ignore")):
                                    self.stop(host, "captcha")
                                self.cache[target] = terms
                            else:
                                self.stop(host, "terms-unavailable")
                            self.terms_checked.add(host)
            self.cache[url] = reply
            return reply
