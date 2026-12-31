# Public merchant checks

December 31, 2026 UTC · macOS arm64 · Python 3.12 · Playwright Chromium · $0 in service charges

[Targets](../live_targets.csv) · [Sanitized observations](live.csv) · [Local runner](../live.py) · [Offline benchmarks](README.md)

**15 of 36 targets supplied useful website evidence.** Nine candidate listings in the selected runs yielded zero independently verified equivalent offers. One business supplied written first-party testimonials. No run combined a supported price comparison with website and independent review evidence.

| Group | Targets | Useful website | Policy excerpts | Correct item title | Comparable sellers | Independent accounts |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Development | 15 | 6 | 6 | 3 | 0 | 0 |
| Supplemental | 12 | 5 | 4 | 1 | 0 | 0 |
| Original holdout | 5 | 2 | 2 | 1 | 0 | 0 |
| Additional unseen | 4 | 2 | 2 | 0 | 0 | 0 |

## What worked and what failed

- Adafruit returned a Raspberry Pi Zero W, $15, out of stock. Three automatic leads failed at visible price, linked terms and robots checks respectively. A separate SparkFun page also showed an unavailable item and several visible prices. Neither supported a market estimate.
- Basecamp returned 11 images through the local MCP client. Their checksums matched the HTTP bytes. Three screenshots supported 15 included customer testimonials across two first-party pages. A prior model-assisted pass counted 35 with earlier quote boundaries. These overlap and are never added together. Neither sample represents independent feedback.
- StickerApp returned text but 14 white frames during development. A pixel check now discards those frames. Nine script-rendering attempts on the follow-up did not produce usable evidence.
- The original holdout produced shipping evidence at Pololu and subscription terms at Buttondown. The parser missed a tiered unit price. A testimonial link did not yield qualifying text. Blackwell's had no usable robots response. [Darn Tough](https://darntough.com/policies/terms-of-service) and [Baratza](https://www.baratza.com/en-us/legal/terms-of-use-and-sale) were excluded on policy grounds.
- Other mistakes included shortening a brand to its host label, mistaking a category for a product and treating packing instructions as a return policy. Selected rows retain those failures. Later link filters have not been rescored on the holdout.

## How to read the CSV

The [original 15 and five holdouts](https://github.com/atharvj/merchant-review-mcp/commit/fbe0224e4cfa54cc94a3645d89e8b5f71816437a) were recorded before implementation. Eight initial access stops are included with no invented timing. Twelve [additional targets](https://github.com/atharvj/merchant-review-mcp/commit/5c63e5a3900f5f67016386d40450d5aa0b1d5667) broadened coverage. Four [reserve targets](https://github.com/atharvj/merchant-review-mcp/commit/5620c54a7b25d4d4a72d2cc28ebc0d43a6add5b8) supplemented the original holdout after terms checks. All nine unseen cases used the same browser implementation. No holdout was retried for a higher score.

Filter `selected=1` for one observation per URL. The other ten rows preserve earlier diagnostics. Results span development versions and search settings. This is a feasibility study, not a uniform accuracy benchmark. The runner excluded other target merchants from discovery. Previously stopped sources were also excluded from the final search check. No manually chosen competitor or review URL contributed to the table.

The first keyless provider returned 429. [Exa keyless search](https://docs.exa.ai/reference/exa-mcp) later returned leads and also had an availability stop. Search was disabled for supplemental no-search checks and the unseen groups, so these groups evaluate site navigation and linked evidence only. `mode=local-model` marks optional on-device assistance. Among selected observations, six enabled external discovery, 21 ran automatically with search off, one used a local model without search and eight stopped in preflight. No credentials or paid inference were used.

Each saved report was validated against its image hashes. Product, review and policy frames were sampled visually against the recorded claims. Useful means at least one substantive product, policy, billing or order-support observation survived inspection. Menus, generic footers, ratings alone, empty images and search results do not qualify. `policy_excerpt_scopes` describes page topics with extracted text, not verified legal interpretations. `merchant_label` scores the observed store label, not legal ownership. `product_label` concerns titles only. Review leads include false positives. Zeros describe evidence obtained, never the absence of customer complaints. Timing excludes manual review.

## Repeat an eligible check

After [installation](../../README.md#run-locally), check current permissions and choose a row number from the manifest, starting at 1 after the header.

```sh
.venv/bin/python -m evaluation.live local-check 1
```

Use a fresh label for each batch. Add `--no-search` to omit provider calls. Keep local logs under `evaluation/runs/` and images under `screenshots/master/` private. Live pages, prices, access rules and search quotas change. Manually review new results before scoring.
