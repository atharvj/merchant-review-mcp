# Offline browser evaluation

Run on macOS with Python 3.12.2 and Playwright 1.64.1 Chromium at [d786c8e](https://github.com/atharvj/merchant-review-mcp/commit/d786c8e1cc55e4fe30635d963be835cba81ce5bf). These are labeled synthetic cases. They measure the implementation on the included examples only.

| Suite | Passed | Measured checks | Time |
| --- | ---: | --- | ---: |
| Regression | 102/102 | Unit and integration tests | 47.58 s |
| [Website](website.json) | 41/41 | 233/233 expected topics, 13/13 selected fields, 718/718 evidence references | 46.72 s |
| [Pricing](pricing.json) | 19/19 | 18/18 products found, 77/77 visible prices extracted and linked to evidence | 14.97 s |

Website comparison detected all 15 expected conflicts and flagged none of the other 26 cases. Evidence checks verify references, excerpts and PNG checksums. They do not grade visual quality.

Pricing precision and recall were each 19/19 on accepted matches. No incorrect matches in 21 variant and identity tests were accepted. The duplicate seller was excluded. All seven numeric comparisons and twelve abstentions matched [the labels](../../pricing/labels.json). The service case has no product. The 33 simulated search queries made zero provider calls and cost $0.

After [setup](../../README.md#run-locally), run from the repository root. No server or account is needed.

```sh
MCP_TEST_URL=in-process .venv/bin/python -m unittest discover
.venv/bin/python -m website.evaluate
.venv/bin/python -m pricing.evaluate
```

Fresh JSON goes to `evaluation/runs/`. Compare counts and failures, allowing for timing differences.
