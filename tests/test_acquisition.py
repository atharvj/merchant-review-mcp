import unittest
from unittest.mock import AsyncMock, patch

from pricing.discovery import Discovery
from reviews.agent import Investigation
from reviews.schema import Request
from website.navigation import Reply
from website.public import PublicNavigator

ROOT = "https://example.com/"
EMPTY = Reply(200, b'{"id":1,"result":{"content":[]}}', mime="application/json")


class Acquisition(unittest.IsolatedAsyncioTestCase):
    async def test_empty_is_local(self):
        with (
            patch("pricing.discovery._pause_until", 0),
            patch("pricing.discovery.get_document", return_value=EMPTY) as get,
        ):
            for _ in range(2):
                self.assertEqual(await Discovery().search("price", []), [])
            self.assertEqual(get.call_count, 2)

    async def test_filter_before_cap(self):
        task = Investigation(Request(mode="automatic", storefront_url=ROOT))
        task.nav = PublicNavigator(ROOT, ROOT)
        task.visited = {ROOT + str(i) for i in range(3)}
        target = "https://external.org/ratings"
        task.sources.web_results = AsyncMock(
            return_value=[
                dict(url=u) for u in [*sorted(task.visited), target, target, "https://example.org/checkout"]
            ]
        )
        task.visit = AsyncMock(return_value=[])
        await task.search(None)
        task.visit.assert_awaited_once_with(None, target, "search-lead", "general")

    async def test_budget_and_backoff(self):
        with (
            patch("pricing.discovery._pause_until", 0),
            patch("pricing.discovery._tavily_until", 0),
            patch("pricing.discovery._next", {}),
            patch(
                "pricing.discovery.get_document",
                side_effect=[
                    Reply(429, retry_after="120"),
                    Reply(200, b'{"results":[]}', mime="application/json"),
                ],
            ) as get,
        ):
            task = Discovery(fallback=True)
            task.key = ""
            from pricing.discovery import ENDPOINT, TAVILY

            task.order = [ENDPOINT, TAVILY]
            calls = []
            self.assertEqual(await task.search("item", calls), [])
            self.assertEqual(calls, [ENDPOINT, TAVILY])
            self.assertEqual(get.call_count, 2)
            self.assertEqual(task.remaining, {"pricing": 4, "reviews": 4})
            with self.assertRaisesRegex(LookupError, "provider-paused"):
                await Discovery().search("item", [])
            self.assertIn("provider-http-429", task.trace[0])

    async def test_failure_categories_and_key(self):
        for failure, code in [
            (OSError("private"), "provider-network"),
            (TimeoutError(), "provider-timeout"),
            (Reply(200, b"{}", mime="application/json"), "invalid-provider-response"),
            (Reply(502), "provider-http-502"),
        ]:
            with (
                patch.dict("os.environ", PRICING_SEARCH="tavily-free", TAVILY_API_KEY="private"),
                patch("pricing.discovery._next", {}),
                patch("pricing.discovery.get_document", side_effect=[failure, EMPTY]) as get,
            ):
                task = Discovery(fallback=True)
                self.assertEqual(await task.search("x", [], "reviews"), [])
                self.assertIn(code, task.trace[0])
                self.assertNotIn("private", str(task.trace))
                self.assertEqual(get.call_args_list[0].kwargs.get("tavily_key"), "private")
                self.assertNotIn("tavily_key", get.call_args_list[1].kwargs)

    def test_bounded_compression(self):
        import gzip
        from unittest.mock import Mock

        from website.navigation import MAX_BODY, decoded_body

        stream = Mock()
        stream.getheader.return_value = "gzip"
        stream.read.return_value = gzip.compress(b"<h1>Store</h1>")
        self.assertEqual(decoded_body(stream), b"<h1>Store</h1>")
        stream.read.return_value = stream.read.return_value[:-2]
        with self.assertRaises(ValueError):
            decoded_body(stream)
        stream.read.return_value = gzip.compress(b"a" * (MAX_BODY + 100))
        self.assertEqual(len(decoded_body(stream)), MAX_BODY + 1)
        stream.getheader.return_value = "br"
        with self.assertRaises(ValueError):
            decoded_body(stream)

    async def test_reserve_external_visits(self):
        task = Investigation(Request(mode="automatic", storefront_url=ROOT))
        task.nav = PublicNavigator(ROOT, ROOT + "item")
        first_party = [ROOT + str(i) for i in range(8)]
        task.visit = AsyncMock(side_effect=lambda *args: list(first_party))
        task.sources.web_results = AsyncMock(return_value=[{"url": "https://independent.example/reviews"}])
        with patch("reviews.open_data.lookup"):
            await task.browse(None)
        calls = [call.args[2] for call in task.visit.await_args_list]
        self.assertEqual(calls[:3], ["storefront", "linked", "search-lead"])
