# Merchant investigations

Follow the [installation steps](../README.md#run-locally). Run `.venv/bin/python -m investigation --replay refunds` or try `consistent`, `seller`, `blocked` or `outage`. Each replay runs real extraction against a shared set of fictional HTML documents.

## Frontend contract

See the [HTTP and MCP handoff](../docs/frontend.md) for schemas, lifecycle examples, authorization, report history, evidence and local proxy settings. [Read the generated report](../examples/investigation/README.md).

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

The website check runs first. Verified product destinations feed the pricing check. Reviews and pricing share one isolated browser and run concurrently with independent specialist limits. The service permits two master jobs, three browser slots and one active task per specialist. Each run allows 32 distinct document fetch attempts, a 210-second investigation budget and local cleanup. The local server persists v2 investigations and originals in a private workspace. Keep the server on loopback and private outputs out of Git.

Rules link scoped evidence, separate checkout sellers and recheck price comparisons. A missing seller match suppresses merchant-policy joins. Live review joins require a precise date within 180 days. A short sample cannot establish a trend, eligibility or causation. Similar names, ambiguous terms and uncertain OCR require human review.

Optional local planning and synthesis use an already installed Ollama model. Run `ollama list` and set `INVESTIGATION_MODEL` to the exact tag before starting. The planner picks from allowed actions. Synthesis chooses which supported relationship and question to lead with. Code validates evidence IDs and computes prices. Model failures fall back to deterministic output. Check `result.usage`, `plan`, `synthesis` and `decisions`. The master passes its model to the review interpreter for at most two browser accounts per review pass, including explicitly assisted synthetic replays. Standalone specialist settings remain separate. The model can connect two supported findings as an unverified question. An unavailable model leaves the rules in control. Per-lane counters distinguish attempts, completed inferences and accepted or rejected proposals. One inference can produce multiple proposals. Durations include availability checks and validation. Null tokens mean unavailable.

With Ollama running and `INVESTIGATION_MODEL` set, run `.venv/bin/python -m investigation.model_smoke` to check real local inference on one fictional billing sentence and a modified refund replay with that sentence in the browser. It records accepted proposals and fallback behavior in `evaluation/runs/model-smoke.json`. No model is downloaded.

Run `.venv/bin/python -m investigation.evaluate` for the [offline suite](../evaluation/results/README.md). Run `.venv/bin/python -m investigation.export` to regenerate synthetic schemas and examples. Neither command needs a model or credentials.
