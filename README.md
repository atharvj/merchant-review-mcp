# Merchant Review MCP

Paste a public store or product URL to check seller policies, compare equivalent offers and look for written customer experiences. The Python backend returns a report with original screenshots, sources and gaps. It runs locally from Terminal, HTTP or MCP.

After [installation](#run-locally), try an eligible public page.

```sh
.venv/bin/python -m investigation --url "https://www.adafruit.com/product/3400"
```

This sends public search terms to a free search provider. Add `--no-search` to skip search. Review [access and privacy](investigation/README.md#public-url-mode) before using a new source. [Live results](evaluation/results/live.md) include blocked pages and missed offers.

**[Read a generated investigation](examples/investigation/README.md)** · [Frontend contract](docs/frontend.md) · [Docker and deployment](docs/deployment.md)

In the fictional example, the same speaker costs [$64](examples/investigation/price-01.png) against a $100 median from two sellers. The [return policy](examples/investigation/web-03-1.png) conflicts with [checkout](examples/investigation/web-04-1.png). Two [customer accounts](examples/investigation/review-01.png) describe missing refunds and another reports receiving one.

```mermaid
flowchart LR
    A[HTTP or MCP] --> B[Investigation]
    B --> C[Website]
    C --> D[Prices]
    C --> E[Reviews]
    D --> F[Report and evidence]
    E --> F
    C --> F
    F --> G[(Private SQLite)]
```

## Run locally

Use Python 3.12 on macOS or Linux. From the repository root, run the offline demo after installing dependencies. No API key is needed.

```sh
python3.12 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
PLAYWRIGHT_BROWSERS_PATH="$PWD/.playwright-browsers" .venv/bin/python -m playwright install chromium
.venv/bin/python -m investigation --replay refunds
```

The offline demo prints `completed` and saves JSON and images under `screenshots/master/`. If you already have a virtual environment, rerun the install command for `requirements.txt` to match the published schemas.

To run the tests, use `.venv/bin/python -m unittest discover`. No server is required. To try the API, leave this command running in one terminal.

```sh
.venv/bin/python -m review_api --fixtures --master --website --pricing --reviews
```

In a second terminal, run `.venv/bin/python -m scripts.smoke`. It starts the example through `http://127.0.0.1:8010/mcp` and verifies the report and images over MCP and HTTP. Stop the server with Ctrl-C. Linux users who need browser libraries or [OCR](reviews/README.md#permitted-sources) can use the Docker workflow.

## Offline checks

| Component | What it checks | Scenarios passed |
| --- | --- | ---: |
| [Website](website/README.md) | Seller, policies and checkout handoff | 41/41 |
| [Prices](pricing/README.md) | Equivalent products, independent offers and price differences | 29/29 |
| [Reviews](reviews/README.md) | Written accounts, duplicates, resolution and OCR | 35/35 |
| [Investigation](investigation/README.md) | Cross-checks, evidence links and partial results | 17/17 |

[Methods, runtime and limitations](evaluation/results/README.md) · [v1 examples](examples/reviews/README.md) · [Page capture](capture/README.md) · [Approved images](approved_review_images/README.md)

These are synthetic checks. Live sources can block access or hide content behind scripts. Customer statements remain unverified. Analysts make the final decision. Multi-instance storage and job execution are planned.
