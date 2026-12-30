# Offline evaluation

These results come from a clean macOS checkout with Python 3.12.2, Playwright 1.64.1 Chromium and Tesseract 5.5.1. The labeled scenarios are synthetic. Their scores measure only these examples.

| Suite | Passed | Checks | Time |
| --- | ---: | --- | ---: |
| Regression | 130/130 | Unit and integration tests | 65.69 s |
| [Website](website.json) | 41/41 | 233/233 topics, 13/13 fields, 718/718 evidence references | 57.02 s |
| [Pricing](pricing.json) | 29/29 | 28/28 products, 128/128 visible prices with evidence | 29.79 s |
| [Reviews](reviews.json) | 33/33 | 39/39 category sets and 39/39 resolution decisions | 17.74 s |
| [Master](master.json) | 16/16 | 47/47 specialist executions, 185/185 original images verified | 18.77 s |

**Website** found 15/15 expected conflicts with zero false positives in 26 other cases. **Pricing** precision and recall were both 32/32, with 0/35 incorrect variants accepted, 2/2 duplicate sellers excluded, 12/12 numeric comparisons and 17/17 abstentions correct. [Pricing labels](../../pricing/labels.json)

**Reviews** used 30 browser and three image cases. Exact extraction precision and recall were 39/39, with 0/46 unsupported citations. The [incident regressions](../../tests/test_incidents.py) also exercise nine review statements and the combined five-review sample. Local OCR now retries ambiguous single-letter words and requires two confident readings. Tesseract 5.5.0 on Linux has not been verified. [Review labels](../../reviews/labels.json)

**Master** ran concurrent pairs against [separate labels](../../investigation/labels.json). Relationship precision was 14/14 and recall was 14/14. There were 0 unexpected relationships. Selection, run isolation and numerical checks passed in all 16 cases. Partial reports retained the available evidence in 8/8 cases. The startup timeout check passed. Hash checks establish byte integrity. They do not verify customer claims or general accuracy.

After [installation](../../README.md#run-locally) and [OCR setup](../../reviews/README.md#permitted-sources), run from the repository root.

```sh
MCP_TEST_URL=in-process .venv/bin/python -m unittest discover
.venv/bin/python -m website.evaluate
.venv/bin/python -m pricing.evaluate
.venv/bin/python -m reviews.evaluate
.venv/bin/python -m investigation.evaluate
```

The suites write `evaluation/runs/` and used $0 in provider services. Timings vary. The website and pricing outputs were recorded at [bea2380](https://github.com/atharvj/merchant-review-mcp/commit/bea238009c9de6b42405ebcefb9e99505a724a3b). The final regression, review and master results are from [8feb2a8](https://github.com/atharvj/merchant-review-mcp/commit/8feb2a8485ca22451d3bc54b0955b6a52cd9ed24).

## Separate local integration check

An installed Qwen3 8B model proposed a duplicate debit missed by the rules. The master accepted a plan and an evidence-backed lead finding on the synthetic refund investigation. This [single integration run](model-smoke.json) is separate from the deterministic suites. See [model setup](../../investigation/README.md#execution-and-limitations).
