# Live acquisition checks

December 31, 2026 – January 1, 2027 UTC · macOS · Python 3.12 · $0 in service charges

**No automatic run established a two-seller comparison.** The review specialist found credible accounts in a separate sample selected for known coverage. The unseen URL runs found none. A missing review or a missing price is an evidence gap.

[62 runs](acquisition.csv) · [Review audit](coverage.json) · [Source access and costs](../../docs/public-web.md#source-choices) · [Previous study](live.md)

## Automatic URL runs

Each run received only an HTTPS URL with discovery enabled. The runner uses the same request expansion, agent and evidence writer as the CLI. No supplied competitor or directory links, keys or local model. The two groups used different revisions and different sites. Their rates do not establish a causal improvement.

| Separate cohorts | Sites | Website observed | Any external provider | General search | Search results | Verified comparisons | Independent accounts |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| [First registration](https://github.com/atharvj/merchant-review-mcp/commit/663a8d5d5958220e131d8d948966c72fcaa6bd2e), IDs 23–32 | 10 | 2 | 2 | 2 | 20 | 0 | 0 |
| [Second registration](https://github.com/atharvj/merchant-review-mcp/commit/52371ead4f6ed3ca902ccf500159adeeaa9108a5), IDs 53–62 | 10 | 5 | 7 | 5 | 50 | 0 | 0 |

For a consistent secondary denominator, eligibility means at least one storefront or policy visit recorded as observed. External discovery ran on 2/2 and 5/5 such sites, versus 2/10 and 7/10 overall. Independent accounts and complete cross-source investigations were 0/10 in each group and 0/2 and 0/5 among eligible sites. No unambiguous merchant offer was established in either group, so a comparison rate among price-eligible items is undefined. All 70 web results were review leads.

| IDs | Identity and evidence check |
| --- | --- |
| 23–27, 29, 31–32 | Identity unconfirmed. Four denials, two unavailable robots files, one terms restriction and one oversized response. |
| 28, 30 | Manning and ZSA matched. The book had multiple formats and prices. ZSA supplied return terms without a single priced item. |
| 53 | Parallax matched on the storefront. The product returned 404. Terms stopped further page access. |
| 54, 60–62 | Mullvad, Migadu, CircuitMess and Kagi matched at the brand level. Policy evidence varied. Navigation dominated some frames. Marketing headings at Mullvad and Kagi did not establish products. |
| 55–58 | Identity unconfirmed. Robots unavailable, login, schedule and terms restrictions respectively. |
| 59 | Stripe Press redirected out of scope. The inferred label “Press” was inadequate. |

These are brand checks, not legal-entity verification. The CSV counts unique requested page URLs and those with HTTP hops. GET totals also include policy and asset requests. Web results are raw leads before filtering. Topic codes are extracted signals. File counts verify checksums, not readability. No cross-source relationship was supported.

## Development and specialist checks

- **Retailer pages, 11–22.** Four usable price extractions, three in stock. Forty competitor candidates. Other runs had conflicting names or brands, multiple prices or no visible offer. ID 22 was intended as an Arduino Uno but the page actually showed an Adafruit METRO 328. It was excluded. IDs 11 and 14 exposed a table-cell parsing problem. One competitor page displayed an MPN where the parser expected money. The revised parser rejects that pattern.
- **Retailer API, 36–45 and 49–52.** Thirteen in-stock prices from 14 attempts, including ten with a valid GTIN or manufacturer part number. The long path at 37 failed URL validation before a provider call. The two batches produced 64 and 21 candidate listings. Across them, 12 candidate pages had a captured amount and currency without extraction errors. Several were different products or repeated sellers. All failed at least one comparison check. For example, the QT Py RP2040 had an AUD 22.70 catalog offer and a USD 9.95 store page. The four regional queries included a market hint. No conversion or accepted pair.
- **Third-party quotes, 1–10.** Ten distinct Steam app IDs produced 19 other-store quotes. Three games had a two-store quote sample. No direct seller verification. Follow the returned CheapShark deal links in private results.
- **Known merchants, 33–35.** Three one-URL runs returned four distinct directory texts. Three met the manual experience rubric. One was general shopping advice. The initial Proton website frame contained compressed bytes and is invalid. After bounded decompression the terms check stopped browsing. Two independent API records remained available. The CSV preserves the original run.
- **Supplemental product URLs, 46–48.** All three yielded a merchant price. Little Bird returned a pending/challenge page and the separate public catalog provided AUD 33.40. Pololu and Adafruit displayed USD 5.49 and USD 9.95. Nineteen candidates, zero accepted. These were familiar sellers.

## Review audit

[42 subjects](../coverage.csv) were selected from Mangrove for existing written coverage. The domain group used exact origins. The assisted group supplied a business name and coordinates and required a normalized name match within 30 metres. These are independent published opinions. Purchase history, author independence and allegations remain unverified.

| Method | Subjects | API records | Distinct included texts | Accounts after inspection | Merchants with accounts |
| --- | ---: | ---: | ---: | ---: | ---: |
| Domain | 13 | 15 | 12 | 9 | 8 |
| Assisted location | 29 | 29 | 28 | 26 | 26 |

Of 44 returned records, three were filtered before transcription, including two declared affiliations. All 41 private transcript checksums passed. One near-duplicate was flagged and confirmed. The 40 remaining texts matched the supplied subjects. Five lacked enough experience detail, leaving **35/40 (87.5%)** across 34 merchants. A subject match alone does not prove a transaction. There is no estimate of directory-wide recall.

A single manual review coded explicit adverse experiences, including service, price, condition and delivery problems. Reapplying the deterministic rules to 35 qualifying accounts produced 6 true positives, 9 misses, 20 true negatives and 0 false positives. Precision was 100% on six flags, recall 40%, accuracy 74.3%. This is development data used during rule refinement. One optional local-model check added no validated finding. No model benchmark was run.

## Reproduce

After [installation](../../README.md#run-locally), use a fresh checkout. Check permissions first. Live results change. Keep raw files private. Existing acquisition rows are protected against overwrites.

```sh
unset PRICING_SEARCH TAVILY_API_KEY INVESTIGATION_MODEL
for group in quotes product unseen development retailer second regional validation
do
  .venv/bin/python -m evaluation.acquisition "$group" || break
done
.venv/bin/python -m evaluation.summarize_acquisition
.venv/bin/python -m evaluation.coverage
.venv/bin/python -m evaluation.audit_coverage
```

The summary is written to `evaluation/runs/acquisition.csv`. Inspect each private transcript alongside its subject and record. Fill `evaluation/runs/coverage/judgments.csv` with `experience`, `complaint`, `duplicate`, `different` or `unclear`, then rerun the last command. The shared data contains aggregate decisions only. See the [offline checks](README.md) for deterministic regressions.
