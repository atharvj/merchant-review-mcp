"""Offline dataset/scoring/browser/MCP tests. Toy predictions here are NOT an AI experiment."""

import base64
import copy
import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from mcp import Client
from mcp.types import ImageContent
from PIL import Image, ImageChops
from playwright.async_api import Page, Route
from pydantic import ValidationError

from evaluation import prepare_sentiment_fixture as prepare
from capture.merchant_capture import AUTHORIZED_UCI_FIXTURE_URLS, capture_page, fixture_request_headers
from evaluation.sentiment_evaluation import PredictionRun, metrics, read_json, score
from server import mcp

SAMPLE = read_json(prepare.OUTPUT / "sample.json")
EXPECTED_LINES = [53, 97, 101, 115, 175, 201, 216, 223, 268, 305, 338, 409, 432,
                  542, 544, 612, 646, 650, 696, 708, 760, 794, 829, 866, 901, 907,
                  925, 969, 972, 986]


def toy_run():
    # Deliberately arbitrary validation input, never written as experiment predictions or scored as AI output.
    return {
        "sample_id": SAMPLE["sample_id"], "run_id": "UNIT-TEST-ONLY",
        "model_description": "No model: deliberately arbitrary validation test input",
        "predictions": [{"review_id": r["review_id"], "sentiment": "negative",
                         "confidence": 0.5, "evidence": "Validation test only."}
                        for r in SAMPLE["reviews"]],
    }


class DataTests(unittest.TestCase):
    def test_source_checksums_and_provenance(self):
        prepare.verify_source()
        provenance = read_json(prepare.DATA / "provenance.json")
        self.assertEqual(provenance["member_sha256"], prepare.YELP_SHA256)
        self.assertEqual(provenance["archive_sha256"], prepare.ARCHIVE_SHA256)
        self.assertEqual(provenance["license"], "CC BY 4.0")
        self.assertEqual(provenance["creator"], "Dimitrios Kotzias")
        self.assertEqual(provenance["doi"], "https://doi.org/10.24432/C57604")
        evidence = provenance["license_evidence_snapshot"]
        snapshot = (prepare.DATA / evidence["file"]).read_bytes()
        self.assertEqual(prepare.sha256(snapshot), evidence["sha256"])
        for text in ("Creative Commons Attribution 4.0 International", "CC BY 4.0", "Dimitrios Kotzias", "10.24432/C57604"):
            self.assertIn(text, snapshot.decode("utf-8"))
        rows = prepare.load_rows()
        self.assertEqual(len(rows), 1000)
        self.assertEqual(sum(r[2] == "positive" for r in rows), 500)
        self.assertIn("Yelp dataset challenge", (prepare.DATA / "upstream-readme.txt").read_text())
        self.assertFalse((prepare.DATA / "imdb_labelled.txt").exists())
        self.assertFalse((prepare.DATA / "amazon_cells_labelled.txt").exists())

    def test_tampered_source_is_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)
            (path / "yelp_labelled.txt").write_text("changed")
            with patch.object(prepare, "DATA", path), self.assertRaisesRegex(ValueError, "hash mismatch"):
                prepare.verify_source()

    def test_deterministic_selection_and_id_mapping(self):
        rows = prepare.load_rows()
        sample, ground = prepare.build_sample(rows)
        self.assertEqual(sample, SAMPLE)
        self.assertEqual(ground, read_json(prepare.OUTPUT / "ground_truth.json"))
        self.assertEqual(prepare.build_sample(list(reversed(rows))), (sample, ground))
        self.assertEqual([r["source_line"] for r in sample["reviews"]], EXPECTED_LINES)
        self.assertEqual(len(set(r["review_id"] for r in sample["reviews"])), 30)
        for row in sample["reviews"]:
            self.assertEqual(row["sentence"], rows[row["source_line"] - 1][1])
            self.assertEqual(row["review_id"], f'yelp-{row["source_line"]:04d}')
        # Changing labels cannot influence selection, public sample, or sample identity.
        public, _ = prepare.build_sample([(n, text, "positive") for n, text, _ in rows])
        self.assertEqual(public, sample)

    def test_public_pages_are_reproducible_attributed_and_unlabeled(self):
        for page in range(1, 7):
            document = (prepare.FIXTURES / f"{page}.html").read_text()
            self.assertEqual(document, prepare.render_page(SAMPLE, page))
            self.assertEqual(document.count('<p class="sentence">'), 5)
            for text in ("Merchant unspecified", "not a live Yelp capture", "Kotzias", "CC BY 4.0", "10.24432/C57604"):
                self.assertIn(text, document)
            for forbidden in ("ground_truth", "sentiment\":", "positive", "negative", "Caffe Paradiso", "data-label", "star rating:"):
                self.assertNotIn(forbidden, document)
        self.assertNotIn('"label"', json.dumps(SAMPLE))

    def test_template_contains_no_predictions_and_schema_matches(self):
        template = read_json(prepare.OUTPUT / "predictions.template.json")
        self.assertTrue(all(p["sentiment"] is None and p["confidence"] is None and p["evidence"] == "" for p in template["predictions"]))
        with self.assertRaises(ValidationError):
            PredictionRun.model_validate(template)
        self.assertEqual(read_json(prepare.OUTPUT / "predictions.schema.json"), PredictionRun.model_json_schema())


