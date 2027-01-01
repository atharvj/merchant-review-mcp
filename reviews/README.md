# Customer reviews

After [installation](../README.md#run-locally), run `.venv/bin/python -m reviews --replay refund-disputes`. Five fictional accounts include two missing refunds and a quality complaint the seller resolved. [Report](../examples/review-analysis/report.json) · [Screenshot](../examples/review-analysis/review-01.png)

## Local API

Keep `.venv/bin/python -m review_api --fixtures --reviews` running. In another terminal run

```sh
curl -fsS http://127.0.0.1:8010/v1/review-analysis -H 'Content-Type: application/json' \
  -d '{"mode":"replay","case_id":"refund-disputes","merchant_name":"Larkspur Demo Shop","storefront_url":"https://larkspur.example/","location":"Oak Hill"}'
```

At `http://127.0.0.1:8010/mcp`, call `investigate_reviews` with that JSON under `request`. Pass the returned `run_id` and an `evidence_id` such as `review-01` to `get_review_image`. HTTP clients can GET `/v1/review-analysis/{run_id}` and `/v1/reviews/{run_id}/evidence/{evidence_id}`. The server keeps the last four review investigations in memory. Control-C stops it.

## Permitted sources

Use only pages approved for your use. Set the environment before starting the server or CLI. Replace the example domains and paths below with your own.

```sh
export MCP_SCREENSHOT_ALLOWED_HOSTS=store.example,directory.example
export WEBSITE_READ_ONLY_URLS='https://store.example/reviews https://directory.example/city https://directory.example/shop'
export REVIEW_INDEX_URLS='["https://directory.example/city"]'
.venv/bin/python -m reviews --automatic --url https://store.example/ --merchant 'Shop'
.venv/bin/python -m reviews --manual --url https://store.example/ --merchant 'Shop' --review-url https://directory.example/shop
.venv/bin/python -m reviews --images --url https://store.example/ --merchant 'Shop' --screenshot-id my-review
```

* **Automatic** starts at the storefront and looks for review links and unique listings in up to two configured directories. A website alone can start a check. Supply a name for directory matching. External name matches need corroboration such as the linked official domain. Optional `--location`, `--address`, `--category`, `--seller-id` and `--product` narrow the identity check. Parent and subsidiary relationships require human confirmation.
* **Manual** accepts up to five review URLs. Both browser modes check each host and exact read-only path including redirects. The approved storefront root is implicit in automatic mode. Only the approved HTML is rendered in isolated Chromium. External CSS, images and scripts can be missing. A blocked or incomplete page leaves a gap.
* **Images** takes up to four [approved identifiers](../approved_review_images/README.md). OCR accepts clearly bounded, high-confidence English lines like `Review: My order never arrived.` Install Tesseract with English data (on macOS, `brew install tesseract`). macOS can also use Vision via Swift with Xcode Command Line Tools. On Linux install tesseract-ocr and tesseract-ocr-eng. The portable retry crops a review line and requires two matching high-confidence readings of an ambiguous initial without changing the original file. Vision is a macOS-only fallback. Fonts and trained data affect confidence across systems. Verify transcripts visually. Identity and capture date come from the operator.

For HTTP and MCP, use `mode`, `storefront_url`, `merchant_name` and optional identity fields in snake case. Supply `review_urls` or `screenshot_ids` as arrays for their respective modes.

## Evidence and limits

Each record links to an image, a pixel box (left, top, width, height) and a source. In [public URL mode](../investigation/README.md#public-url-mode), Mangrove records use `origin=api-text`. Their images are labeled local transcripts. Check the API response hash, subject and record ID for provenance. The CLI saves private results in `screenshots/reviews/{run_id}/`. Keep live text and images out of Git. Treat customer claims as unverified. A merchant reply alone cannot establish resolution.

The standalone collector allows six page visits, three redirects per visit, three viewports per page, nine screenshots total and 65 seconds. Optional `REVIEW_WEB_SEARCH=1` sends public search terms to Tavily for up to two queries. It uses keyless access unless `PRICING_SEARCH=tavily-free` and `TAVILY_API_KEY` are set. Check provider quotas first. Search results supply leads only. The specialist accepts no API reviews or snippets as browser evidence.

General counts exclude possible duplicates, unrelated products and targeted follow-ups. `summary.unique` includes targeted records, while `reviews.written_count` covers the general sample and stays null without evidence. Two adjacent 90-day windows need at least five dated reviews each from the same platform and source type. These are sample counts only.

English rules handle clause order, negation and reported resolutions. Sarcasm, attribution and paraphrases can still be misread. To try local citations, set `REVIEWS_LOCAL_MODEL=1` and `WEBSITE_LOCAL_MODEL` to an installed Ollama model. Up to two live browser reviews get ten seconds each. Each incident carries its own status, subject and supporting text. A model can add a missed incident only when the full sentence passes independent actor, action, context and attribution checks. Conflicting proposals go to human review. Check `method` on each record. Standalone review replays and OCR always use rules. The combined workflow can opt into local interpretation for browser evidence.

Run `.venv/bin/python -m reviews.evaluate` for the [labeled offline checks](../evaluation/results/README.md). OCR results can vary by platform and installed languages.
