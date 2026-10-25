# Validation record — October 24, 2026 (America/Chicago)

- Installed dependencies inspected: official MCP SDK 2.3.0, Playwright 1.64.1, Pillow 13.0.0. No dependencies changed.
- Official UCI ZIP downloaded with HTTP 200. Archive and Yelp/README SHA-256 checks passed. Downloader CLI rerun successfully and reproduced `uci-yelp-30-b93f1f8438386bce` with seed 20261024.
- Final complete suite: **59 tests passed in 33.666 seconds**, including all 44 existing tests and 15 new tests. Command: `MCP_TEST_URL=in-process .venv/bin/python -m unittest discover -p 'test_*.py' -v`.
- Existing `test_mcp.py` also passed separately against the actual running localhost HTTP server.
- Existing `test_capture.py --headless --include-image` passed against permitted Books to Scrape, retaining full original screenshot and actual MCP PNG preview delivery.
- Final `git diff --check`, Python compilation and `pip check` passed.
- Actual public HTTP MCP test: `check_sentiment_capture.py --mcp-url https://stooge-slinging-divisible.ngrok-free.dev/mcp` passed for all six pages. Every call returned success=true, HTTP 200, useful_content, zero blocked requests, and a real image/png block. The uncropped image dimensions were 1280x900 and the received pixels matched the full originals. PNG sizes ranged from 114077 to 140013 bytes. See `uci-capture-check.json` for per-call paths and metadata.
- All six PNGs saved from the actual public MCP client responses (`screenshots/uci-live-page-1-received.png` through `6`) were visually inspected: all 30 stable IDs and complete sentences readable, with visible historical/merchant-unspecified notices and attribution. Automated Chromium tests additionally checked full card bounds and 23px sentence fonts.
- Unapproved Host rejected with HTTP 421; unapproved Origin rejected with HTTP 403. DNS rebinding protection remains enabled. The MCP startup transport configuration is byte-identical to the pre-change configuration (SHA-256 `ea87b9e2cfc51c02ef58e7b71244fb67e0230135341ffe5d6b2bc43badfc9c43`). All existing tests remain unchanged.
- The empty prediction template was rejected by the scoring CLI with nonzero exit status and no report created. Metric unit tests use clearly artificial test inputs; no AI predictions or experiment performance scores were generated or saved.
- ChatGPT Work classification remains an operator-run experiment. These checks establish source integrity, fixture layout, scoring arithmetic and MCP image transport, not sentiment accuracy, original-review authenticity or merchant-risk conclusions.

The existing ngrok process was retained without reconfiguration. No server was listening on port 8000 when the live test began, so one instance of the existing server was started with the exact fixture hostname explicitly permitted. The normal server remains headed by default; automated offline regressions use headless Chromium.
