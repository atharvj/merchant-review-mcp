# Price investigation

After [setup](../README.md#run-locally), run `.venv/bin/python -m pricing --replay h20`. The CLI saves JSON and original PNGs under `screenshots/pricing/<run_id>/`. Try `single` for one seller, `tablet` for conflicting identifiers or `outage` for a failed search.

The [sample report](../examples/pricing/report.json) compares [USD 64](../examples/pricing/price-01.png) with [USD 98](../examples/pricing/price-02.png) and [USD 102](../examples/pricing/price-04.png). The [USD 39 unit](../examples/pricing/price-03.png) is refurbished. All four pages are synthetic.

## MCP and HTTP

Leave `.venv/bin/python -m review_api --fixtures --website --pricing` running. Connect to `http://127.0.0.1:8010/mcp` and call `investigate_prices` with

```json
{"request":{"mode":"replay","merchant_name":"Larkspur Demo Shop","storefront_url":"https://larkspur.example/","case_id":"h20"}}
```

Call `get_review_image` with the returned `run_id` and `evidence_id` such as `price-01`. HTTP takes the same request without the wrapper. In a second terminal run

```sh
curl -fsS http://127.0.0.1:8010/v1/prices -H 'Content-Type: application/json' \
  -d '{"mode":"replay","merchant_name":"Larkspur Demo Shop","storefront_url":"https://larkspur.example/","case_id":"h20"}'
```

GET `/v1/prices/{run_id}` retrieves the report. GET `/v1/reviews/{run_id}/evidence/{evidence_id}` retrieves an image. The server runs one specialist at a time and keeps four price reports in memory. Control-C stops it. Each product’s `pricing` object follows the shared v1 schema. Use `metrics` and `candidates` for exact decimal strings and individual decisions.

## Live access

Automatic mode sends public product search terms to a provider. No API key, payment or account is required. To try automatic game quote discovery, run

```sh
.venv/bin/python -m pricing --automatic --merchant Steam --url https://store.steampowered.com/ \
  --product https://store.steampowered.com/app/413150/ --product https://store.steampowered.com/app/367520/
```

- [CheapShark](https://apidocs.cheapshark.com/) resolves Steam app IDs to US store quotes. Use the returned `deal_link` for attribution when linking to an offer. The investigator never follows these redirects.
- [Little Bird](https://littlebirdelectronics.com.au/help/public-api) and [Pi Australia](https://piaustralia.com.au/help/public-api) provide catalog quotes. They [share an operator](https://piaustralia.com.au/help/supplier-ids).
- General web discovery uses [Tavily keyless search](https://docs.tavily.com/documentation/keyless). It may rate-limit requests. HTTP 429 stops search without a retry. Python callers can pass a different `Search` implementation to `await pricing.agent.investigate(request, provider=...)`.

For browser checks, replace the placeholder URLs below with **approved read-only pages** before running. Set these variables before starting the server for MCP or HTTP. Include each expected redirect. The approved storefront root is implicit.

```sh
export MCP_SCREENSHOT_ALLOWED_HOSTS=store.example,other.example
export WEBSITE_READ_ONLY_URLS='https://store.example/products/a https://other.example/products/a'
.venv/bin/python -m pricing --manual --merchant Store --url https://store.example/ \
  --product https://store.example/products/a --competitor https://other.example/products/a
```

Use `--automatic` without competitors to search. Supply up to three product URLs or omit them to try the first visible product link. Manual mode takes up to eight `--competitor` URLs. The equivalent request fields are `mode`, `merchant_name`, `storefront_url`, `product_urls`, `competitor_urls` and `threshold_percent`. Omit `case_id` for live work.

## Reading the result

- `origin` describes discovery. A manual URL still needs evidence. `source` distinguishes a lead, API quote, browser capture or unavailable page. API PNGs show raw responses. Replay uses offline HTML. Live Chromium renders approved HTML without scripts or external assets, so dynamic prices may be missing.
- Compare the visible price and title against JSON-LD. Contradictory identifiers, variants, condition, promotions or currencies can exclude a listing. Seller SKUs alone never establish identity. Seller deduplication uses names and known operators. Unreported ownership links can be missed.
- Two independent accepted sellers are required for a median. One permits only pairwise differences. Deviation is 100 × (merchant − median) / median. Item prices exclude shipping. Delivered differences require known shipping on both sides and exclude tax. There is no currency conversion.
- `--threshold 25` flags deviations of at least 25% in either direction for review. This illustrative default has no calibration against fraud data. No fraud judgment is made.
- Limits are two search queries per product, six external provider requests per run, eight candidates per product, 16 document visits and 75 seconds of investigation. An optional installed `WEBSITE_LOCAL_MODEL` can select a known identifier field for a refined query via local Ollama. Rules control permissions, arithmetic and matching. See `reasoning`, `searches`, `visits` and `gaps` for the decision trail.

[Reproduce the evaluation](../evaluation/results/README.md)
