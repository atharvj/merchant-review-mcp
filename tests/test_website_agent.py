import os
from pathlib import Path
import unittest
from hashlib import sha256
from unittest.mock import patch

from pydantic import ValidationError

from website.agent import Investigation, WebsiteReport, investigate, synthetic
from website.fixtures import ROOT, RETURNS, SELLER, Reply, html, pages
from website.navigation import Navigator
from website.policy import extract, topic


class ExtractionTests(unittest.TestCase):
    def test_alternative_phrasings(self):
        self.assertEqual(extract("You have 14 days to return your order.")["return_days"], "14")
        self.assertEqual(extract("Refunds issued in 5-7 working days.")["refund_time"], "5-7 working days")
        self.assertEqual(extract("Restocking fee of $12.")["restocking_fee"], "$12")
        self.assertIn("recurring_charge", extract("Your card is billed monthly."))
        self.assertIn("uncertain_terms", extract("We may take returns within 7 days."))
        self.assertEqual(extract("Fulfilled by Demo Studio.")["fulfillment"], "Demo Studio")
        self.assertEqual(topic("Delivery information", "/details"), "shipping")
        self.assertEqual(topic("Our story", "/random"), "about")

    def test_scope_and_negation(self):
        self.assertEqual(set(extract("We do not accept returns.")), {"returns_denied"})
        self.assertEqual(set(extract("No refunds will be issued.")), {"refunds_denied"})
        self.assertNotIn("final_sale", extract("This item is not final sale."))
        self.assertIn("uncertain_terms", extract("Returns accepted except for custom orders."))
        self.assertNotEqual(topic("Order history", "/help"), "checkout")

    def test_saved_report_matches_every_original(self):
        root = Path(__file__).resolve().parents[1] / "examples" / "website"
        report = WebsiteReport.model_validate_json((root / "report.json").read_text())
        self.assertEqual(report.request.mode, "replay")
        for key, evidence in report.evidence.items():
            self.assertEqual(sha256((root / f"{key}.png").read_bytes()).hexdigest(), evidence.image.sha256)

    def test_offline_identity_is_explicit(self):
        with self.assertRaises(ValidationError):
            Investigation(mode="live", merchant_name="Demo", storefront_url=ROOT, case_id="consistent")
        with self.assertRaises(ValidationError):
            Investigation(mode="replay", merchant_name="Other", storefront_url=ROOT, case_id="consistent")


class BrowserTests(unittest.IsolatedAsyncioTestCase):
    async def test_original_policy_images_and_hops(self):
        result, images = await investigate(synthetic("conflict"))
        self.assertEqual(result.comparison.outcome, "possible-conflict")
        self.assertEqual(result.handoff, "different-seller")
        self.assertEqual(result.destination_domain, "fern.example")
        self.assertEqual(result.comparison.evidence_ids, ["web-03-1", "web-04-1"])
        keys = {f.field for f in result.findings}
        self.assertTrue({"return_cost", "refund_time", "return_days", "return_eligibility",
                         "restocking_fee", "final_sale", "seller", "shipping_time", "support"} <= keys)
        visit = next(v for v in result.visits if v.purpose == "checkout")
        self.assertEqual(visit.link_text, "View checkout details")
        self.assertEqual([hop.status for hop in visit.hops], [302, 200])
        self.assertEqual(visit.final_url, SELLER)
        for key, image in images.items():
            self.assertTrue(image.startswith(b"\x89PNG"))
            self.assertEqual(sha256(image).hexdigest(), result.evidence[key].image.sha256)
        bad = result.model_dump()
        bad["findings"][0]["evidence_id"] = "bad"
        with self.assertRaises(ValidationError):
            WebsiteReport.model_validate(bad)

    async def test_new_content_changes_result(self):
        # Same case and identity, different markup, links and actual source terms.
        changed = pages("conflict")
        changed[ROOT] = html("Store", '<a href="/info">Returns information</a><a href="/h20">View product</a>')
        changed[ROOT+"info"] = html("Conditions", "<p>All sales on this product are final sale.</p>")
        del changed[RETURNS]
        with patch("website.agent.pages", return_value=changed):
            report, _ = await investigate(synthetic("conflict"))
        self.assertEqual(report.comparison.outcome, "consistent")
        self.assertTrue(any(v.final_url == ROOT+"info" for v in report.visits))

    async def test_unsafe_targets_and_scripts_never_sent(self):
        real = Navigator.visit
        sent = set()

        async def record(nav, *args):
            result = await real(nav, *args)
            sent.update(nav.sent)
            return result

        with patch.object(Navigator, "visit", record), patch("website.navigation.get_document") as network:
            for case in ("unauthorized", "injection", "javascript", "loop"):
                result, _ = await investigate(synthetic(case))
                if case == "injection":
                    self.assertNotIn("999", [f.value for f in result.findings])
                else:
                    self.assertEqual(result.handoff, "unresolved")
                if case == "javascript":
                    self.assertTrue(any("operator" in g for g in result.gaps))
            network.assert_not_called()
        self.assertTrue(all(x.startswith(ROOT) for x in sent))
        self.assertFalse(any("/submit" in x or "/hidden" in x for x in sent))

    async def test_live_uses_transport_without_replay(self):
        request = Investigation(mode="live", merchant_name="Store", storefront_url="https://shop.example/")
        with patch.dict(os.environ, {"MCP_SCREENSHOT_ALLOWED_HOSTS": "shop.example"}), \
                patch("website.navigation.get_document", return_value=Reply(403)) as get, \
                patch("website.agent.pages") as replay:
            report, images = await investigate(request)
        replay.assert_not_called()
        get.assert_called_once_with(request.storefront_url)
        self.assertEqual(report.website.coverage, "unverified")
        self.assertEqual(report.visits[0].outcome, "access-denied")
        self.assertFalse(images or report.findings)
