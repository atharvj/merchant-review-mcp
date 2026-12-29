"""One bounded browser per run, one lane per specialist, no cross-run cache."""

import asyncio
import os
from collections import defaultdict
from contextlib import asynccontextmanager

from playwright.async_api import async_playwright

from capture.merchant_capture import PROJECT_DIR
from website.navigation import Navigator


class Limits:
    def __init__(self):
        self.slots = {k: asyncio.Semaphore(1) for k in ("website", "pricing", "reviews")}
        self.browsers = asyncio.Semaphore(3)


class Session(Navigator):
    """Navigator still checks every target and redirect before consulting the cache."""

    def __init__(self, root, pages):
        super().__init__(root, pages)
        self.cache = {}
        self.locks = defaultdict(asyncio.Lock)
        self.attempts = 0

    async def fetch(self, url):
        async with self.locks[url]:
            if url not in self.cache:
                if self.attempts >= 32:
                    raise OSError("Document budget")
                self.attempts += 1
                self.cache[url] = await super().fetch(url)
            return self.cache[url]


@asynccontextmanager
async def driver():
    # Never cancel Playwright between process creation and ownership of its transport.
    boot = asyncio.create_task(async_playwright().start())
    try:
        pw = await asyncio.shield(boot)
    except asyncio.CancelledError:
        pw = await boot
        await pw.stop()
        raise
    try:
        yield pw
    finally:
        await pw.stop()


@asynccontextmanager
async def browser(limits):
    os.environ.setdefault("PLAYWRIGHT_BROWSERS_PATH", str(PROJECT_DIR / ".playwright-browsers"))
    async with limits.browsers, driver() as pw:
        b = await pw.chromium.launch(timeout=15000)
        try:
            ctx = await b.new_context(
                viewport={"width": 1280, "height": 900},
                offline=True,
                java_script_enabled=False,
                service_workers="block",
                accept_downloads=False,
            )
            await ctx.route("**/*", lambda r: r.abort())
            await ctx.route_web_socket("**/*", lambda s: s.close())
            yield ctx
        finally:
            await b.close()
