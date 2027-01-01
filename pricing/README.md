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

GET `/v1/prices/{run_id}` retrieves the report. GET `/v1/reviews/{run_id}/evidence/{evidence_id}` retrieves an image. The server limits each specialist independently and keeps four price reports in memory. Control-C stops it. Each product’s `pricing` object follows the shared v1 schema. Use `metrics` and `candidates` for exact decimal strings and individual decisions.

## Live access

Automatic mode sends public product search terms to a provider. The default providers need no account. To try automatic game quote discovery, run

```sh
.venv/bin/python -m pricing --automatic --merchant Steam --url https://store.steampowered.com/ \
  --product https://store.steampowered.com/app/413150/ --product https://store.steampowered.com/app/367520/
```

- [CheapShark](https://apidocs.cheapshark.com/) resolves Steam app IDs to US store quotes. Use the returned `deal_link` for attribution when linking to an offer. The investigator never follows these redirects.
- [Little Bird](https://littlebirdelectronics.com.au/help/public-api) and [Pi Australia](https://piaustralia.com.au/help/public-api) provide read-only product data. For a single variant the product handle, timestamp and API response hash support retailer verification. The detailed comparison retains these fields even when the legacy image-only projection has no evidence ID. They [share an operator](https://piaustralia.com.au/help/supplier-ids).
- The standalone pricing CLI uses [Tavily keyless search](https://docs.tavily.com/documentation/keyless). It may rate-limit requests. HTTP 429 stops search without a retry. Python callers can pass a different `Search` implementation to `await pricing.agent.investigate(request, provider=...)`.

If keyless search is rate-limited, [create a free Tavily key](https://app.tavily.com/) and leave paid usage disabled. Use the following in a private zsh session before starting the server or CLI. The key goes only to Tavily. A key increases search capacity and grants no retailer permissions.

```sh
read -rs 'TAVILY_API_KEY?Tavily key (hidden) '
export TAVILY_API_KEY PRICING_SEARCH=tavily-free
```

### Approving listings

Review `pending_urls` in the saved report. Confirm the site permits the intended access. For a one-off listing, allow the hostname and set `WEBSITE_READ_ONLY_URLS` to the exact space-separated URLs, including redirects. The approved storefront root is implicit. Replace these placeholder addresses before use.

```sh
export MCP_SCREENSHOT_ALLOWED_HOSTS=store.example,other.example
export WEBSITE_READ_ONLY_URLS='https://store.example/products/a https://other.example/products/a'
.venv/bin/python -m pricing --manual --merchant Store --url https://store.example/ \
  --product https://store.example/products/a --competitor https://other.example/products/a
```

For a permitted catalog, you can also approve a narrow pattern. Existing exact approvals remain in effect. Both the hostname list and a matching path are required. These are server-side settings. Restart the server or rerun the CLI after changing them.

```sh
export MCP_SCREENSHOT_ALLOWED_HOSTS=store.example,other.example
export PRICING_CATALOGS='{"store.example":["/products/{slug}"],"other.example":["/books/{isbn}"]}'
```

Use a [supported route](registry.py) and a single `{slug}`, numeric `{id}` or 13-digit `{isbn}`. Wildcards, query strings, nested paths and action links are excluded. Redirects repeat all checks.

Use `--automatic` without competitors to search. Supply up to three product URLs or omit them to prefer the first approved product link. Manual mode takes up to eight `--competitor` URLs. The equivalent request fields are `mode`, `merchant_name`, `storefront_url`, `product_urls`, `competitor_urls` and `threshold_percent`. Omit `case_id` for live work.

## Reading the result

Read `funnel` to see how far candidates got. A relevant link or title still needs verification. The browser counts cover competitor pages only. Check `visits` for merchant requests.

`metrics` accepts verified retailer pages and exact, single-variant official retailer records. The separate `api_only` median requires two other stores in one CheapShark response with the same game ID, Steam app, title and currency. These are US quotes. Checkout terms and store ownership remain unverified. [Operator images](../approved_review_images/README.md) stay outside both calculations.

- `origin` records discovery via a retailer (`retail-catalog`), comparison service (`cheapshark`), web search or manual URL. `source` distinguishes leads, API quotes, browser captures and unavailable pages. A catalog record can be verified without an image. Where available, CheapShark PNGs show the provider response. Dynamic prices can be missing in offline rendering.
- Compare the visible price and title against JSON-LD. Contradictory identifiers, variants, condition, promotions or currencies can exclude a listing. Seller SKUs alone never establish identity. Seller deduplication uses names and known operators. Unreported ownership links can be missed.
- Two independent accepted sellers are required for a median. One permits only pairwise differences. Deviation is 100 × (merchant − median) / median. Item prices exclude shipping. Delivered differences require known shipping on both sides and exclude tax. There is no currency conversion.
- `--threshold 25` flags deviations of at least 25% in either direction for review. This illustrative default has no calibration against fraud data. No fraud judgment is made.
- Limits are two search queries per product, six web discovery calls per specialist (public URL mode budgets catalog calls separately), eight candidates per product, 16 document visits and 75 seconds of investigation. An optional installed `WEBSITE_LOCAL_MODEL` can select a known identifier field for a refined query via local Ollama. Rules control permissions, arithmetic and matching. See `reasoning`, `searches`, `visits` and `gaps` for the decision trail.

[Reproduce the evaluation](../evaluation/results/README.md)
