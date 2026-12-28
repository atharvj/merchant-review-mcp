# Merchant Review MCP

A small Python server for capturing merchant pages and review sections with Playwright. It can return PNG screenshots to a Model Context Protocol (MCP) client or load [approved local screenshots](approved_review_images/README.md). The risk tool returns fictional demo ratings.

For the [local review API and sample reports](examples/reviews/README.md), run `.venv/bin/python -m review_api --fixtures` after installing the Python dependencies. The three synthetic cases work without Chromium.

Try the [website specialist](website/README.md) with `.venv/bin/python -m website --replay conflict` after setup. It compares return terms and saves the original browser screenshots.

## Run locally

Use Python 3.12 and run these commands from the repository root.

```sh
python3.12 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
PLAYWRIGHT_BROWSERS_PATH="$PWD/.playwright-browsers" .venv/bin/python -m playwright install chromium
```

Try a screenshot without starting the server. This captures Books to Scrape and saves the PNG returned by MCP in `screenshots/`.

```sh
.venv/bin/python test_capture.py --headless --include-image
```

To connect an MCP client, run `MCP_BROWSER_HEADLESS=1 .venv/bin/python server.py` and point it at `http://127.0.0.1:8000/mcp` using Streamable HTTP. Books to Scrape is allowed by default. For other sites you have permission to capture, set `MCP_SCREENSHOT_ALLOWED_HOSTS` to a comma-separated list of hostnames.

## Example

![MCP screenshot showing a public review of Ave Coffee on Mangrove](evidence/mangrove/ave-coffee-review.png)

Ave Coffee review on Mangrove. [Image credit and license](evidence/mangrove/README.md).