class ScoringTests(unittest.TestCase):
    def test_hand_calculated_toy_metrics(self):
        # Five invented IDs/classes solely to test arithmetic; no dataset/AI performance claim.
        truth = dict(a="negative", b="negative", c="negative", d="positive", e="positive")
        guess = dict(a="negative", b="positive", c="positive", d="negative", e="positive")
        result = metrics(truth, guess)
        self.assertEqual(result["confusion_matrix"]["counts"], [[1, 2], [1, 1]])
        self.assertEqual(result["accuracy"], 2 / 5)
        self.assertEqual(result["per_class"]["positive"]["precision"], 1 / 3)
        self.assertEqual(result["per_class"]["positive"]["recall"], 1 / 2)
        self.assertAlmostEqual(result["per_class"]["positive"]["f1"], 0.4)
        self.assertEqual(result["per_class"]["negative"]["precision"], 1 / 2)
        self.assertEqual(result["per_class"]["negative"]["recall"], 1 / 3)
        self.assertAlmostEqual(result["macro_average"]["f1"], 0.4)

    def test_zero_division_and_perfect_toy_predictions(self):
        result = metrics({"x": "negative"}, {"x": "negative"})
        self.assertEqual(result["accuracy"], 1)
        self.assertEqual(result["per_class"]["positive"]["precision"], 0)
        self.assertEqual(result["per_class"]["positive"]["recall"], 0)
        self.assertEqual(result["per_class"]["positive"]["f1"], 0)
        truth = {"x": "negative", "y": "positive"}
        self.assertEqual(metrics(truth, truth)["macro_average"]["f1"], 1)
        for actual, guess in (({}, {}), ({"x": "negative"}, {}), ({"x": "neutral"}, {"x": "positive"})):
            with self.assertRaises(ValueError):
                metrics(actual, guess)

    def test_id_matching_rejects_missing_duplicate_unknown_or_wrong_sample(self):
        cases = []
        missing = toy_run(); missing["predictions"].pop(); cases.append(missing)
        duplicate = toy_run(); duplicate["predictions"][-1] = copy.deepcopy(duplicate["predictions"][0]); cases.append(duplicate)
        unknown = toy_run(); unknown["predictions"][0]["review_id"] = "yelp-9999"; cases.append(unknown)
        wrong = toy_run(); wrong["sample_id"] = "wrong"; cases.append(wrong)
        for data in cases:
            with self.subTest(data=data["sample_id"]), self.assertRaises(ValueError):
                score(PredictionRun.model_validate(data))

    def test_confidence_evidence_and_sentiment_validation(self):
        for field, value in (("confidence", True), ("confidence", -0.1), ("confidence", 1.01),
                             ("confidence", float("nan")), ("confidence", float("inf")),
                             ("confidence", "0.8"), ("sentiment", "neutral"), ("sentiment", None),
                             ("evidence", " "), ("evidence", "x" * 501), ("unrecognized", 1)):
            data = toy_run(); data["predictions"][0][field] = value
            with self.subTest(field=field, value=value), self.assertRaises(ValidationError):
                PredictionRun.model_validate(data)

    def test_matching_uses_ids_not_prediction_order(self):
        run = toy_run()
        first = score(PredictionRun.model_validate(run))
        run["predictions"].reverse()
        self.assertEqual(score(PredictionRun.model_validate(run)), first)

    def test_tampered_labels_or_sample_rejected(self):
        for file in ("sample.json", "ground_truth.json"):
            with tempfile.TemporaryDirectory() as directory:
                for name in ("sample.json", "ground_truth.json"):
                    (Path(directory) / name).write_bytes((prepare.OUTPUT / name).read_bytes())
                data = read_json(Path(directory) / file)
                if file == "sample.json":
                    data["reviews"][0]["sentence"] = "changed"
                else:
                    data["labels"][0]["label"] = "changed"
                (Path(directory) / file).write_text(json.dumps(data))
                with self.assertRaisesRegex(ValueError, "pinned"):
                    score(PredictionRun.model_validate(toy_run()), Path(directory))

    def test_duplicate_json_keys_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "duplicate.json"
            path.write_text('{"sample_id":"a","sample_id":"b"}')
            with self.assertRaisesRegex(ValueError, "Duplicate JSON key"):
                read_json(path)


