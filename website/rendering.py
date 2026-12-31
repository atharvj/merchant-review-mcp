"""Render only predeclared, bounded assets. Page code has no network delegate."""

import asyncio
from contextlib import asynccontextmanager
from io import BytesIO
from urllib.parse import urljoin, urlsplit

from PIL import Image, ImageStat
from playwright.async_api import Error as BrowserError

from capture.merchant_capture import inspect_page

from .public import Hints, Stopped, safe

TYPES = {
    "script": ("application/javascript", "text/javascript"),
    "stylesheet": ("text/css",),
    "image": ("image/png", "image/jpeg", "image/webp"),
}
EXT = {"script": (".js", ".mjs"), "stylesheet": (".css",), "image": (".png", ".jpg", ".jpeg", ".webp")}
BASE = "default-src 'none'; base-uri 'none'; form-action 'none'; frame-src 'none'; object-src 'none'; worker-src 'none'; connect-src 'none'; style-src 'self' 'unsafe-inline'; img-src 'self' data:"


def has_contrast(png):
    """Reject solid or nearly empty viewports even when the DOM contains text."""
    with Image.open(BytesIO(png)) as image:
        return ImageStat.Stat(image.convert("L")).stddev[0] >= 4


async def assets(nav, url, body, script):
    host = urlsplit(url).hostname
    records = {}
    hints = Hints(body)
    deadline = asyncio.get_running_loop().time() + 7
    for kind in ["script", "stylesheet", "image"] if script else ["stylesheet", "image"]:
        limit = {"script": 4, "stylesheet": 2, "image": 1}[kind]
        for typ, link in hints.assets:
            if asyncio.get_running_loop().time() > deadline:
                return records
            if typ != kind or not link or not limit:
                continue
            try:
                dest = safe(urljoin(url, link))
            except ValueError:
                continue
            if not dest or dest in records:
                continue
            p = urlsplit(dest)
            if p.hostname != host or not p.path.lower().endswith(EXT[kind]):
                continue
            limit -= 1
            try:
                reply = await asyncio.wait_for(nav.read(dest, True), 4)
            except (Stopped, OSError, ValueError):
                continue
            if reply.status == 200 and reply.mime in TYPES[kind] and len(reply.body) <= 1_000_000:
                records[dest] = (kind, reply)
    return records


@asynccontextmanager
async def isolated(context, url, body, nav, script):
    # Use a new storage partition on every dynamic attempt. No page-derived
    # request may cause an outbound connection, even to an approved host.
    owned = None
    if script:
        owned = await context.browser.new_context(
            viewport={"width": 1280, "height": 900},
            offline=True,
            service_workers="block",
            accept_downloads=False,
        )
        await owned.route("**/*", lambda route: route.abort())
        await owned.route_web_socket("**/*", lambda ws: ws.close())
    page = await (owned or context).new_page()
    page.set_default_timeout(4500)
    first = True
    try:
        files = await assets(nav, url, body, script)
        policy = BASE + ("; script-src 'self' 'unsafe-inline'; sandbox allow-scripts" if script else "")
        original = nav.cache[url].csp
        if original:
            policy += ", " + original

        async def serve(route):
            nonlocal first
            req = route.request
            if req.method == "GET" and req.url == url and first and req.resource_type == "document":
                first = False
                return await route.fulfill(
                    body=body,
                    content_type="text/html; charset=utf-8",
                    headers={"Content-Security-Policy": policy, "X-DNS-Prefetch-Control": "off"},
                )
            if req.method == "GET" and req.url in files and files[req.url][0] == req.resource_type:
                reply = files[req.url][1]
                return await route.fulfill(body=reply.body, content_type=reply.mime)
            await route.abort()

        await page.route("**/*", serve)
        await page.goto(url, wait_until="domcontentloaded", timeout=7000)
        if script:
            # Allow late hydration while keeping the same offline route and deadline.
            previous = None
            for tick in range(12):
                await page.wait_for_timeout(300)
                sample = await page.evaluate(
                    """() => (document.body?.innerText||'').trim().slice(0,5000)"""
                )
                if tick >= 3 and sample == previous and len(sample) >= 120:
                    break
                previous = sample
        else:
            await page.wait_for_load_state("load")
        if page.url != url:
            raise BrowserError("Page left approved origin")
        yield page
    finally:
        if owned:
            await owned.close()
        else:
            await page.close()


@asynccontextmanager
async def rendered(context, visit, body):
    nav = context.public_nav
    url = visit.final_url
    async with isolated(context, url, body, nav, False) as page:
        state, _ = await inspect_page(page, 200)
        if state in ("captcha", "login_required", "access_denied"):
            nav.blocked.add(urlsplit(url).hostname)
        shell = state == "blank" or (
            state == "useful_content"
            and await page.evaluate(
                """() => !!document.querySelector('#root:empty,#app:empty,#__next:empty,[data-reactroot]:empty') ||
                (document.body.innerText.length<350 && document.scripts.length>0)"""
            )
        )
        if state == "useful_content" and not shell and nav.sandboxed and b"<script" in body.lower():
            shell = not has_contrast(await page.screenshot(type="png", timeout=5000))
        if (
            shell
            and nav.sandboxed
            and b"<script" in body.lower()
            and urlsplit(url).hostname not in nav.blocked
        ):
            async with asyncio.timeout(15), isolated(context, url, body, nav, True) as live:
                state, _ = await inspect_page(live, 200)
                nav.dynamic.add(url)
                nav.render_notes.add(
                    "JavaScript rendering attempted offline in a fresh sandbox with preloaded assets."
                )
                if state in ("captcha", "login_required", "access_denied"):
                    nav.blocked.add(urlsplit(url).hostname)
                if state != "blank":
                    yield live
                    return
        yield page
