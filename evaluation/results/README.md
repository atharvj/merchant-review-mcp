# Offline browser evaluation

Run on macOS with Python 3.12.2 and Playwright 1.64.1 Chromium at [32366f7](https://github.com/atharvj/merchant-review-mcp/commit/32366f79ccdb42b1b3493024cadbbac9faf5422d). These are labeled synthetic cases. They measure the implementation on the included examples only.

| Suite | Passed | Measured checks | Time |
| --- | ---: | --- | ---: |
| Regression | 112/112 | Unit and integration tests | 49.49 s |
| [Website](website.json) | 41/41 | 233/233 expected topics, 13/13 selected fields, 718/718 evidence references | 48.60 s |
| [Pricing](pricing.json) | 29/29 | 28/28 products found, 128/128 visible prices extracted and linked to evidence | 27.69 s |

Website comparison detected all 15 expected conflicts and flagged none of the other 26 cases. Evidence checks verify references, excerpts and PNG checksums. They do not grade visual quality.

Pricing precision and recall were each 32/32 on accepted matches. All 35 variant and identity mismatches stayed out of the comparison. Both duplicate sellers were excluded. All 12 numeric comparisons and 17 abstentions matched [the labels](../../pricing/labels.json). The service case has no product. The 53 simulated search queries made zero provider calls and cost $0.

After [setup](../../README.md#run-locally), run from the repository root. No server or account is needed.

```sh
.venv/bin/python -m unittest discover
.venv/bin/python -m website.evaluate
.venv/bin/python -m pricing.evaluate
```

The four regression cases cover negated stock, conflicting pack sizes, installment amounts and newsletter offers. Each runs the same browser path as the original speaker example.

Fresh JSON goes to `evaluation/runs/`. Compare counts and failures, allowing for timing differences.
