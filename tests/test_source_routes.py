import unittest
from unittest.mock import AsyncMock, patch

from pydantic import ValidationError
from investigation.agent import Agent, independent_catalog
from investigation.acquisition import independent, shopping, summarize
from investigation.schema import UrlInput
from pricing import serp
from pricing.extract import parse
from reviews.agent import Investigation
from reviews.maps import collect
from reviews.schema import Request

STORE = "https://shop.example/"


class Routes(unittest.IsolatedAsyncioTestCase):
    async def test_separate_marketplace_subjects(self):
        a = Agent(
            UrlInput(
                url="https://www.amazon.com/dp/B09HM94VDS",
                product_identifier="910-006556",
                seller_identifier="Example Store",
            ).expand()
        )
        a.discovery.search = AsyncMock(return_value=[])
        await independent(a)
        self.assertEqual([c.args[2] for c in a.discovery.search.await_args_list], ["pricing", "reviews"])
        self.assertNotIn("Example Store", a.discovery.search.await_args_list[0].args[0])
        self.assertIn("Example Store", a.discovery.search.await_args_list[1].args[0])
        self.assertEqual(a.nav.requests, 0)
        self.assertEqual(summarize(a).coverage["comparable_offers"], 0)

    async def test_no_external_queries(self):
        a = Agent(UrlInput(url=STORE, search=False, product_identifier="AA-10").expand())
        await independent(a)
        self.assertIsNone(a.discovery)
        with self.assertRaises(ValidationError):
            UrlInput(url=STORE, product_identifier="https://other.example/")
        with self.assertRaises(ValidationError):
            UrlInput(url=STORE, seller_identifier="wrong scope").expand()
        self.assertTrue(independent_catalog("https://store.steampowered.com/app/413150/"))
        self.assertFalse(independent_catalog("https://store.steampowered.com/app/413150/buy"))

    def test_free_account_guard(self):
        with patch.dict("os.environ", MERCHANT_SERPAPI_FREE="1", SERPAPI_KEY="x" * 32):
            for plan, left in [("Free", 0), ("Paid", 500)]:
                with patch(
                    "pricing.serp.request",
                    return_value=(
                        dict(
                            account_status="Active",
                            plan_name=plan,
                            plan_monthly_price=0,
                            plan_searches_left=left,
                        ),
                        "",
                    ),
                ) as call:
                    with self.assertRaises(LookupError):
                        serp.lookup("google_shopping", "monitor")
                    self.assertEqual(call.call_count, 1)

    def test_quotes_are_separate(self):
        item = dict(source="Seller", price="$20", title="Laptop", product_id="123")
        offers = shopping({"shopping_results": [item, dict(item, installment="monthly")]}, "a" * 64)
        self.assertEqual([x.classification for x in offers], ["third-party-quote"])

    async def test_refuse_wrong_branch(self):
        task = Investigation(
            Request(mode="automatic", merchant_name="Cafe", storefront_url=STORE, location="1 First St")
        )
        data = dict(
            search_parameters=dict(place_id="ChIJ123456"),
            place_info=dict(title="Cafe", address="2 First St"),
        )
        with patch("reviews.maps.serp.search", return_value=(data, "a" * 64)):
            await collect(None, task, "ChIJ123456")
        self.assertEqual(task.attempts[0].status, "identity-unconfirmed")
        self.assertFalse(task.records)

    def test_prose_is_not_a_model(self):
        row = parse(
            dict(
                title="QT Py RP2040",
                price="$9.95",
                text="In stock\nModel F? More like Model A+",
                json=[],
            ),
            STORE,
            "storefront",
        )
        self.assertFalse(row.product.model)

    def test_named_service_versus_external_carrier(self):
        from reviews.interpret import analyze

        text = "ParcelCo is the worst delivery company."
        self.assertIn("other-complaint", analyze(text, "ref", "parcelco")[0])
        self.assertFalse(analyze(text, "ref", "shop")[1])
        self.assertFalse(analyze("ParcelCo is not the worst delivery company.", "ref", "parcelco")[1])
        self.assertFalse(analyze("ParcelCo used the worst delivery company.", "ref", "parcelco")[1])
