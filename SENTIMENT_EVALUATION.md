# Historical restaurant-excerpt image experiment

This is a 30-sentence, binary sentiment benchmark using the Yelp portion of **UCI Sentiment Labelled Sentences (2015)**. These are historical restaurant-review excerpts with unspecified merchants, not a live Yelp capture. No reviews belong to an identified merchant, including Caffe Paradiso. No reviewer identities, review dates or star ratings are inferred. There is no paid API, model SDK or automatic classification.

## Source and reproduction

Credit: **Kotzias, D. (2015). Sentiment Labelled Sentences [Dataset]. UCI Machine Learning Repository. https://doi.org/10.24432/C57604.** The official [UCI page](https://archive.ics.uci.edu/dataset/331/sentiment%2Blabelled%2Bsentences) declares [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). See [full attribution and hashes](data/uci_sentiment/ATTRIBUTION.md), [machine-readable provenance](data/uci_sentiment/provenance.json) and the unchanged [upstream README](data/uci_sentiment/upstream-readme.txt). The associated paper is Kotzias, Denil, de Freitas and Smyth, *From Group to Individual Labels Using Deep Features*, KDD 2015.

Only `yelp_labelled.txt` is used. Sentences are unchanged; selection, IDs and HTML formatting are our changes. This license does not authorize collecting current Yelp pages. No endorsement implied.

Sampling is independent of labels: for every original one-based line number compute SHA-256 of the ASCII string `20261024:<line>`, select the 30 smallest digests, then display them in source-line order. The seed is **20261024**. `evaluation/sample.json` records every sentence, ID, original line, page number and checksum. The stable sample ID is **uci-yelp-30-b93f1f8438386bce**. An ID such as `yelp-0053` means original line 53, not a reviewer ID.

Six pages contain five sentences each, at 23px, fitting fully in the existing 1280x900 browser viewport. Use **page** capture mode: the existing reviews-mode detector intentionally filters very short text; it is preserved. No capture heuristics were relaxed. The page has no external assets/scripts, and attribution is included in each screenshot. Ground truth is **only** in local `evaluation/ground_truth.json` (and the original local data file), never in generated HTML, tool descriptions or a static HTTP directory. The server exposes just six bounded HTML pages; it does not serve the evaluation/data directories. Do not give ChatGPT those local files or ask it to browse the public dataset during a run.

From the project root:

```sh
cd /Users/atharvjoshi/Downloads/coding/merchant-risk-mcp
.venv/bin/python prepare_sentiment_fixture.py
```

This reproduces derived fixtures and empty prediction templates entirely offline. To re-download the pinned official archive instead:

```sh
.venv/bin/python prepare_sentiment_fixture.py --download
```

The downloader reads only the named Yelp/README members, without arbitrary ZIP extraction. A source checksum change stops preparation. Dependencies remain those in the existing `requirements.txt`.

## Tests

```sh
MCP_TEST_URL=in-process .venv/bin/python -m unittest discover -p 'test_*.py' -v
```

Tests exercise pinned provenance, deterministic IDs, sentence preservation, label separation, fixed HTTP routes, blocked host variants, all six pages' real Chromium layout and actual MCP PNG blocks, and arithmetic/validation with explicitly artificial unit-test inputs. Artificial unit-test inputs are never saved as experiment predictions. Existing regression tests also run. These tests do not measure ChatGPT accuracy.

## Server and tunnel

Keep the existing `ngrok http 8000` terminal/process running. Do not start a second ngrok tunnel. In the terminal running `server.py`, press **Control-C**, then:

```sh
cd /Users/atharvjoshi/Downloads/coding/merchant-risk-mcp
MCP_SCREENSHOT_ALLOWED_HOSTS=stooge-slinging-divisible.ngrok-free.dev .venv/bin/python server.py
```

If the server is already stopped, just run that command. Keep this terminal running too. The browser remains visible by default; optionally prefix with `MCP_BROWSER_HEADLESS=1` to compare headless mode. Preserve any additional explicitly authorized host settings you were using. Never use a wildcard host list.

