"""Regression tests for rendered review nodes, not string matches on HTML."""

import os
import unittest

from playwright.async_api import async_playwright

from capture.merchant_capture import PROJECT_DIR
from capture.review_capture import find_review_section


class Boundaries(unittest.IsolatedAsyncioTestCase):
    async def test_written_review_boundaries(self):
        os.environ.setdefault("PLAYWRIGHT_BROWSERS_PATH", str(PROJECT_DIR / ".playwright-browsers"))
        prose = "Our shipping guide explains how our store calculates the delivery date for every order placed with us."
        review = (
            "The shipment arrived two days late and the box was damaged, but the store replaced it for me."
        )
        async with async_playwright() as pw:
            browser = await pw.chromium.launch()
            page = await browser.new_page()
            try:
                for text in ("Never shipped. Still no refund.", "Great service!", "It was fine."):
                    with self.subTest(text=text):
                        await page.set_content(
                            f'<section><h2>Reviews</h2><article itemprop="review"><p itemprop="reviewBody">{text}</p></article></section>'
                        )
                        label, bodies = await find_review_section(page)
                        self.assertEqual(len(bodies), 1)
                with self.subTest(heading="alternate"):
                    await page.set_content(
                        f"<section><h2>What our customers say</h2><blockquote><p>{review}</p></blockquote></section>"
                    )
                    label, bodies = await find_review_section(page)
                    self.assertIsNotNone(label)
                    self.assertEqual(len(bodies), 1)
                with self.subTest(heading="none"):
                    await page.set_content(
                        f"<article data-review><p data-review-body>{review}</p></article>"
                    )
                    self.assertEqual(len((await find_review_section(page))[1]), 1)
                for heading in (
                    "Shipping guide",
                    "FAQs",
                    "Product description",
                    "Ad",
                    "From the editor",
                    "Merchant response",
                    "Recommended products",
                ):
                    with self.subTest(heading=heading):
                        await page.set_content(
                            f'<main style="font:20px/1.5 Arial"><section><h2>Reviews</h2><p>4.8/5</p></section><article><h2>{heading}</h2><p>{prose}</p></article></main>'
                        )
                        label, bodies = await find_review_section(page)
                        self.assertIsNotNone(label)
                        self.assertEqual(len(bodies), 0)
            finally:
                await browser.close()
