# Merchant data sources

The public URL workflow separates storefront access, merchant feedback and product discovery. Search is enabled by default. Only submit public information. Use `--no-search` to disable provider calls. A search result never authorizes visiting its destination.

## Run a check

After [installation](../README.md#run-locally), try these from the repository root.

```sh
.venv/bin/python -m investigation --url https://www.ups.com/ --business-type service
.venv/bin/python -m investigation --url https://www.adafruit.com/product/4900
.venv/bin/python -m investigation --url https://www.bestbuy.com/ --product-identifier 'Logitech 910-006556'
```

The local HTTP endpoint `POST /v2/investigations/url` and MCP tool `investigate_url` use the same inputs. Enable them with `.venv/bin/python -m review_api --fixtures --master --public-web` on loopback. Existing reports remain readable.

- Use a shop URL for a merchant check or add `--product` for specific same-host products. Add `--merchant` for a name, `--review` for an approved source or `--competitor` for a manual comparison.
- Optional `product_identifier` (`--product-identifier`) guides search only. A manufacturer part number cannot prove what a seller offered. Use one product per hint.
- On supported marketplace domains, `seller_identifier` (`--seller-identifier`) targets seller feedback separately from platform complaints. A seller hint never transfers platform reviews to a seller. Product reviews stay separate from merchant accounts.
- Check `result.acquisition.execution` to see which specialists finished and `coverage` for counts. A finished check can have zero evidence. The existing run status still describes overall completeness.
- `acquisition.leads` holds up to 32 unverified search references and third-party quotes. Scope describes the search target. A provider response hash records provenance. It cannot establish accuracy or reconstruct a response. Original retailer screenshots and catalog records remain in the specialist reports. Search leads, snippets and quote-only prices never enter a verified median.

## Provider choices

**Tavily.** [Setup](../investigation/README.md#public-url-mode) is optional. [Basic search](https://docs.tavily.com/documentation/api-credits) costs one credit, with 1,000 free monthly and $0.008 per additional credit if separately enabled. The [free rate limit](https://docs.tavily.com/documentation/rate-limits) is 100 requests/minute. [Commercial applications](https://help.tavily.com/articles/5880393096-permitted-use-customer-applications) and [long-term retention](https://help.tavily.com/articles/1612400809-storing-caching-retaining-output) are supported subject to third-party rights. Leave paid usage off. Additional search volume does not establish stock or customer identity.

**SerpApi.** Optional. [Live evaluation across 11 targets](../evaluation/results/serpapi.md). [Create a Free account](https://serpapi.com/users/sign_up), keep billing off, and get the key from [Your Account](https://serpapi.com/manage-api-key). Use only after checking [terms](https://serpapi.com/legal) and rights for internal use and retention. The provider's [31-day search archive](https://serpapi.com/search-archive-api) does not settle downstream reuse rights. Reports persist locally. Keep review storage disabled unless approved.

```sh
.venv/bin/python scripts/provider_key.py
export MERCHANT_SERPAPI_FREE=1
.venv/bin/python -m investigation --url https://www.bestbuy.com/ --product-identifier 'Logitech 910-006556'
```

The hidden prompt writes a user-only file outside Git. A server process can instead receive `SERPAPI_KEY` from a secret manager with the same opt-in. The [account check](https://serpapi.com/account-api) requires an active free plan, zero monthly price and unused included searches. The adapter also checks the current hourly counter. No retries or pagination. [Free quota](https://serpapi.com/pricing) is was 250 searches/month on the tested account. At two searches per merchant that covers 125 merchants/month. A third search for Shopping reduces that to 83. Starter is $25 for 1,000 searches. The adapter refuses paid plans.

[Shopping](https://serpapi.com/google-shopping-api) returns US third-party quotes. A product identifier, extracted item name or descriptive product path can trigger one search. Marketplace listings need an explicit identifier when no item is available. Prices from these leads stay outside the verified median.

For eligible standalone domains with no written API sample or manual review source, [Maps](https://serpapi.com/google-maps-api) searches for the domain and optional location. Supply a street and city for chains. Only one matching website and branch in the returned results can trigger a second request for [reviews](https://serpapi.com/google-maps-reviews-api). The response must confirm the identifier, name and address. A match identifies a location, not a legal entity or the entire chain.

To select a branch manually, give `--maps-place-id` (place ID or Maps data ID), `--merchant` and `--location` (full address). Check its association with the domain yourself. Up to five written accounts are shown as local API transcripts. Purchases are unverified.

**Other options reviewed, no credentials used**

| Provider | Practical boundary |
| --- | --- |
| [DataForSEO](https://dataforseo.com/pricing/) | [Register](https://app.dataforseo.com/) for $1 trial credit. $50 minimum top-up afterward. [Google reviews](https://dataforseo.com/pricing/business-data/google-reviews-api) uses paid asynchronous tasks, depth and lookup surcharges. [Task results](https://docs.dataforseo.com/v3/business_data/google/reviews/task_get/) available 30 days. [Commercial terms](https://dataforseo.com/help-center/quick-answers-to-frequently-asked-legal-questions) require a separate rights review for redistribution. No integration enabled. |
| [eBay Browse](https://developer.ebay.com/api-docs/buy/browse/basics/overview.html) | Production approval and [additional Buy license](https://developer.ebay.com/develop/api/buy/api_call_limits) required. [Display freshness](https://developer.ebay.com/support/api-license-agreement) limits listings to six hours and other content to 24 hours. Static evidence history needs separate review. |
| [Trustpilot Data Solutions](https://developers.trustpilot.com/data-solutions-get-started/) | Insights supports business reviews. Commercial access, price and quota require provider confirmation. [Refresh displayed data daily](https://developers.trustpilot.com/ds-caching-best-practices) and [mirror deletions every 28 days](https://developers.trustpilot.com/data-solutions-how-to/). |
| [Other free sources](public-web.md#source-choices) | Little Bird provides retailer records. CheapShark provides game quotes with mandatory deal links. Mangrove supplies independent opinions matched by subject. |

## Earlier live checks before SerpApi

Eight selected targets, including assisted product searches. One run per target counted. Development probes and repeat checks excluded. Seven specialist-orchestrated runs plus one additional service check through the dashboard. No paying accounts. This is a diagnostic sample.

| Target | Observed outcome |
| --- | --- |
| Amazon, Best Buy, Allbirds | Search leads only. Unknown seller, territory and variant matches excluded. |
| Adafruit | Browser-confirmed USD 9.95. No accepted competitor. |
| Little Bird | AUD 33.40. Confirmed part number, currency, amount and stock against the catalog API. |
| Steam | Two CheapShark quotes. No direct seller verification. |
| Proton, UPS | Three independent written accounts across the two domains. No purchase verification. |

The eight runs used 15 keyed basic searches. At this mix, 1,000 merchants would need about 1,875 credits. With 1,000 included and hypothetical pay-as-you-go pricing, the difference is $7, excluding infrastructure. No such spending was enabled. Neither SerpApi documentation examples nor search snippets count as live merchant evidence.
