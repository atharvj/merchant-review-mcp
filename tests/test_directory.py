import json
import unittest
from datetime import datetime, timezone
from unittest.mock import patch

from investigation.resources import Limits, browser
from reviews.agent import Investigation
from reviews.open_data import lookup, matches, place, unpack
from reviews.report import deduplicate
from reviews.schema import Request
from website.navigation import Reply

DOMAIN = "https://merchant.example"


def record(**changes):
    data = dict(
        iat=1680000000, sub=DOMAIN, opinion="My order arrived quickly and the service was friendly."
    )
    return dict(signature="a" * 86, payload={**data, **changes})


class Directory(unittest.IsolatedAsyncioTestCase):
    def test_scope(self):
        subject = place("Cafe One", 35.01, 10)
        self.assertTrue(matches(subject, place("Cafe One", 35.0101, 10)))
        self.assertFalse(matches(subject, place("Cafe Two", 35.01, 10)))
        self.assertFalse(matches(subject, place("Cafe One", 35.011, 10)))
        for row in [
            record(sub=DOMAIN + "/product"),
            record(sub=DOMAIN + ".evil"),
            record(metadata={"is_affiliated": True}),
            record(opinion="The processor is very fast and lightweight."),
        ]:
            self.assertIsNone(unpack(row, DOMAIN, datetime.now(timezone.utc)))

    async def test_transcript(self):
        task = Investigation(Request(mode="automatic", storefront_url=DOMAIN + "/"))
        reply = Reply(
            200,
            json.dumps({"reviews": [record(), dict(record(), signature="b" * 86)]}).encode(),
            mime="application/json",
        )
        with patch("reviews.open_data.get_document", return_value=reply):
            async with browser(Limits()) as ctx:
                await lookup(ctx, task, DOMAIN)
        deduplicate(task.records, task.evidence)
        self.assertEqual([r.status for r in task.records], ["included", "possible-duplicate"])
        row = task.records[0]
        self.assertEqual(row.origin, "api-text")
        self.assertEqual(task.evidence[row.evidence_id].origin, "api")
        self.assertTrue(task.images[row.evidence_id].startswith(b"\x89PNG"))

    async def test_directory_isolation(self):
        from unittest.mock import AsyncMock

        from website.public import PublicNavigator

        task = Investigation(Request(mode="automatic", storefront_url=DOMAIN + "/"))
        task.nav = PublicNavigator(DOMAIN + "/", DOMAIN + "/")
        task.nav.blocked.add("merchant.example")
        task.directory_only = True
        task.visit = AsyncMock()
        task.search = AsyncMock()
        with patch("reviews.open_data.lookup") as fetch:
            await task.browse(None)
            fetch.assert_awaited_once_with(None, task, DOMAIN)
        task.visit.assert_not_called()
        task.search.assert_not_called()
