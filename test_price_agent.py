"""No provider keys or external websites needed."""

import json
import os
import unittest
from decimal import Decimal
from unittest.mock import AsyncMock, patch

from pydantic import ValidationError

from pricing.agent import PriceRequest, PriceReport, investigate, provider_issue, synthetic
from pricing.compare import Listing
from pricing.extract import parse
from pricing.fixtures import ITEM, ROOT, catalog
from pricing.providers import product_link


class Extraction(unittest.TestCase):
    def test_metadata_is_not_visible_proof(self):
        meta = {"@type": "Product", "brand": {"name": "One"}, "model": "W9",
                "offers": {"price": "24", "priceCurrency": "USD", "availability": "OutOfStock"}}
        data = dict(title="Chair", text="Model: W3\nIn stock", price="USD 40", json=[json.dumps(meta)])
        offer = parse(data, ITEM, "manual-url")
        self.assertEqual(offer.product.brand, "One")
        self.assertEqual(offer.price, Decimal(40))
        self.assertTrue({"price-disagreement", "stock-disagreement", "model-disagreement"} <= set(offer.issues))
        data["price"] = ""
        self.assertIsNone(parse(data, ITEM, "manual-url").price)

    def test_currency_is_never_guessed_from_dollar(self):
        data = dict(title="Goods", text="In stock", price="$45", json=[])
        self.assertFalse(parse(data, ITEM, "test").currency)

    def test_no_fixture_in_live_requests(self):
        for change in ({"mode": "automatic"}, {"product_urls": [ITEM]}, {"merchant_name": "Other"}):
            with self.assertRaises(ValidationError):
                PriceRequest.model_validate(synthetic("h20").model_dump() | change)

    def test_numbered_model_from_title(self):
        data = dict(title="Pilot tablet Model T4.2", text="In stock", price="USD 40", json=[])
        self.assertEqual(parse(data, ITEM, "test").product.model, "T4.2")

    def test_provider_error_redaction(self):
        self.assertEqual(provider_issue(LookupError("provider-http-429")), "provider-http-429")
        self.assertEqual(provider_issue(LookupError("provider-http-403 sensitive")), "provider-unavailable")

    def test_filter_information_pages(self):
        self.assertFalse(product_link(ROOT+"spec.pdf", "Buy"))
        self.assertFalse(product_link(ROOT+"documentation/widget", "Documentation"))
        self.assertTrue(product_link(ITEM, "Speaker"))


class BrowserTests(unittest.IsolatedAsyncioTestCase):
    async def test_manual_and_automatic_modes_use_source_pages(self):
        site, batches = catalog("h20")
        targets = batches[0] + batches[1]
        for mode in ("manual", "automatic"):
            with self.subTest(mode=mode):
                request = PriceRequest(mode=mode, merchant_name="Example", storefront_url=ROOT, product_urls=[ITEM],
                                       competitor_urls=targets if mode == "manual" else [])
                mock = AsyncMock()
                mock.search.side_effect = [[Listing(url=u, source="lead", origin="test", price=Decimal("1"))
                                            for u in batch] for batch in batches]
                config = {"WEBSITE_READ_ONLY_URLS": " ".join(site), "WEBSITE_LOCAL_MODEL": "",
                          "MCP_SCREENSHOT_ALLOWED_HOSTS": "larkspur.example,shop0.example,shop1.example,shop2.example"}
                with patch.dict(os.environ, config), patch("pricing.agent.catalog") as replay, \
                        patch("website.navigation.get_document", side_effect=site.__getitem__):
                    report, images = await investigate(request, provider=mock)
                replay.assert_not_called()
                self.assertEqual(mock.search.await_count, 2 if mode == "automatic" else 0)
                self.assertEqual(report.products[0].metrics.median, Decimal("100"))
                self.assertEqual(report.products[0].metrics.deviation_percent, Decimal("-36"))
                self.assertEqual(len(images), 4)
                self.assertEqual(report.products[0].browser_verified_candidates, 3)
                for field, value in (("merchant", "price"), ("metrics", "median")):
                    altered = report.model_dump()
                    altered["products"][0][field][value] = Decimal("11")
                    with self.assertRaises(ValidationError):
                        PriceReport.model_validate(altered)
                broken = report.model_dump()
                broken["products"][0]["merchant"]["evidence_id"] = "missing"
                with self.assertRaises(ValidationError):
                    PriceReport.model_validate(broken)

    async def test_banned_destinations_not_sent(self):
        request = PriceRequest(mode="manual", merchant_name="Example", storefront_url=ROOT,
                               product_urls=[ITEM], competitor_urls=["https://other.example/cart"])
        with patch.dict(os.environ, {"MCP_SCREENSHOT_ALLOWED_HOSTS": "", "WEBSITE_READ_ONLY_URLS": ""}), \
                patch("website.navigation.get_document") as send:
            report, _ = await investigate(request)
        send.assert_not_called()
        self.assertEqual(report.products[0].metrics.sellers, 0)
        self.assertFalse(report.products[0].metrics.median)
