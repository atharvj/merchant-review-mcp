import json
import unittest
from decimal import Decimal

from pricing.extract import parse
from pricing.terms import amount, financing


def offer(title="Test", text="In stock", price="USD 40", **metadata):
    data = dict(title=title, text=text, price=price,
                json=[json.dumps({"@type": "Product", **metadata})])
    return parse(data, "https://merchant.example/item", "test")


class Terms(unittest.TestCase):
    def test_negative_precedes_positive(self):
        for words in ["Not in stock", "Back-ordered", "Temporarily unavailable", "Discontinued"]:
            listing = offer(text=words, offers={"availability": "https://schema.org/InStock"})
            self.assertFalse(listing.available)
            self.assertIn("stock-disagreement", listing.issues)
        self.assertIsNone(offer(text="Check local availability").available)

    def test_counts_and_mixed_measures(self):
        for phrase in ["Pack of 2", "Set of two", "Twin pack", "2-pack", "2 x 500 mL"]:
            self.assertIn("quantity-disagreement", offer(title=phrase, numberOfItems=1).issues)
        self.assertEqual(offer(title="3 count").product.pack, "3")
        self.assertEqual(offer(title="Case of 12").product.pack, "12")
        self.assertEqual(offer(title="2 x 500 mL").product.size, "500ml")

    def test_payments_and_context(self):
        self.assertTrue(financing("Pay in 4 equal payments. Price shown per payment."))
        self.assertFalse(financing("Full price shown. Financing available."))
        self.assertTrue(financing("Financing available. Price shown per payment."))
        self.assertFalse(offer(text="Subscribe to our newsletter for updates.").restrictions)
        self.assertIn("subscription", offer(text="Subscribe & save").restrictions)

    def test_product_subscription_survives_newsletter_text(self):
        quote = offer(text="Subscription required. Subscribe to our newsletter for updates.")
        self.assertIn("subscription", quote.restrictions)

    def test_money_and_disagreements(self):
        for token in ("EUR 1,239.90", "1.239,90 EUR", "€1\u202f239,90"):
            self.assertEqual(amount(token), (Decimal("1239.90"), "EUR"))
        for token in ("USD 1,239", "USD 10 CAD", "USD €10", "12,3,400", "$40/month"):
            self.assertIsNone(amount(token)[0])
        self.assertIn("currency-disagreement", offer(price="$40", offers={"priceCurrency":"EUR"}).issues)
