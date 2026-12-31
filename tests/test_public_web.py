"""Run the live policy, extraction and protocol paths with no outbound connections."""

import asyncio
import base64
import json
import os
import unittest
from hashlib import sha256
from pathlib import Path
from unittest.mock import patch

from httpx2 import ASGITransport, AsyncClient
from mcp import Client
from mcp.server import MCPServer
from pydantic import ValidationError

from investigation.__main__ import summary
from investigation.resources import Limits, browser
from investigation.schema import Run, UrlInput
from pricing.discovery import Discovery, results
from review_api.__main__ import install, settings
from review_api.service import Problem, ReviewService
from website.browser import document
from website.navigation import Navigator, Reply, get_document
from website.public import PublicNavigator, safe

ROOT = "https://tools.example/"
PRODUCT = ROOT + "p/lathe?color=red"
ROBOTS = Reply(200, b"User-agent: *\nDisallow: /protected\n", mime="text/plain")
HTML = b"""<html><head><title>Tools</title><meta property="og:site_name" content="Tools">
<meta property="og:type" content="product"><meta property="product:price:currency" content="USD">
<meta property="product:price:amount" content="25.00"><meta property="product:mpn" content="B2291">
<link rel="canonical" href="/p/lathe"></head><body>
<h1>Red mini lathe</h1><p class="price">$25.00</p>
<p>Brand: Toolsmith</p><p>In stock</p><p>New precision machine for a workshop</p>
<a href="/returns">Returns</a><a href="/reviews">Customer reviews</a>
<a href="/add-to-cart">Buy now</a>
<h2>Product reviews</h2><article data-review><p class="review-text">This tool fits my bench very well.</p></article></body></html>"""
PAGES = {
    ROOT + "robots.txt": ROBOTS,
    PRODUCT: Reply(200, HTML),
    ROOT: Reply(
        200, b"<h1>Tools</h1><p>New machines and woodworking tools for schools, workshops and homes.</p>"
    ),
    ROOT + "returns": Reply(
        200,
        b"<h1>Returns</h1><p>Returns within 30 days in original packaging. Contact the shop for shipping instructions.</p>",
    ),
    ROOT + "reviews": Reply(
        200,
        b'<h1>Customer Reviews</h1><article data-review><p class="review-text">My order never arrived and I have been waiting for a refund.</p></article>',
    ),
}