class FixtureMCPTests(unittest.IsolatedAsyncioTestCase):
    async def test_fixed_http_pages_and_no_label_file_access(self):
        from httpx2 import ASGITransport, AsyncClient
        async with AsyncClient(transport=ASGITransport(app=mcp.streamable_http_app()), base_url="http://127.0.0.1:8000") as client:
            for page in range(1, 7):
                response = await client.get(f"/demo/uci-reviews/{page}")
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.text, prepare.render_page(SAMPLE, page))
            for path in ("/demo/uci-reviews/0", "/demo/uci-reviews/7", "/demo/uci-reviews/ground_truth.json",
                         "/evaluation/ground_truth.json", "/data/uci_sentiment/yelp_labelled.txt",
                         "/demo/uci-reviews/..%2f..%2fevaluation%2fground_truth.json"):
                self.assertEqual((await client.get(path)).status_code, 404, path)

    async def test_exact_fixture_header_scope_and_host_restriction(self):
        for url in AUTHORIZED_UCI_FIXTURE_URLS:
            self.assertEqual(fixture_request_headers(url), {"ngrok-skip-browser-warning": "1"})
            for variant in (url + "?x=1", url + "/", url.replace("stooge-slinging-divisible", "other")):
                self.assertEqual(fixture_request_headers(variant), {})
        self.assertEqual(fixture_request_headers("https://stooge-slinging-divisible.ngrok-free.dev/demo/uci-reviews/7"), {})
        with patch.dict(os.environ, {"MCP_SCREENSHOT_ALLOWED_HOSTS": ""}), patch("playwright.async_api.async_playwright") as browser:
            result = await capture_page("Historical UCI excerpts", sorted(AUTHORIZED_UCI_FIXTURE_URLS)[0])
            self.assertEqual(result.content_status, "disallowed_url")
            browser.assert_not_called()

    async def test_all_30_sentences_fit_in_readable_actual_mcp_pngs(self):
        # Real Chromium, official MCP client and production request guard. Only HTTP response bytes are local fixtures.
        original_fulfill, original_screenshot = Route.fulfill, Page.screenshot
        observations = []
        sentinel = SimpleNamespace(status=200, headers={"content-type": "text/html"})

        async def fulfill(route, *args, **kwargs):
            self.assertIs(kwargs.pop("response"), sentinel)
            page = int(route.request.url.rsplit("/", 1)[-1])
            await original_fulfill(route, status=200, content_type="text/html", body=prepare.render_page(SAMPLE, page))

        async def observe(page, *args, **kwargs):
            observations.append(await page.evaluate("""() => [...document.querySelectorAll('article')].map(el => {
                const p=el.querySelector('.sentence'), r=el.getBoundingClientRect();
                return {id:el.querySelector('h2').textContent, text:p.textContent,
                    font:parseFloat(getComputedStyle(p).fontSize), x:r.x,y:r.y,right:r.right,bottom:r.bottom};
            })"""))
            return await original_screenshot(page, *args, **kwargs)

        with patch.dict(os.environ, {"MCP_BROWSER_HEADLESS": "1", "MCP_SCREENSHOT_ALLOWED_HOSTS": "stooge-slinging-divisible.ngrok-free.dev"}), patch.object(
            Route, "fetch", AsyncMock(return_value=sentinel)
        ) as fetch, patch.object(Route, "fulfill", fulfill), patch.object(Page, "screenshot", observe):
            async with Client(mcp, read_timeout_seconds=60) as client:
                tools = (await client.list_tools()).tools
                self.assertEqual({t.name for t in tools}, {"evaluate_merchant_risk", "capture_merchant_page", "load_review_screenshot"})
                for page in range(1, 7):
                    response = await client.call_tool("capture_merchant_page", {
                        "merchant_name": "Historical UCI restaurant excerpts — merchant unspecified",
                        "page_url": f"https://stooge-slinging-divisible.ngrok-free.dev/demo/uci-reviews/{page}",
                        "include_image": True, "capture_mode": "page",
                    })
                    self.assertFalse(response.is_error)
                    data = response.structured_content
                    self.assertTrue(data["success"], data["error"])
                    self.assertEqual(data["http_status"], 200)
                    self.assertEqual(data["content_status"], "useful_content")
                    self.assertEqual(data["blocked_request_count"], 0)
                    blocks = [b for b in response.content if isinstance(b, ImageContent)]
                    self.assertEqual(len(blocks), 1)
                    self.assertEqual(blocks[0].mime_type, "image/png")
                    raw = base64.b64decode(blocks[0].data, validate=True)
                    self.assertLess(len(raw), 1024 * 1024)
                    self.assertFalse(response.meta["image_output"]["cropped"])
                    path = prepare.ROOT / "screenshots" / f"uci-evaluation-page-{page}-received.png"
                    path.write_bytes(raw)
                    with Image.open(io.BytesIO(raw)) as received, Image.open(data["screenshot_file_path"]) as original:
                        self.assertEqual(received.size, (1280, 900))
                        self.assertIsNone(ImageChops.difference(received.convert("RGB"), original.convert("RGB")).getbbox())
                    expected = [r for r in SAMPLE["reviews"] if r["page"] == page]
                    actual = observations[-1]
                    self.assertEqual([r["id"] for r in actual], [r["review_id"] for r in expected])
                    self.assertEqual([r["text"] for r in actual], [r["sentence"] for r in expected])
                    for card in actual:
                        self.assertGreaterEqual(card["font"], 22)
                        self.assertGreaterEqual(card["y"], 0)
                        self.assertGreaterEqual(card["x"], 0)
                        self.assertLessEqual(card["right"], 1280)
                        self.assertLessEqual(card["bottom"], 900)
                    print(f"Verified MCP PNG and five full 23px excerpts: {path}")
        self.assertEqual(fetch.await_count, 6)
        for call in fetch.call_args_list:
            self.assertEqual(call.kwargs["max_redirects"], 0)
            self.assertEqual(call.kwargs["headers"]["ngrok-skip-browser-warning"], "1")


if __name__ == "__main__":
    unittest.main(verbosity=2)
