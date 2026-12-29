import json
import os
import unittest
from decimal import Decimal
from unittest.mock import AsyncMock, patch

import httpx2

from pricing.agent import PriceRequest, investigate
from pricing.compare import Listing, compare
from pricing.fixtures import ROOT, catalog
from pricing.providers import Sources
from pricing.registry import registry
from website.navigation import Navigator, Reply

HOSTS = "larkspur.example,reed.example,birch.example"
RULES = json.dumps({host: ["/products/{slug}"] for host in HOSTS.split(",")})
CONFIG = {"MCP_SCREENSHOT_ALLOWED_HOSTS": HOSTS, "PRICING_CATALOGS": RULES, "WEBSITE_READ_ONLY_URLS": "",
          "WEBSITE_LOCAL_MODEL": ""}


class Permissions(unittest.IsolatedAsyncioTestCase):
    @patch.dict(os.environ, CONFIG)
    async def test_host_and_route_checks_apply_at_every_hop(self):
        rule = registry()
        url = ROOT + "products/h20"
        for target in ("products/checkout", "products/pay", "products/view/delete", "products/reset",
                       "products/add-to-cart", "products/*", "products/%2e%2e", "products/../../foo",
                       "products/123?buy=1", "products/123#buy", "admin/products/h20", "products/h20/edit"):
            self.assertFalse(rule(ROOT + target), target)
        for target in ("https://other.example/products/h20", "https://evil.reed.example/products/h20",
                       ROOT+"products/h20/checkout", ROOT+"products/submit"):
            nav = Navigator(ROOT, catalog=rule)
            with patch("website.navigation.get_document", return_value=Reply(302, location=target)) as get:
                _, body = await nav.visit("product", url)
                self.assertIsNone(body)
                get.assert_called_once_with(url)
        self.assertIsNotNone(Navigator(ROOT).refusal(url, "product"))
        self.assertIsNotNone(Navigator(ROOT, catalog=rule).refusal(url, "checkout"))
        with patch.dict(os.environ, {"MCP_SCREENSHOT_ALLOWED_HOSTS": ""}):
            self.assertEqual(Navigator(ROOT, catalog=rule).refusal(url, "product"), "unapproved-host")

    def test_bad_patterns_fail_closed(self):
        for pattern in ("/*", "/products/.*", "/products/{slug}/edit", "/account/{slug}", "/products/{any}"):
            with patch.dict(os.environ, {"PRICING_CATALOGS": json.dumps({"host.example": [pattern]})}):
                with self.assertRaises(ValueError):
                    registry()

    @patch.dict(os.environ, CONFIG)
    async def test_discover_from_root_with_pending_url_and_two_authorized_sellers(self):
        pages, batches = catalog("h20")
        first, last = "https://reed.example/products/h20", "https://birch.example/products/h20"
        pending = "https://west.example/products/h20"
        pages[first], pages[last] = pages[batches[0][0]], pages[batches[1][0]]
        search = AsyncMock()
        search.search.return_value = [Listing(url=u, source="lead", origin="web-search")
                                      for u in (pending, first, last)]
        with patch("website.navigation.get_document", side_effect=pages.__getitem__) as send:
            report, _ = await investigate(PriceRequest(mode="automatic", merchant_name="Shop", storefront_url=ROOT),
                                          provider=search)
        self.assertEqual(send.call_count, 4)
        self.assertEqual(report.pending_urls, [pending])
        self.assertEqual(report.funnel.candidates, 3)
        for field in ("authorized", "retrieved", "extracted", "identity_matches", "independent_sellers"):
            self.assertEqual(getattr(report.funnel, field), 2, field)
        self.assertEqual(report.products[0].metrics.median, 100)


class Providers(unittest.IsolatedAsyncioTestCase):
    async def test_credential_scope_and_budget(self):
        client = httpx2.AsyncClient
        sent = []

        def handler(request):
            sent.append(request)
            return httpx2.Response(200, json={"results": []})

        with patch("pricing.providers.httpx2.AsyncClient", side_effect=lambda **kw: client(
                transport=httpx2.MockTransport(handler), **kw)), patch.dict(os.environ, {
                    "TAVILY_API_KEY": "test-only", "PRICING_SEARCH": "tavily-free"}):
            provider = Sources(None, {}, {})
            await provider.search("thing")
            self.assertEqual(sent[-1].headers["Authorization"], "Bearer test-only")
            self.assertNotIn("test-only", str(provider.calls))
            await provider.query("www.cheapshark.com", "/api/1.0/stores", {})
            self.assertNotIn("Authorization", sent[-1].headers)
            with self.assertRaises(ValueError):
                await provider.query("other.example", "/search", {}, post=True)
            with patch.dict(os.environ, {"PRICING_SEARCH": ""}):
                for _ in range(4):
                    await provider.search("thing")
                self.assertEqual(sent[-1].headers["X-Tavily-Access-Mode"], "keyless")
                self.assertNotIn("Authorization", sent[-1].headers)
                with self.assertRaisesRegex(LookupError, "search-budget"):
                    await provider.search("thing")

    async def test_api_sample_is_separate_and_requires_same_product(self):
        provider = Sources(None, {}, {})
        provider.stores = {"1": "Steam", "2": "A", "3": "B"}
        rows = [dict(title="Example", storeID=str(i), gameID="20", steamAppID="101", salePrice=price,
                     dealID="testdeal"+str(i)) for i, price in enumerate(("9", "10", "11"), 1)]
        provider.query = AsyncMock(return_value=(rows, httpx2.Response(200, json=rows)))
        provider.api_image = AsyncMock(return_value=None)
        base, offers = await provider.games("https://store.steampowered.com/app/101/")
        result = compare(base, offers, Decimal(25))
        self.assertEqual(result.api_only.median, Decimal("10.5"))
        self.assertIsNone(result.metrics.median)
        self.assertEqual(result.metrics.sellers, 0)
        for change in (dict(provider_id="21"), dict(seller="A Ltd"), dict(currency="CAD"),
                       dict(available=False), dict(response_sha256="0"*64), dict(price=0)):
            altered = offers[1].model_copy(update=change)
            self.assertIsNone(compare(base, [offers[0], altered], Decimal(25)).api_only)
