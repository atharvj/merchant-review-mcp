"""The only external document transport. Chromium never follows a network redirect."""

import asyncio
import http.client
import ipaddress
import os
import re
import socket
import ssl
import zlib
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urljoin, urlsplit

from pydantic import TypeAdapter, ValidationError

from capture.merchant_capture import allowed_url
from review_api.contract import Model
from website.urls import URL

PUBLIC = "books.toscrape.com"
MAX_BODY = 2_000_000
MAX_REDIRECTS = 3
VALID_URL = TypeAdapter(URL)
UNSAFE = re.compile(
    r"cart|basket|sign[-_]?in|sign[-_]?out|login|logout|password|session|token|oauth|"
    r"add[-_]?to|buy[-_]?now|place[-_]?order|payment[-_]?intent|subscribe$|delete|"
    r"confirm|submit|purchase[-_]?now|complete[-_]?order|/pay$|/cancel$|/order$",
    re.I,
)


def public_url(value):
    """Only expose conservative public paths. Never echo a rejected raw URL."""
    try:
        url = VALID_URL.validate_python(value)
    except ValidationError:
        return None
    parts = urlsplit(url)
    if (
        url != value
        or re.search(r"[a-zA-Z0-9_-]{48,}", parts.path)
        or re.search(r"session|token|secret|password", parts.path, re.I)
    ):
        return None
    return url


class Hop(Model):
    url: URL
    status: int


class Visit(Model):
    purpose: str
    side: str = "storefront"
    link_text: str | None = None
    linked_from: URL | None
    target: URL | None
    hops: list[Hop] = []
    final_url: URL | None = None
    stopped_before: URL | None = None
    outcome: str = "unresolved"
    evidence_ids: list[str] = []


@dataclass(frozen=True)
class Reply:
    status: int
    body: bytes = b""
    location: str | None = None
    mime: str = "text/html"
    csp: str | None = None
    retry_after: str | None = None


def decoded_body(response):
    """Cap both wire and expanded size, including servers that ignore identity."""
    data = response.read(MAX_BODY + 1)
    encoding = (response.getheader("Content-Encoding") or "identity").strip().lower()
    if len(data) > MAX_BODY or encoding == "identity":
        return data
    if encoding not in ("gzip", "deflate"):
        raise ValueError("Unsupported content encoding")
    try:
        codec = zlib.decompressobj(31 if encoding == "gzip" else 15)
        expanded = codec.decompress(data, MAX_BODY + 1)
    except zlib.error:
        raise ValueError("Invalid compressed response") from None
    if len(expanded) <= MAX_BODY and (not codec.eof or codec.unused_data):
        raise ValueError("Incomplete or concatenated response")
    return expanded


def get_document(url, *, search_body=None, tavily_key=None, accept="text/html"):
    """Pin the approved address for TCP while verifying TLS against the DNS name."""
    parts = urlsplit(url)
    host = parts.hostname
    answers = socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)
    addresses = [ipaddress.ip_address(row[4][0]) for row in answers]
    if not addresses or any(
        not ip.is_global
        or ip.is_multicast
        or ip.is_reserved
        or str(ip) == "168.63.129.16"
        or (ip.version == 6 and ip not in ipaddress.ip_network("2000::/3"))
        or (ip.version == 6 and (ip.ipv4_mapped or ip.sixtofour or ip.teredo))
        for ip in addresses
    ):
        raise PermissionError("non-public address")
    context = ssl.create_default_context()
    if not context.get_ca_certs() and Path("/etc/ssl/cert.pem").is_file():
        context.load_verify_locations("/etc/ssl/cert.pem")
    conn = http.client.HTTPSConnection(host, context=context, timeout=6)
    try:
        # Avoid a second hostname lookup, ambient proxies, cookies and auth headers.
        address = str(next((a for a in addresses if a.version == 4), addresses[0]))
        conn.sock = context.wrap_socket(
            socket.create_connection((address, 443), timeout=6), server_hostname=host
        )
        if host == "serpapi.com":
            conn.sock.settimeout(12)
        path = parts.path or "/"
        if parts.query:
            path += "?" + parts.query
        headers = {"Accept": accept, "User-Agent": "WebsiteReview/1.0"}
        if search_body is not None:
            if url not in ("https://api.tavily.com/search", "https://mcp.exa.ai/mcp"):
                raise PermissionError("Unexpected search service")
            headers["Content-Type"] = "application/json"
            if host == "api.tavily.com":
                if tavily_key:
                    headers["Authorization"] = f"Bearer {tavily_key}"
                else:
                    headers["X-Tavily-Access-Mode"] = "keyless"
            else:
                headers["Accept"] = "application/json, text/event-stream"
            conn.request("POST", path, body=search_body, headers=headers)
        else:
            conn.request("GET", path, headers=headers)
        response = conn.getresponse()
        data = decoded_body(response) if response.status == 200 else b""
        return Reply(
            response.status,
            data,
            response.getheader("Location"),
            response.headers.get_content_type(),
            response.getheader("Content-Security-Policy"),
            response.getheader("Retry-After"),
        )
    finally:
        conn.close()


