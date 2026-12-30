# Merchant Review MCP

Investigate a merchant’s storefront, compare product prices and check customer complaints in one report. Each finding links to the original evidence so an analyst can check the details.

## Try a complete investigation

In the fictional Larkspur store, the [returns page](examples/investigation/web-03-1.png) promises 30 days. [Checkout](examples/investigation/web-04-1.png) says the same speaker is final sale. Two [customer accounts](examples/investigation/review-01.png) describe missing refunds and another reports a prompt refund. The speaker costs $64 against a $100 median from two comparable sellers.

[Full example](examples/investigation/run.json) · [API and architecture](investigation/README.md) · [Evaluation results](evaluation/results/README.md)

## Run locally

Run from the repository root with Python 3.12. The example runs offline after setup.

```sh
python3.12 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
PLAYWRIGHT_BROWSERS_PATH="$PWD/.playwright-browsers" .venv/bin/python -m playwright install chromium
.venv/bin/python -m investigation --replay refunds
```

The CLI saves JSON and original screenshots under `screenshots/master/`. To use the local API, leave this process running and connect an MCP client to `http://127.0.0.1:8010/mcp`.

```sh
.venv/bin/python -m review_api --fixtures --master
```

Call `start_investigation` with the [example input](examples/investigation/request.json) under `request`. Poll `get_investigation` and use `get_review_image` for originals. Live orchestration needs explicit opt-in and source permissions.

## Individual tools

| Specialist | Offline CLI | Server flag |
| --- | --- | --- |
| [Website](website/README.md) | `.venv/bin/python -m website --replay conflict` | `--website` |
| [Prices](pricing/README.md) | `.venv/bin/python -m pricing --replay h20` | `--pricing` |
| [Reviews](reviews/README.md) | `.venv/bin/python -m reviews --replay refund-disputes` | `--reviews` |

The [original v1 examples](examples/reviews/README.md), [page capture](capture/README.md) and [approved screenshot loader](approved_review_images/README.md) remain available. Customer accounts are unverified. Reports leave decisions to the analyst.