The MCP endpoint remains `http://127.0.0.1:8000/mcp`, publicly `https://stooge-slinging-divisible.ngrok-free.dev/mcp`. Host validation/DNS rebinding protection, HTTPS navigation restrictions, resource host/method restrictions and stopped redirects are unchanged. The ngrok warning header now also applies to the **six exact owned dataset fixture URLs**, in addition to the pre-existing synthetic fixture. It never applies to third-party pages, other hosts, queries or arbitrary ngrok paths. The capture host must still be explicitly permitted. No Yelp hostname is added.

Test real HTTP MCP delivery and save the exact client-received PNGs:

```sh
.venv/bin/python check_sentiment_capture.py --mcp-url http://127.0.0.1:8000/mcp
.venv/bin/python check_sentiment_capture.py --mcp-url https://stooge-slinging-divisible.ngrok-free.dev/mcp
open screenshots/uci-live-page-1-received.png
```

Inspect pages 1 through 6; every ID and complete sentence should be readable. The helper verifies PNG content blocks, dimensions, full original pixel equality, no cropping, HTTP status, final URL and no blocked resources. It does not infer semantic correctness from a file's existence. Capture evidence is in `diagnostics/uci-capture-check.json`; original images remain in `screenshots/`.

## ChatGPT Work experiment (operator action)

