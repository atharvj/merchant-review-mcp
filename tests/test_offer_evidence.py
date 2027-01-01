import json
import unittest
from datetime import datetime, timezone
from decimal import Decimal

from investigation.resources import Limits, browser
from pricing.compare import compare, provenance, unusable
from pricing.extract import OFFER, structured
from pricing.providers import OPERATOR
from tests.test_price_comparison import listing


class Offers(unittest.IsolatedAsyncioTestCase):
    def test_catalog(self):
        entry = listing(
            "Catalog",
            23,
            url="https://littlebirdelectronics.com.au/products/motor",
            origin="retail-catalog",
            source="api",
            evidence_id=None,
            quoted_at=datetime.now(timezone.utc),
            provider_id="motor",
            response_sha256="a" * 64,
        ).model_copy(update={"seller": OPERATOR})
        self.assertEqual(provenance(entry), "retailer API")
        self.assertIsNone(unusable(entry))
        item = listing("Merchant", 20)
        comp = compare(item, [entry], Decimal(25))
        self.assertEqual(comp.candidates[0].item_delta, -3)
        self.assertIsNone(comp.metrics.median)
        self.assertEqual(compare(entry, [item], Decimal(25)).metrics.sellers, 1)
        for field, value in (
            ("response_sha256", None),
            ("quoted_at", None),
            ("provider_id", "other"),
            ("seller", "Other"),
            ("origin", "cheapshark"),
        ):
            self.assertEqual(unusable(entry.model_copy(update={field: value})), "source-unverified")
        item.available = False
        comp = compare(item, [entry], Decimal(25))
        self.assertEqual(comp.candidates[0].reason, "research-only-merchant-out-of-stock")
        self.assertEqual(comp.metrics.sellers, 0)

    def test_codes_are_not_money(self):
        from pricing.terms import amount

        self.assertIsNone(amount("MPN 2772")[0])

    def test_variant_selector(self):
        selected = "https://store.example/product?id=12"
        raw = [
            json.dumps(
                {
                    "@type": "Product",
                    "offers": [{"url": selected, "price": "42"}, {"url": selected + "0", "price": "17"}],
                }
            )
        ]
        issues = []
        self.assertEqual(structured(raw, issues, selected)["price"], "42")
        self.assertFalse(issues)
        structured(raw, issues, "https://store.example/product")
        self.assertIn("multiple-offers", issues)

    async def test_visible_units(self):
        async with browser(Limits()) as ctx:
            page = await ctx.new_page()
            await page.set_content("""<h1>Motor</h1><table><tr><th>Quantity</th><th>Unit price (US$)</th></tr>
                <tr><td>1</td><td>19.95</td></tr><tr><td>10</td><td>9.95</td></tr></table>
                <ul><li role=option aria-selected=true>In stock</li><li role=option>Sold out</li></ul>""")
            data = await page.evaluate(OFFER)
            self.assertEqual(data["price"], "USD 19.95")
            self.assertTrue(data["tierVisible"] and data["together"])
            self.assertNotIn("Sold out", data["text"])
            await page.set_content(
                "<h1>Items</h1>" + 2 * '<div class="product-card"><p class="price">$35</p></div>'
            )
            self.assertTrue((await page.evaluate(OFFER))["category"])

    async def test_retailer_product(self):
        from hashlib import sha256
        from unittest.mock import AsyncMock

        from pricing.providers import Payload, Sources

        url = "https://littlebirdelectronics.com.au/products/motor"
        variant = dict(
            title="Default", mpn="X23", sku="AK-23", in_stock=True, price="9.9", price_currency="AUD"
        )
        data = {
            "product": dict(
                title="Motor",
                handle="motor",
                vendor="Parts",
                url="/products/motor",
                in_stock=True,
                variants=[variant],
            )
        }
        payload = Payload(
            "https://littlebirdelectronics.com.au/public-api/v1/products/motor", json.dumps(data).encode()
        )
        provider = Sources(None, {}, {})
        provider.query = AsyncMock(return_value=(data, payload))
        item = await provider.product(url)
        self.assertEqual(item.response_sha256, sha256(payload.content).hexdigest())
        self.assertEqual(item.product.mpn, "X23")
        self.assertEqual(provenance(item), "retailer API")
        self.assertIsNone(item.evidence_id)
        variant["barcode"] = "internal-code"
        uncertain = await provider.product(url)
        self.assertEqual(uncertain.product.gtin, "")
        self.assertIn("unverified-barcode", uncertain.metadata_fields)
        result = compare(listing("Merchant", 30, currency="AUD"), [uncertain], Decimal(25))
        self.assertEqual(result.candidates[0].reason, "unverified-barcode")
        data["product"]["variants"].append(variant)
        with self.assertRaises(LookupError):
            await provider.product(url)
        with self.assertRaises(ValueError):
            await provider.product(url + "?variant=1")
