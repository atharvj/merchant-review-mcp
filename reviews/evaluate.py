"""Offline, manually labeled Chromium and OCR cases. No model or search provider."""

import asyncio
import json
import os
from collections import Counter
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter
from unittest.mock import patch

from playwright.async_api import async_playwright

from capture.merchant_capture import PROJECT_DIR

from .agent import investigate
from .fixtures import CASES
from .schema import ROOT, SHOP, Request, synthetic


async def image_case(readable, simple=False):
    os.environ.setdefault("PLAYWRIGHT_BROWSERS_PATH", str(PROJECT_DIR / ".playwright-browsers"))
    text = "Review: I never received my refund." if readable else ""
    if simple:
        text = "Review: My order never arrived."
    async with async_playwright() as pw:
        browser = await pw.chromium.launch()
        page = await browser.new_page(viewport={"width": 1000, "height": 280}, offline=True)
        await page.set_content(
            f'<main style="font:38px Arial;padding:28px">Synthetic image<br><br>{text}</main>'
        )
        png = await page.screenshot()
        await browser.close()
    with TemporaryDirectory() as directory:
        root = Path(directory)
        (root / "sample.png").write_bytes(png)
        (root / "sample.json").write_text(
            json.dumps(
                dict(
                    merchant_name=SHOP,
                    approved=True,
                    source_url=ROOT,
                    declared_review_source="Synthetic",
                    permission_basis="Test-only synthetic source",
                    capture_date="2025-04-01",
                    evidence_kind="synthetic_fixture",
                    sha256=sha256(png).hexdigest(),
                )
            )
        )
        with patch("capture.review_ingestion.APPROVED_DIR", root):
            return await investigate(
                Request(mode="images", merchant_name=SHOP, storefront_url=ROOT, screenshot_ids=["sample"])
            )


async def main():
    labels = json.loads(Path(__file__).with_name("labels.json").read_text())
    assert set(labels) == set(CASES) | {"approved-image", "unreadable-image", "clear-image"}
    scores = Counter()
    results = []
    for case, label in labels.items():
        start = perf_counter()
        report, images = await (
            investigate(synthetic(case))
            if case in CASES
            else image_case(case == "approved-image", case == "clear-image")
        )
        errors = []

        def check(key, ok):
            scores[key] += int(ok)
            scores[key + "_n"] += 1
            if not ok:
                errors.append(key)

        rows = [r for r in report.records if r.status == "included"]
        expected = label["items"]
        check("identity", report.attempts[-1].identity == label.get("identity", "matched"))
        check("discovery", bool(rows) == bool(expected))
        if not expected:
            check("abstention", not rows and report.reviews.written_count is None)
        if "status" in label:
            check("status", report.attempts[-1].status == label["status"])
        if label.get("kind"):
            check("kind", bool(rows) and rows[0].kind == label["kind"])
        if label.get("reply"):
            check("reply", bool(rows) and rows[0].response == "We refunded you. Please check your account.")
        if label.get("multiple"):
            check("multiple", len(images) > 1)
        check(
            "duplicates",
            report.summary.excluded_duplicates == label.get("duplicates", 0)
            and report.summary.uncertain_duplicates == label.get("possible", 0),
        )
        check("excluded", report.summary.out_of_scope == label.get("excluded", 0))
        truth = (
            CASES[case][label.get("excluded", 0) :] if case in CASES else ["I never received my refund."]
        )
        if case == "clear-image":
            truth = ["My order never arrived."]
        truth = truth[: len(expected)]
        hits = sum((Counter(truth) & Counter(r.body for r in rows)).values())
        scores["hits"] += hits
        scores["expected"] += len(expected)
        scores["observed"] += len(rows)
        if hits != len(expected) or hits != len(rows):
            errors.append("extraction")
        for i, item in enumerate(expected):
            cats, _, status = item.partition(":")
            row = rows[i] if i < len(rows) else None
            if row is None:
                errors.append("missing-transcript")
                continue
            check("categories", row and {f.category for f in row.findings} == set(cats.split()) or False)
            check("resolution", bool(row and row.resolution == (status or "not-applicable")))
        for row in rows:
            proof = report.evidence[row.evidence_id]
            x, y, w, h = row.box
            check(
                "evidence",
                bool(
                    proof.source_url
                    and proof.captured_at
                    and w > 0
                    and h > 0
                    and x >= 0
                    and y >= 0
                    and sha256(images[row.evidence_id]).hexdigest() == proof.image.sha256
                ),
            )
            for f in row.findings:
                check("supported", f.evidence_id == row.evidence_id and f.quote in row.body)
        results.append(
            dict(
                case=case,
                failures=errors,
                seconds=round(perf_counter() - start, 3),
                reviews=len(rows),
                screenshots=len(images),
            )
        )
        print(case, errors or "ok", flush=True)
    summary = {k[:-2]: [scores[k[:-2]], v] for k, v in scores.items() if k.endswith("_n")}
    summary.update(
        passed=[sum(not r["failures"] for r in results), len(results)],
        precision=[scores["hits"], scores["observed"]],
        recall=[scores["hits"], scores["expected"]],
        incorrect_acceptances=[scores["observed"] - scores["hits"], scores["observed"]],
        unsupported=[scores["supported_n"] - scores["supported"], scores["supported_n"]],
        seconds=round(sum(r["seconds"] for r in results), 3),
        cost_usd=0,
    )
    out = Path("evaluation/runs/reviews.json")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(dict(mode="offline", summary=summary, cases=results), indent=2) + "\n")
    print(summary)
    return int(any(r["failures"] for r in results))


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
