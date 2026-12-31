# Engineering evaluation

[Live merchant checks](live.md) and the [sanitized observations](live.csv) are separate from the historical offline benchmark below.

Results from a fresh checkout of [f2e5ece](https://github.com/atharvj/merchant-review-mcp/commit/f2e5ece5ae4e51cefc4d5e08857c34c37e352e0e) on macOS arm64, Python 3.12.2, Playwright 1.64.1 Chromium and Tesseract 5.5.1. [Hosted Linux checks](https://github.com/atharvj/merchant-review-mcp/actions/runs/52677456486) also passed. No live requests, paid inference or customer data enter the four suites.

| Suite | Passed | Additional checks | Seconds |
| --- | ---: | --- | ---: |
| Regression | 138/138 | Unit, transport, schemas, storage and integration | 82.61 |
| [Website](website.json) | 41/41 | 233/233 topics, 13/13 fields, 718/718 evidence links | 57.75 |
| [Pricing](pricing.json) | 29/29 | 28/28 products, 128/128 prices and supporting images | 30.40 |
| [Reviews](reviews.json) | 35/35 | 47/47 category sets and 47/47 outcomes | 23.40 |
| [Master](master.json) | 17/17 | 50/50 specialist executions, 198/198 original checksums | 24.45 |

## Method

The browser renders fictional HTML offline. Expected labels are separate from the agents. A scenario passes when all its assertions hold, including any expected failure or abstention. Precision divides correct outputs by observed outputs. Recall divides correct outputs by expected outputs. Each suite defines a different unit of comparison. Timings include browser startup and vary by host. Website and pricing sum case times. Reviews and master use suite wall time.

* [Website expectations](../../website/evaluate.py) cover seller changes, policy wording, product variants and access stops. A conflict is a possible contradiction in comparable terms. The agent identified 15/15 with 0 false positives in 26 negatives. A supported field has an excerpt, final URL and matching image checksum.
* [Pricing labels](../../pricing/labels.json) test offer identity, condition, packs, promotions and seller overlap. Accepted listing precision and recall were both 32/32, with 0/35 incorrect variants accepted and 2/2 duplicates excluded. All 12 numeric comparisons and 17 abstentions matched. The 53 replay queries made zero external calls.
* [Reviews](../../reviews/labels.json) combine 32 browser scenarios and three OCR cases. Precision and recall compare exact transcript multisets, both 47/47. All 50 finding excerpts appear in their cited account. The agent abstained in 11/11 empty or unsuitable cases. The [neutral sample](../../tests/test_incidents.py) previously created three false complaints and a repeated-refund finding. Both levels now produce zero complaints. The five-week duration alone is tested separately from a claimed missed promise.
* [Master labels](../../investigation/labels.json) cover concurrent pairs, alternate sellers, remedies, missing evidence, service scope, outages and contradictions. Relationship codes matched in 14/14 proposed and 14/14 expected cases. All eight partial runs preserved available evidence. The startup deadline test passed. Checksums verify bytes. A matching quote cannot establish the truth of an allegation.

## Performance

[Raw measurements](performance.json) use a fresh temporary SQLite workspace. First run 1.8576 s, next two 1.818 and 1.8528 s. These measure queue-to-commit after imports. Each run launches Chromium. First website, pricing and review phases took 1.045, 0.359, 0.295 s respectively, including semaphore waits. Pricing and reviews overlap. Two simultaneous submissions completed in 2.9326 s total. This small sample checks repeatability. Production throughput is unknown.

The Python process peaked at 91.0 MiB excluding browser subprocesses. Each report referenced 595672 PNG bytes, 532997 unique bytes by SHA-256, and excluded one duplicate account. Reopening the database recovered an interrupted job as failed and verified 65 stored images in 0.0711 s. Cancellation cleanup took 0.1608 s. A forced 1 ms deadline returned after 0.2586 s including cleanup.

## Reproduce

After [installation](../../README.md#run-locally) and [OCR setup](../../reviews/README.md#permitted-sources), run from the repository root. Outputs stay under `evaluation/runs/`. Provider cost was $0.

```sh
MCP_TEST_URL=in-process .venv/bin/python -m unittest discover
.venv/bin/python -m website.evaluate
.venv/bin/python -m pricing.evaluate
.venv/bin/python -m reviews.evaluate
.venv/bin/python -m investigation.evaluate
.venv/bin/python -m evaluation.performance
```

## Separate integration observations

An [installed Qwen3 8B model](model-smoke.json) completed two master calls and two review calls through one synthetic browser investigation. It proposed a duplicate debit missed by rules. The interpreter accepted one suggestion and rejected one. Master planning and synthesis were accepted. Website and pricing made no inference calls. [Repeat locally](../../investigation/README.md#execution-and-limitations) with an installed model. This is one integration check.

Live observations stay separate. A permitted directory check yielded one written account and a partial report. Storefront access was outside scope and pricing did not apply. Earlier live trials included blocked pages and rate limits. Reviews can be ambiguous, OCR depends on layout, and missing content can prevent comparison. These scenarios cannot estimate real-world accuracy.