class Access(unittest.IsolatedAsyncioTestCase):
    def test_original_request_round_trip(self):
        from investigation.schema import Request

        original = json.loads(Path("examples/investigation/request.json").read_bytes())
        self.assertEqual(Request.model_validate(original).model_dump(mode="json"), original)
        for search in (True, False):
            req = UrlInput(url=PRODUCT, search=search).expand()
            self.assertEqual(Request.model_validate_json(req.model_dump_json()), req)

    def test_selectors(self):
        self.assertEqual(UrlInput(url=PRODUCT + "&utm_campaign=ad#sale").url, PRODUCT)
        self.assertEqual(safe("https://TOOLS.EXAMPLE:443/p?v=42"), ROOT + "p?v=42")
        for attack in (
            ROOT + "checkout",
            ROOT + "logout",
            "http://tools.example",
            ROOT + "..",
            ROOT + "a%2Fb",
            "https://127.0.0.1/",
            "https://tools.example:8080/",
            "https://me@tools.example/",
            ROOT + "?api_key=bad",
            PRODUCT + "&color=green",
            ROOT + "?next=https://localhost",
        ):
            with self.assertRaises(ValidationError):
                UrlInput(url=attack)
        self.assertTrue(Navigator(ROOT).refusal(PRODUCT, "product"))

    def test_dns(self):
        for ip in (
            "169.254.169.254",
            "168.63.129.16",
            "127.0.0.1",
            "100.64.0.3",
            "::1",
            "2002:7f00:1::",
            "fd00::1",
            "::ffff:192.168.1.1",
        ):
            with (
                patch(
                    "socket.getaddrinfo",
                    return_value=[(0, 0, 0, 0, (addr, 443)) for addr in ("8.8.8.8", ip)],
                ),
                patch("socket.create_connection") as dial,
            ):
                with self.assertRaises(PermissionError):
                    get_document(ROOT)
                dial.assert_not_called()

    async def test_redirect_policy_and_stop(self):
        def reader(url):
            if url.endswith("robots.txt"):
                return ROBOTS
            return Reply(302, location=ROOT + "p/lathe")

        nav = PublicNavigator(ROOT, PRODUCT, reader=reader)
        for path in (
            "checkout",
            "cart",
            "get?token=x",
            "login",
            "delete",
            "auth",
            "subscribe",
            "add-to-cart",
            "account/orders",
        ):
            self.assertTrue(nav.refusal(ROOT + path, "product"))
        self.assertEqual(nav.refusal(ROOT + "handoff", "checkout"), "handoff-only")
        self.assertFalse(nav.redirect_allowed(ROOT, "https://evil.example/"))
        self.assertTrue(nav.redirect_allowed(ROOT, "https://www.tools.example/"))
        self.assertEqual((await nav.visit("product", ROOT + "protected"))[0].outcome, "robots-disallowed")
        self.assertEqual((await nav.visit("product", PRODUCT))[0].outcome, "redirect-out-of-scope")
        for reply in (
            Reply(429),
            Reply(200, b"<title>Just a moment...</title>"),
            Reply(200, b"No automated access is permitted. You may not use robots to collect data."),
        ):
            nav = PublicNavigator(ROOT, ROOT, reader=lambda url: ROBOTS if "robots.txt" in url else reply)
            _, b = await nav.visit("storefront", ROOT)
            self.assertIsNone(b)
            await nav.visit("reviews", ROOT + "about")
            self.assertEqual(nav.requests, 2)

    async def test_linked_terms(self):
        pages = {
            ROOT + "robots.txt": ROBOTS,
            ROOT: Reply(200, b'<a href="/terms">Terms</a>'),
            ROOT + "terms": Reply(200, b"You must not use automated tools to collect content."),
        }
        nav = PublicNavigator(ROOT, ROOT, reader=pages.__getitem__)
        self.assertEqual((await nav.visit("storefront", ROOT))[0].outcome, "terms-restricted")

    async def test_search_leads_only(self):
        data = {
            "id": 1,
            "result": {
                "content": [
                    {"type": "text", "text": "Title: Tools offer\nURL: " + PRODUCT + "\nHighlights:\n$999"}
                ]
            },
        }
        reply = Reply(200, b"data: " + json.dumps(data).encode() + b"\n\n", mime="text/event-stream")
        self.assertEqual(results(reply), [dict(title="Tools offer", url=PRODUCT)])
        with (
            patch("pricing.discovery._pause_until", 0),
            patch("pricing.discovery.get_document", return_value=Reply(429)) as call,
        ):
            provider = Discovery()
            for _ in range(2):
                with self.assertRaises(LookupError):
                    await provider.search("lathe", [])
            self.assertEqual(call.call_count, 1)


