import unittest
from unittest.mock import patch

from reviews.agent import investigate
from reviews.fixtures import CASES
from reviews.schema import synthetic

TEXTS = [
    "The refund never arrived.",
    "No refund was needed. Everything was great.",
    "No refund was necessary because the shop fixed it immediately.",
    "I never got my order.",
    "I was charged twice. They refunded the extra charge yesterday.",
    "They promised me a refund. It never came.",
    "I was worried because my package never arrived.",
    "They charged me twice. The seller refunded one charge, but my order still hasn't arrived.",
    "The seller refused a refund for my first order. They replaced a damaged item from my second order.",
]


class Incidents(unittest.IsolatedAsyncioTestCase):
    async def test_chromium_refunds(self):
        for indices in [[1, 2, 4, 3, 0], [5, 6, 7, 8]]:
            with patch.dict(CASES, {"refund-disputes": [TEXTS[i] for i in indices]}):
                report, _ = await investigate(synthetic("refund-disputes"))
            if indices[0] == 1:
                self.assertEqual(report.summary.category_counts.get("missing-refund"), 1)
                self.assertFalse(report.summary.recurring)
            for i, r in zip(indices, report.records, strict=True):
                with self.subTest(i=i):
                    expected = [
                        {"missing-refund": "unresolved"},
                        {},
                        {},
                        {"non-delivery": "unresolved"},
                        {"duplicate-charge": "resolved"},
                        {"missing-refund": "unresolved"},
                        {"non-delivery": "unresolved"},
                        {"duplicate-charge": "resolved", "non-delivery": "unresolved"},
                        {"refund-refusal": "unresolved", "product-quality": "resolved"},
                    ][i]
                    self.assertEqual({x.category: x.status for x in r.incidents}, expected)
                    if i in (7, 8):
                        self.assertEqual(r.resolution, "mixed")

    def test_refund_subject_precedes_order_context(self):
        from reviews.interpret import rules

        labels, status = rules("The refund never arrived for my order.")
        self.assertEqual(set(labels), {"missing-refund"})
        self.assertEqual(status, "unresolved")

    def test_context(self):
        from reviews.fixtures import NEUTRAL
        from reviews.interpret import analyze

        for text in [
            *NEUTRAL,
            "I feared a duplicate charge.",
            "My bank refused a refund.",
            "I chose the wrong color.",
            "My refund was not late.",
            "My refund took six weeks.",
            "If they charged twice I would cancel.",
            "There was never any refund delay.",
        ]:
            with self.subTest(text=text):
                self.assertFalse(analyze(text, "sample")[1])
        _, issues = analyze("My refund was late. My second order never arrived.", "sample")
        self.assertEqual([i.status for i in issues], ["unknown", "unresolved"])

    async def test_semantic_extension(self):
        from unittest.mock import AsyncMock

        from reviews.interpret import Suggestions, interpret
        from reviews.schema import Review

        for sentence, allowed in [
            ("They debited my card twice for one purchase.", True),
            ("My bank debited my card twice for one purchase.", False),
            ("They did not debit my card twice.", False),
            ("They debited my card twice for two purchases.", False),
        ]:
            r = Review(
                review_id="sample",
                evidence_id="example",
                kind="merchant-hosted",
                origin="browser-text",
                body=sentence,
                box=(1, 1, 1, 1),
            )
            await interpret(r)
            self.assertFalse(r.incidents)
            model = AsyncMock()
            model.suggest.return_value = Suggestions(
                findings=[
                    dict(
                        category="duplicate-charge",
                        party="merchant",
                        subject="billing",
                        quote=sentence,
                        evidence_id="example",
                    )
                ]
            )
            await interpret(r, model)
            self.assertEqual(bool(r.incidents), allowed)
            self.assertEqual(bool(r.disagreements), not allowed)
