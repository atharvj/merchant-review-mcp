# Merchant investigations

Follow the [installation steps](../README.md#run-locally). Run `.venv/bin/python -m investigation --replay refunds` or try `consistent`, `seller`, `blocked` or `outage`. Each replay runs real extraction against a shared set of fictional HTML documents.

## Frontend contract

See the [HTTP and MCP handoff](../docs/frontend.md) for schemas, lifecycle examples, authorization, report history, evidence and local proxy settings. [Read the generated report](../examples/investigation/README.md).

## Public URL mode

See [provider access and evidence coverage](../docs/provider-access.md) for product and seller hints, optional Maps reviews and search limits. [See live results and gaps](../evaluation/results/serpapi.md).

Use Python 3.12 and install Chromium as shown in the [README](../README.md#run-locally). No server, account or domain registration is needed for the CLI.

```sh
.venv/bin/python -m investigation --url "https://www.adafruit.com/product/3400"
```

The command prints an analyst summary and the path to `run.json` and the original images. On macOS, open the printed directory in Finder. Evidence IDs in the summary match filename suffixes. A partial result keeps the pages that worked.

- Add `--merchant "Store Name"` and `--location "City, State"` to disambiguate a listing. A hostname is a label, not proof of the legal seller.
- Add `--product URL` up to three times on the same host. Use `--business-type service` or `subscription` if physical price comparison does not apply.
- Supply `--competitor URL` up to eight times or `--review URL` up to five times to replace discovery for that specialist. Mark these investigations as manually assisted.
- Add `--model "installed-tag"` to use an existing local Ollama model. By default the CLI uses deterministic rules unless `INVESTIGATION_MODEL` is configured.

**Access and privacy.** Use public pages you have permission to investigate. The default sends public search terms (merchant, location or product details) to [Exa](https://docs.exa.ai/reference/exa-mcp) and falls back to [Tavily](https://docs.tavily.com/documentation/keyless). The [Mangrove API](https://docs.mangrove.reviews/) can receive a merchant domain. For a specific public branch, supply its exact name and `--location "latitude,longitude"` in decimal degrees. This counts as assisted. Keep personal data, secrets and signed links out of inputs. Use `--no-search` to disable external providers. Eligible storefront pages and linked sources can still be visited.

**Optional key.** On [Tavily](https://app.tavily.com/), sign up for the free plan, leave pay-as-you-go disabled and copy an API key from the dashboard. In the same zsh terminal run

```sh
read -rs 'TAVILY_API_KEY?Tavily key (hidden) '
export TAVILY_API_KEY PRICING_SEARCH=tavily-free
.venv/bin/python -m investigation --url "https://www.adafruit.com/product/4900"
unset TAVILY_API_KEY PRICING_SEARCH
```

Press Return after pasting the hidden key. This opts into Tavily first, then Exa. A configured key uses account credits. The process cannot verify your balance. Missing keys fall back to public search. Provider diagnostics contain service names, counts and failure codes. A lead requires separate verification.

Only HTTPS domains on the standard port are eligible. Tracking tags and fragments are removed. Common item selectors such as `variant`, `sku`, `size` and `color` survive. Unsupported paths, repeated selectors and unknown parameters are rejected. Keep selectors when copying a product link. A variant that cannot be verified stays out of comparisons.

[How public rendering works](../docs/public-web.md) · [Live evaluation](../evaluation/results/acquisition.md) · [HTTP and MCP](../docs/frontend.md#public-url-investigations)

## Live configuration

This section describes the existing restricted mode. It remains separate from `--url`.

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

The website check runs first. Verified product destinations feed the pricing check. Reviews and pricing share one isolated browser and run concurrently with independent specialist limits. The service permits two master jobs, three browser slots and one active task per specialist. Restricted mode allows 32 distinct document fetch attempts. Public mode has its own [per-run limits](../docs/public-web.md). Both have a 210-second investigation budget plus local cleanup. The local server persists v2 investigations and originals in a private workspace. Keep the server on loopback and private outputs out of Git.

Rules link scoped evidence, separate checkout sellers and recheck price comparisons. A missing seller match suppresses merchant-policy joins. Live review joins require a precise date within 180 days. A short sample cannot establish a trend, eligibility or causation. Similar names, ambiguous terms and uncertain OCR require human review.

Optional local planning and synthesis use an already installed Ollama model. Run `ollama list` and set `INVESTIGATION_MODEL` to the exact tag before starting. The planner picks from allowed actions. Synthesis chooses which supported relationship and question to lead with. Code validates evidence IDs and computes prices. Model failures fall back to deterministic output. Check `result.usage`, `plan`, `synthesis` and `decisions`. The master passes its model to the review interpreter for at most two browser accounts per review pass, including explicitly assisted synthetic replays. Standalone specialist settings remain separate. The model can connect two supported findings as an unverified question. An unavailable model leaves the rules in control. Per-lane counters distinguish attempts, completed inferences and accepted or rejected proposals. One inference can produce multiple proposals. Durations include availability checks and validation. Null tokens mean unavailable.

With Ollama running and `INVESTIGATION_MODEL` set, run `.venv/bin/python -m investigation.model_smoke` to check real local inference on one fictional billing sentence and a modified refund replay with that sentence in the browser. It records accepted proposals and fallback behavior in `evaluation/runs/model-smoke.json`. No model is downloaded.

Run `.venv/bin/python -m investigation.evaluate` for the [offline suite](../evaluation/results/README.md). Run `.venv/bin/python -m investigation.export` to regenerate synthetic schemas and examples. Neither command needs a model or credentials.