class Stopped(Exception):
    """Fixed public outcome code only."""


class Navigator:
    normalize = staticmethod(public_url)
    public = False

    def __init__(self, start, pages=None, *, catalog=None):
        self.catalog = catalog if pages is None else None
        self.start = start
        self.pages = pages
        self.sent = []
        self.blocked = set()
        if pages is not None:
            self.hosts = {urlsplit(url).hostname for url in pages}
            self.approved = set(pages)
        else:
            self.hosts = {PUBLIC} | set(os.getenv("MCP_SCREENSHOT_ALLOWED_HOSTS", "").lower().split(","))
            self.approved = set(os.getenv("WEBSITE_READ_ONLY_URLS", "").split())

    def refusal(self, url, purpose):
        if url and "?" in url:
            return "unsafe-link"
        if not url or not allowed_url(url, self.hosts):
            return "unapproved-host" if url else "unsafe-link"
        parts = urlsplit(url)
        if parts.hostname in self.blocked:
            return "host-stopped"
        if UNSAFE.search(parts.path):
            return "unsafe-action"
        if purpose == "product" and self.catalog and self.catalog(url):
            return None
        if url in self.approved:
            return None
        # Only the approved storefront root and sandbox catalog are implicit.
        if url == self.start and parts.path in ("", "/") and purpose == "storefront":
            return None
        if (
            parts.hostname == PUBLIC
            and purpose == "product"
            and re.fullmatch(r"/catalogue/[a-z0-9_-]+/index\.html", parts.path)
        ):
            return None
        return "read-only-approval-required"

    async def fetch(self, url):
        if self.pages is not None:
            return self.pages[url]
        return await asyncio.wait_for(asyncio.to_thread(get_document, url), 9)

    async def visit(self, purpose, target, linked_from=None):
        url = self.normalize(target)
        visit = Visit(purpose=purpose, linked_from=linked_from, target=url)
        seen = set()
        while True:
            refusal = self.refusal(url, purpose)
            if refusal or url in seen or len(seen) > MAX_REDIRECTS:
                visit.stopped_before = url
                visit.outcome = refusal or ("redirect-loop" if url in seen else "redirect-limit")
                return visit, None
            seen.add(url)
            self.sent.append(url)
            try:
                reply = await self.fetch(url)
            except Stopped as stop:
                visit.outcome = str(stop)
                return visit, None
            except PermissionError:
                visit.outcome = "private-network"
                return visit, None
            except (OSError, http.client.HTTPException, ValueError):
                visit.outcome = "transport-error"
                return visit, None
            visit.hops.append(Hop(url=url, status=reply.status))
            if reply.status in (301, 302, 303, 307, 308):
                try:
                    next_url = self.normalize(urljoin(url, reply.location)) if reply.location else None
                    if self.public and next_url and not self.redirect_allowed(url, next_url):
                        visit.stopped_before = next_url
                        visit.outcome = "redirect-out-of-scope"
                        return visit, None
                    url = next_url
                except ValueError:
                    url = None
                if not url:
                    visit.outcome = "unsafe-redirect"
                    return visit, None
                continue
            visit.final_url = url
            if reply.status in (401, 403, 429):
                visit.outcome = "access-denied"
            elif reply.status != 200:
                visit.outcome = "http-error"
            elif len(reply.body) > MAX_BODY or reply.mime != "text/html":
                visit.outcome = "unsupported-document"
            else:
                visit.outcome = "received"
                return visit, reply.body
            return visit, None