No tool schemas changed, so a connection refresh should not be required. If necessary open **Plugins → Merchant Risk Demo → Refresh**, then start a **new Work conversation** with the plugin selected. This follows [OpenAI's metadata refresh instructions](https://developers.openai.com/plugins/deploy/connect-chatgpt#refresh-metadata). Keep the ground-truth files and this coding conversation out of that experiment conversation.

Paste this prompt:

```text
Use only the Merchant Risk Demo MCP plugin's capture_merchant_page tool.
This is a historical, merchant-unspecified UCI Yelp-excerpt experiment, not a live Yelp capture or a merchant-risk evaluation.

Call the tool six times with merchant_name="Historical UCI restaurant excerpts — merchant unspecified",
capture_mode="page", include_image=true, and these page_url values:
https://stooge-slinging-divisible.ngrok-free.dev/demo/uci-reviews/1
https://stooge-slinging-divisible.ngrok-free.dev/demo/uci-reviews/2
https://stooge-slinging-divisible.ngrok-free.dev/demo/uci-reviews/3
https://stooge-slinging-divisible.ngrok-free.dev/demo/uci-reviews/4
https://stooge-slinging-divisible.ngrok-free.dev/demo/uci-reviews/5
https://stooge-slinging-divisible.ngrok-free.dev/demo/uci-reviews/6

Read only the returned PNG images. Do not use web search, dataset files, ground-truth labels, or any other tools. If any image or sentence is missing or unreadable, report the issue and stop rather than guessing.
Classify each of the 30 stable review IDs as "positive" or "negative" based on the visible sentence. This benchmark requires one of these two labels; reflect ambiguity in confidence. Confidence is a number between 0 and 1 expressing confidence in your chosen label. Evidence should briefly quote or explain words actually visible in that sentence. Preserve every ID exactly, with no duplicates. Do not invent identities, dates, ratings, reviews, scores, or merchant-risk conclusions.

Return one JSON object, no markdown, with this shape:
{
  "sample_id": "uci-yelp-30-b93f1f8438386bce",
  "run_id": "work-image-run-01",
  "model_description": "ACTUAL MODEL DISPLAYED IN WORK, or unknown if unavailable",
  "predictions": [
    {"review_id": "ID FROM IMAGE", "sentiment": "positive OR negative", "confidence": 0.0, "evidence": "Brief visible evidence"}
  ]
}
Replace placeholders and include all 30 entries. Do not report accuracy; you do not have the withheld labels.
```

The shape above is a schema illustration, **not predictions**. Do not save it as a completed run. Record the actual model shown in the UI (or `unknown`), run date, prompt, screenshots/tool responses and final JSON for your experiment notes. Use a fresh run ID for repeated runs and report all runs rather than selecting the best result.

## Score actual predictions locally

After Work has actually produced all predictions, create an output folder and save its unmodified JSON as `evaluation/runs/work-image-run-01.json`:

```sh
mkdir -p evaluation/runs
```

`evaluation/predictions.template.json` is an optional ID checklist with **null** predictions and empty evidence; it is intentionally invalid until filled with actual results. `evaluation/predictions.schema.json` documents the format. Do not hand-fill missing model guesses or change labels after seeing results. Correct formatting only if needed and retain the original response.

Then run:

```sh
.venv/bin/python sentiment_evaluation.py evaluation/runs/work-image-run-01.json \
  --output evaluation/runs/work-image-run-01.metrics.json
```

The scorer rejects incomplete/duplicate/unknown IDs, the wrong sample, invalid labels/confidences/evidence and modified ground truth/source data. It joins by ID, not response order. The report contains accuracy, per-class precision/recall/F1/support, macro-averaged precision/recall/F1 and a confusion matrix whose **rows are actual labels** and **columns predicted labels**, both ordered `[negative, positive]`. Undefined ratios are explicitly 0.0. Confidence and evidence are retained in the prediction input, not used to weight metrics. Each report records a prediction-file hash and refuses to overwrite an existing report. It cannot prove who authored predictions; operators must retain the genuine Work response. Runs are ignored by Git.

## Limits

No ChatGPT predictions or performance scores are supplied by this implementation. A successful screenshot check proves delivery/layout, not classification accuracy. Thirty curated historical binary sentences are a small benchmark with selection bias and no neutral class; sentence-level results do not establish general performance or merchant risk. The public dataset may have appeared in model training, so withholding local labels does not guarantee an uncontaminated model evaluation. Original merchant/reviewer identities, dates and full review context are unavailable. Ambiguous sentences remain unchanged. No current Yelp pages or review APIs are accessed.

## Files added or modified for this assignment

| Files | Purpose |
| --- | --- |
| `server.py` | Adds one bounded HTTP fixture route; three tool implementations and MCP startup/security settings preserved. |
| `merchant_capture.py` | Extends the existing owner-fixture ngrok warning header to exactly the six dataset page URLs; all URL/redirect/resource restrictions preserved. |
| `README.md`, `.gitignore` | Links this guide; ignores downloaded archive and future operator experiment runs. |
| `prepare_sentiment_fixture.py` | Fixed-source downloader, pinned verification, seeded selection, HTML/template/schema generation. |
| `sentiment_evaluation.py` | Strict prediction validation, local ground-truth comparison, metrics and report CLI. |
| `check_sentiment_capture.py` | Real HTTP MCP six-page image-delivery check. |
| `test_sentiment_evaluation.py` | Fifteen new tests; all original test files retained unchanged. |
| `data/uci_sentiment/yelp_labelled.txt`, `upstream-readme.txt` | Unchanged official source members. No IMDb/Amazon files extracted. |
| `data/uci_sentiment/ATTRIBUTION.md`, `provenance.json`, `uci-dataset-page.html` | Attribution, DOI/license/provenance and original UCI license-evidence page. |
| `evaluation/sample.json`, `ground_truth.json`, `predictions.template.json`, `predictions.schema.json` | Public sample/IDs, separately withheld labels, empty prediction checklist and schema. |
| `fixtures/uci_reviews/1.html` through `6.html` | Six reproducible, attributed pages without individual sentiment labels. |
| `diagnostics/uci-capture-check.json`, `uci-evaluation-validation.md` | Actual public MCP capture metadata and validation record. |

Generated local evidence also includes ignored `data/uci_sentiment/source.zip`, original capture PNGs and client-received PNGs under `screenshots/`. Existing regression tests create their usual diagnostic screenshots/logs. No `evaluation/runs` predictions or metrics were created. Dependencies and all other existing implementation/test files were unchanged.
