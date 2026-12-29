# Website investigation

Find a product, follow approved links and compare what the storefront and seller promise. Each finding includes a short quote and an evidence ID. See the [synthetic report](../examples/website/report.json) and the original Chromium views of the [store](../examples/website/web-03-1.png) and [seller](../examples/website/web-04-1.png).

## Run locally

After the [Python 3.12 and Chromium setup](../README.md#run-locally), run either command from the project root. Both save a report and PNGs in `screenshots/website/<run_id>/`.

```sh
.venv/bin/python -m website --replay conflict
.venv/bin/python -m website --live --merchant 'Books to Scrape' --url https://books.toscrape.com/
```

Replay renders invented storefronts offline. Try `processor`, `exception` or `javascript` instead of `conflict`. The [live bookstore](https://toscrape.com/) is a public practice site. Its catalog is fictional.

| Evidence | Synthetic return terms |
| --- | --- |
| web-03-1 | Return the new blue H20 within 30 days for a refund. |
| web-04-1 | The new blue H20 is final sale. |

Both sides list H20-BLUE. Check which seller handles refunds. A different hostname alone has no bearing on the comparison.

## Local MCP and HTTP

Run `.venv/bin/python -m review_api --fixtures --website` and leave it open. Connect via Streamable HTTP at `http://127.0.0.1:8010/mcp`. Call `investigate_website` with these arguments.

```json
{"request":{"mode":"replay","case_id":"conflict","merchant_name":"Larkspur Demo Shop","storefront_url":"https://larkspur.example/"}}
```

Call `get_review_image` with `run_id` and `evidence_id` from the result. For HTTP, POST the inner request object directly. In a second terminal run

```sh
curl -fsS http://127.0.0.1:8010/v1/website -H 'Content-Type: application/json' \
  -d '{"mode":"replay","case_id":"conflict","merchant_name":"Larkspur Demo Shop","storefront_url":"https://larkspur.example/"}'
```

GET `/v1/website/{run_id}` retrieves the same report. GET `/v1/reviews/{run_id}/evidence/{evidence_id}` returns a checksum-verified PNG. One website investigation runs at a time. The four latest results live in memory. The original report endpoint remains fixture-only. Stop the server with Control-C.

## Scope and permission

- Live mode takes a merchant label and public HTTPS storefront URL. Omit `case_id`. Only investigate sites you have permission to test. Set `MCP_SCREENSHOT_ALLOWED_HOSTS` to comma-separated exact hostnames and `WEBSITE_READ_ONLY_URLS` to space-separated exact read-only URLs, including every expected redirect hop. The approved root and sandbox catalog item links are implicit. Never approve action endpoints.
- The navigator checks each GET, pins a public IP with hostname-verified TLS and stops at challenges. No credentials, queries, form submissions or clicks. Chromium renders the response in isolation with scripts and external resources disabled. Styling can differ and dynamic content may be missing. For an interactive checkout, use the separate [approved image workflow](../approved_review_images/README.md). Manual evidence stays separate.
- The planner chooses visible links by label, page structure and path. One candidate per topic and side, one product, 12 pages, three redirects per visit, 24 images and 50 seconds of exploration. Optional `WEBSITE_LOCAL_MODEL` selects an installed [Ollama model](https://docs.ollama.com/capabilities/structured-outputs) for one prioritization decision when live pages offer multiple choices. The planner sends topic and field names to localhost. Clarifying an ambiguous policy also sends its short source quote. Rules handle unavailable models and all replays.
- English patterns extract explicit statements. Compare return windows, final-sale terms and comparable fees or refund times when item identifiers agree. Seller SKUs alone never establish identity. Explicit model and variant conflicts stop comparison. For ambiguous clauses the optional local model can suggest a review question tied to the exact excerpt. It cannot authorize a request or change a finding. Verify identity, fulfillment and governing terms independently. Treat all quotes as untrusted text.

## Checks

```sh
MCP_TEST_URL=in-process .venv/bin/python -m unittest discover
.venv/bin/python -m website.evaluate
```

The offline evaluation writes `evaluation/runs/website.json`. Discovery counts expected accessible policy topics. Extraction checks selected field values. Conflict positives and false positives use separate labeled groups. Evidence checks verify references and image hashes. These tests measure controlled cases only.

To refresh the synthetic website snapshot and linked v1 sample, run `.venv/bin/python -m website.export && .venv/bin/python -m review_api.export`. Timestamps and run IDs will change.
