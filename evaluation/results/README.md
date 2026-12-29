# Offline evaluation

[Implementation](https://github.com/atharvj/merchant-review-mcp/commit/b53f1d2f953b9272bcec956af43b6eab2db67e26) tested on macOS with Python 3.12.2, Playwright 1.64.1 Chromium, Tesseract 5.5.1 and Apple Vision. All scenarios use synthetic data. The scores apply only to the included examples.

| Suite | Passed | Checks | Time |
| --- | ---: | --- | ---: |
| Regression | 121/121 | Unit and integration tests | 49.02 s |
| [Website](website.json) | 41/41 | 233/233 topics, 13/13 fields, 718/718 evidence references | 44.07 s |
| [Pricing](pricing.json) | 29/29 | 28/28 products, 128/128 visible prices with evidence | 22.53 s |
| [Reviews](reviews.json) | 33/33 | 39/39 category sets, 39/39 resolution decisions, 39/39 evidence checks | 16.24 s |

**Website** found 15/15 expected conflicts and flagged none of the other 26 cases.

**Pricing** matched 32/32 eligible offers with no false matches, excluded 35/35 variant and identity mismatches and both duplicate sellers. All 12 comparisons and 17 abstentions matched the [labels](../../pricing/labels.json). The 53 search queries were simulated.

**Reviews** ran 30 browser scenarios and three approved-image scenarios against [separate labels](../../reviews/labels.json). Discovery, identity and duplicate counts matched in all 33, including 11 cases with no eligible sample. Exact text precision and recall were both 39/39. There were no false acceptances and 0/46 unsupported citations. Evidence checks test references, boxes and checksums. They cannot establish visual quality, the truth of a complaint or accuracy on unseen websites.

After [setup](../../README.md#run-locally), run from the repository root. The [image cases](../../reviews/README.md#permitted-sources) need local OCR. An uncertain pronoun in one image needed Vision on this Mac. Other OCR installations can give different results.

```sh
MCP_TEST_URL=in-process .venv/bin/python -m unittest discover
.venv/bin/python -m website.evaluate
.venv/bin/python -m pricing.evaluate
.venv/bin/python -m reviews.evaluate
```

Results go to `evaluation/runs/`. Timing varies. The suites require no separate server, paid service or language model calls and cost $0 in provider fees.
