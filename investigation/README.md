# Merchant investigations

Follow the [installation steps](../README.md#run-locally). Run `.venv/bin/python -m investigation --replay refunds` or try `consistent`, `seller`, `blocked` or `outage`. Each replay runs real extraction against a shared set of fictional HTML documents.

## Frontend contract

Start `.venv/bin/python -m review_api --fixtures --master` in one terminal. In a second terminal, from the repository root, run

```sh
base=http://127.0.0.1:8010/v2/investigations
id=$(curl -fsS "$base" -H 'Content-Type: application/json' -d @examples/investigation/request.json | .venv/bin/python -c 'import json,sys;print(json.load(sys.stdin)["run_id"])')
curl -fsS "$base/$id" | .venv/bin/python -m json.tool
```

| Operation | HTTP | MCP |
| --- | --- | --- |
| Start | POST /v2/investigations → 202, Location | `start_investigation` |
| Progress or result | GET /v2/investigations/{run_id} | `get_investigation` |
| Original bytes | GET /v2/investigations/{run_id}/evidence/{evidence_id} | `get_review_image` |
| Cancel | DELETE /v2/investigations/{run_id} | `cancel_investigation` |

HTTP accepts the [request](../examples/investigation/request.json) directly. Wrap it in `{"request": …}` for MCP at `http://127.0.0.1:8010/mcp`. Supply IDs as named arguments for the other tools. Stop the server with Control-C.

[Input schema](../examples/investigation/request.schema.json) · [Run schema](../examples/investigation/run.schema.json) · [Queued](../examples/investigation/queued.json) · [Completed](../examples/investigation/run.json)

Poll about once per second during `queued` or `running`. Render `progress` by specialist. Both `completed` and `partial` have a report. A completed investigation can still have limited samples. Show missing coverage explicitly. A `failed` or `cancelled` run has no report. Invalid input returns 422, unavailable capacity or disabled live access 503, pending evidence 409 and absent or evicted IDs 404.

Use `result.evidence` keys for image retrieval. Specialist-local keys map through `specialist` and `local_id`. The example files use local IDs. Check SHA-256 against the original bytes. Render all merchant text as untrusted plain text. Display customer allegations, API quotes, price comparisons and suggested questions separately. Use decimal strings for prices.

Branch on `schema_version`. Named v1 fixtures retain their format. With `--master --live`, live requests to `start_review` or POST /v1/reviews return v2 runs, also available through `get_review`. New clients should use v2. For replay provenance use the outer `request.mode` and `result.environment`. Nested specialist modes describe which extraction path processed the offline inputs.

## Live configuration

Use the CLI with `.venv/bin/python -m investigation --live request.json` or add `--live` to the master server command. Supply a merchant name and HTTPS storefront. For example, replace the reserved example names with approved sources.

```json
{"mode":"live","merchant_name":"Example Shop","storefront_url":"https://shop.example/","location":"Oak Hill","product_urls":["https://shop.example/item"],"review_urls":["https://directory.example/shop"]}
```

```sh
export MCP_SCREENSHOT_ALLOWED_HOSTS=shop.example,directory.example
export WEBSITE_READ_ONLY_URLS='https://shop.example/item https://directory.example/shop'
```

Set approvals before launch. Every host and exact document path needs approval except the root of an approved storefront. Redirects undergo the same checks. The master uses exact approvals even for product links. Chromium renders the returned HTML with remote assets and scripts disabled. JavaScript-only offers, missing styles and rate limits can leave incomplete evidence.

* Add `competitor_urls` for manual comparisons. Set `INVESTIGATION_SEARCH=1` to opt into the [pricing providers](../pricing/README.md#live-access). Review search has its own [directory and Tavily settings](../reviews/README.md#permitted-sources). Search terms leave the machine when enabled. Check provider quotas before use.
* Supply `seller_review_url` for a separate checkout-seller check or `screenshot_ids` for [operator-approved images](../approved_review_images/README.md). One additional evidence pass is allowed. Separate samples stay out of general counts.
* For a service or subscription without standardized items use `business_type` of `service` or `subscription`. Observed or supplied products can still trigger pricing.

## Execution and limitations

The website check runs first. Verified product destinations feed the pricing check. Reviews and pricing share one isolated browser and run concurrently with independent specialist limits. The service permits two master jobs, three browser slots and one active task per specialist. Each run allows 32 distinct document fetch attempts, a 210-second investigation budget and local cleanup. The last four master jobs own their evidence separately from specialist caches. All server state is local and temporary. Keep the server on loopback and private outputs out of Git.

Rules link scoped evidence, separate checkout sellers and recheck price comparisons. A missing seller match suppresses merchant-policy joins. Live review joins require a precise date within 180 days. A short sample cannot establish a trend, eligibility or causation. Similar names, ambiguous terms and uncertain OCR require human review.

Optional local planning and synthesis use an already installed Ollama model. Run `ollama list` and set `INVESTIGATION_MODEL` to the exact tag before starting. The planner picks from allowed actions. Synthesis chooses which supported relationship and question to lead with. Code validates evidence IDs and computes prices. Model failures fall back to deterministic output. Check `result.usage`, `plan`, `synthesis` and `decisions`. The [review specialist](../reviews/README.md) has separate incident interpretation settings.

With Ollama running and `INVESTIGATION_MODEL` set, run `.venv/bin/python -m investigation.model_smoke` to check real local inference on one fictional billing sentence and the full refund replay. It records accepted proposals and fallback behavior in `evaluation/runs/model-smoke.json`. No model is downloaded.

Run `.venv/bin/python -m investigation.evaluate` for the [offline suite](../evaluation/results/README.md). Run `.venv/bin/python -m investigation.export` to regenerate synthetic schemas and examples. Neither command needs a model or credentials.
