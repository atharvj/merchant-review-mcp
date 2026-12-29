# Merchant Review MCP

Check what a store promises, compare its prices with other sellers and keep the evidence behind each finding. A Python server makes these tools available to an AI client through the Model Context Protocol (MCP).

## Example

A store advertises a speaker for $64. Two sellers offer the same model new for $98 and $102. The $39 listing is refurbished, so it drops out. That puts the store **36% below the $100 median**. A price gap alone doesn't establish fraud.

| Store | Excluded offer |
| --- | --- |
| ![Synthetic speaker listing for $64](examples/pricing/price-01.png) | ![Synthetic refurbished listing for $39](examples/pricing/price-03.png) |

[Full synthetic report](examples/pricing/report.json) · [Browser evaluation results](evaluation/results/README.md)

## Run locally

From the repository root, install Python 3.12 dependencies and Chromium. Both demos run offline after setup and save reports and PNGs under `screenshots/`.

```sh
python3.12 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
PLAYWRIGHT_BROWSERS_PATH="$PWD/.playwright-browsers" .venv/bin/python -m playwright install chromium
.venv/bin/python -m website --replay conflict
.venv/bin/python -m pricing --replay h20
```

## MCP and HTTP

Leave this process running and connect an MCP client to `http://127.0.0.1:8010/mcp` using Streamable HTTP. Stop it with Control-C.

```sh
.venv/bin/python -m review_api --fixtures --website --pricing
```

| MCP tools | Purpose | HTTP |
| --- | --- | --- |
| [investigate_website](website/README.md) | Follow approved links and compare seller and return terms | POST /v1/website |
| [investigate_prices](pricing/README.md) | Find matching offers and explain exclusions | POST /v1/prices |
| [start_review, get_review](examples/reviews/README.md) | Start and retrieve one of three sample reports | POST /v1/reviews, GET /v1/reviews/{id} |
| get_review_image | Retrieve a report screenshot | GET /v1/reviews/{id}/evidence/{key} |
| [capture_merchant_page](capture/README.md) | Capture a permitted page or review section | MCP only |
| [load_review_screenshot](approved_review_images/README.md) | Load a locally approved image | MCP only |
| evaluate_merchant_risk | Return a fictional demo rating | MCP only |

The specialists run independently. Combined reports still use fixtures. Live checks require approved sources and can miss content loaded by JavaScript. Reports keep search leads, API quotes and verified page evidence separate.
