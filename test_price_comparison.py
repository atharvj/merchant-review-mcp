import unittest
from decimal import Decimal as D

from pricing.compare import Listing, compare
from product_identity import Identity, match, gtin


def listing(seller, amount, **attrs):
    item = Identity(name="Demo 100", model="100", brand="Demo", color="blue", condition="new")
    return Listing(seller=seller, url=f"https://{seller.lower()}.example/item", source="browser",
                   evidence_id=seller.lower(), product=item, currency="EUR", price=amount, available=True
                   ).model_copy(update=attrs)


class PriceRules(unittest.TestCase):
    def test_identity(self):
        a = Identity(gtin="036000291452", model="X1", brand="Demo", color="red", sku="123")
        self.assertEqual(gtin(a.gtin), gtin("0036000291452"))
        for field, different in (("color", "blue"), ("model", "X2"), ("gtin", "4006381333931")):
            self.assertEqual(match(a, a.model_copy(update={field: different})).status, "rejected")
        self.assertEqual(match(Identity(sku="123"), Identity(sku="123")).status, "uncertain")
        self.assertEqual(match(a, a.model_copy(update={"sku": "other"})).status, "accepted")

    def test_distinct_sizes_are_not_collapsed(self):
        a = Identity(brand="Demo", model="R2", size="1.5")
        self.assertEqual(match(a, a.model_copy(update={"size": "15"})).reason, "different-size")

    def test_decimal_deltas_and_coverage(self):
        a = listing("Base", "64.01", shipping=D("5"))
        b, c = listing("First", "98", shipping=D("0")), listing("Second", "102")
        row = compare(a, [b, c], D("30"))
        self.assertEqual(row.metrics.deviation_percent, D("-35.99"))
        self.assertEqual(row.candidates[0].delivered_delta, D("-28.99"))
        self.assertIsNone(row.candidates[1].delivered_delta)
        self.assertEqual(row.pricing.currency, "EUR")
        self.assertTrue(row.metrics.review_price)
        for price, expected in [(125, 25), (100, 0), (85, -15)]:
            metrics = compare(listing("Base", price), [b, c], D(25)).metrics
            self.assertEqual(metrics.deviation_percent, expected)
            self.assertEqual(metrics.review_price, abs(expected) >= 25)

    def test_no_baseline(self):
        for offers in ([], [listing("First", "0")], [listing("First", "1")],
                       [listing("First", "10"), listing("Second", "22", currency="USD")]):
            metrics = compare(listing("Base", 10), offers, D(25)).metrics
            self.assertIsNone(metrics.median)
            self.assertIsNone(metrics.review_price)

    def test_duplicate_own_and_unverified(self):
        rows = [listing("Alias", 2, source="api"), listing("Base", 10),
                listing("First", 11), listing("Copy", 9).model_copy(update={"seller": "First Ltd"})]
        result = compare(listing("Base", 5), rows, D(20))
        self.assertEqual([c.reason for c in result.candidates],
                         ["source-unverified", "own-listing", "matching-brand-model", "duplicate-seller"])
        self.assertEqual(result.metrics.sellers, 1)