class Rendering(unittest.IsolatedAsyncioTestCase):
    async def test_no_white_evidence(self):
        from website.browser import render

        page = Reply(
            200,
            b'<body style="color:white;background:white"><p>We do not accept returns. Contact our customer service team for details about the return policy.</p></body>',
        )
        nav = PublicNavigator(ROOT, ROOT, reader=lambda url: ROBOTS if url.endswith("robots.txt") else page)
        visit, body = await nav.visit("storefront", ROOT)
        async with browser(Limits(), nav) as ctx:
            images = {}
            data = await render(ctx, visit, body, "storefront", images, {}, 1)
            self.assertEqual(visit.outcome, "blank-viewport")
            self.assertFalse(images)
            self.assertFalse(data.facts)

    async def test_script_only(self):
        pages = {
            ROOT + "robots.txt": ROBOTS,
            ROOT: Reply(
                200,
                b'<div id="app"></div><script src="/boot.js"></script><script src="https://other.example/log.js"></script>',
            ),
            ROOT + "boot.js": Reply(
                200,
                b"""fetch('/send').catch(()=>{});
            document.getElementById('app').innerHTML='<h1>Workshop supplies</h1><p>New machine tool sets and camping supplies on sale today. Find tools for all your upcoming workshop projects.</p>';""",
                mime="text/javascript",
            ),
        }
        seen = []

        def reader(url):
            seen.append(url)
            return pages[url]

        nav = PublicNavigator(ROOT, ROOT, reader=reader)
        visit, body = await nav.visit("storefront", ROOT)
        async with browser(Limits(), nav) as ctx:
            async with document(ctx, visit, body) as page:
                if nav.sandboxed:
                    self.assertIn("Workshop supplies", await page.inner_text("body"))
                    self.assertIn(ROOT, nav.dynamic)
                    self.assertEqual(set(seen), set(pages))
                else:
                    self.assertNotIn("Workshop supplies", await page.inner_text("body"))
                    self.assertFalse(nav.dynamic)
                self.assertTrue((await page.screenshot()).startswith(b"\x89PNG"))
        self.assertLessEqual(set(seen), set(pages))

    async def test_loopback_tools_and_image(self):
        service = ReviewService()
        server = MCPServer("test")
        install(server, service, settings(8010), master=True, public_web=True)
        root = "/v2/investigations"
        payload = {"url": PRODUCT + "&utm_source=news", "search": False}
        with (
            patch.dict(os.environ, {"INVESTIGATION_MODEL": "", "REVIEW_INDEX_URLS": ""}),
            patch("website.public.get_document", side_effect=PAGES.__getitem__) as send,
        ):
            async with (
                Client(server, read_timeout_seconds=60) as c,
                AsyncClient(
                    transport=ASGITransport(app=server.streamable_http_app()),
                    base_url="http://127.0.0.1:8010",
                ) as http,
            ):
                self.assertEqual(
                    (
                        await http.post(root + "/url", json=payload, headers={"Host": "bad.example"})
                    ).status_code,
                    421,
                )
                self.assertEqual(
                    (await http.post(root, json=UrlInput(**payload).expand().model_dump())).status_code, 422
                )
                response = await http.post(root + "/url", json=payload)
                self.assertEqual(response.status_code, 202)
                await asyncio.gather(*service.tasks)
                run = Run.model_validate((await http.get(response.headers["Location"])).json())
                self.assertIsNotNone(run.result, run.error)
                self.assertIn("Red mini lathe", summary(run))
                self.assertEqual(run.result.pricing.products[0].merchant.product.mpn, "B2291")
                self.assertEqual(run.result.pricing.products[0].merchant.currency, "USD")
                self.assertTrue(any(f.field == "return_days" for f in run.result.website.findings))
                self.assertEqual(run.result.reviews.reviews.written_count, 1)
                self.assertTrue(
                    any(
                        x.kind == "product" and x.status == "out-of-scope"
                        for x in run.result.reviews.records
                    )
                )
                self.assertEqual(set(x.args[0] for x in send.call_args_list), set(PAGES))
                self.assertEqual(send.call_count, len(PAGES))
                response = await c.call_tool("investigate_url", {"request": payload})
                self.assertFalse(response.is_error)
                key = response.structured_content["run_id"]
                await asyncio.gather(*service.tasks)
                data = (await c.call_tool("get_investigation", {"run_id": key})).structured_content
                eid, ref = next(
                    (k, e) for k, e in data["result"]["evidence"].items() if e["specialist"] == "pricing"
                )
                image = (await c.call_tool("get_review_image", dict(run_id=key, evidence_id=eid))).content[
                    0
                ]
                self.assertEqual(sha256(base64.b64decode(image.data)).hexdigest(), ref["sha256"])

    async def test_restricted_unchanged(self):
        service = ReviewService()
        server = MCPServer("test")
        install(server, service, settings(8010), master=True, live=True)
        async with Client(server) as c:
            self.assertNotIn("investigate_url", [t.name for t in (await c.list_tools()).tools])
        with self.assertRaises(Problem) as error:
            service.start_master(UrlInput(url=ROOT).expand())
        self.assertEqual(error.exception.status, 503)
