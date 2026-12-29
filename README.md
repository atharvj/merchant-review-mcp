# Merchant Review MCP

Investigate a merchant’s website and compare advertised prices across sellers. Each specialist returns a structured report with source excerpts, screenshots and gaps in the evidence. Run either from Python, HTTP or an MCP client.

- [Website](website/README.md) follows approved storefront and purchase links, identifies the seller and checks for conflicting policies.
- [Pricing](pricing/README.md) finds candidate listings, checks product and seller identity, and compares equivalent offers in one currency.
- [Report API](examples/reviews/README.md) provides three offline examples for client development. The combined report still uses fixtures. Automatic orchestration and expanded customer review analysis are planned.

In this [synthetic example](examples/pricing/report.json), the store lists a speaker for $64. Two sellers list it new for $98 and $102. A $39 refurbished unit is excluded, putting the store **36% below the $100 median**. A price difference alone says nothing about fraud.

[Store screenshot](examples/pricing/price-01.png) · [Excluded offer](examples/pricing/price-03.png) · [Evaluation results](evaluation/results/README.md)

## Run locally

From the repository root, install Python 3.12 dependencies and Chromium. Neither replay needs a key or an internet connection after setup.

```sh
python3.12 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
PLAYWRIGHT_BROWSERS_PATH="$PWD/.playwright-browsers" .venv/bin/python -m playwright install chromium
.venv/bin/python -m website --replay conflict
.venv/bin/python -m pricing --replay h20
```

Each command prints the output folder under `screenshots/`. To serve both specialists locally, leave this running and connect an MCP client to `http://127.0.0.1:8010/mcp` over Streamable HTTP. Stop with Control-C.

```sh
.venv/bin/python -m review_api --fixtures --website --pricing
```

Live listing checks require permission and [explicit URL approval](pricing/README.md#live-access). The original screenshot server remains available separately with `MCP_BROWSER_HEADLESS=1 .venv/bin/python server.py` on port 8000. It supports permitted page captures and [approved local images](approved_review_images/README.md). Its demo risk ratings are fictional.
