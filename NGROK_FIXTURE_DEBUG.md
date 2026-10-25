# Synthetic review capture: confirmed ngrok warning-page failure

The original `screenshots/merchant-page-20261024T090523-5cfc280a.png` was inspected:
it is genuinely blank. The fixture was not rendered. The blank-content heuristic
was correct, so its threshold was not changed.

## Root cause and reproduction

- Local `http://127.0.0.1:8000/demo/reviews`: HTTP 200, expected synthetic HTML.
- Public fixture with an ordinary programmatic HTTP client: the exact same HTML.
- Public fixture with Chromium's browser identity: ngrok's HTTP-200 warning page,
  `ERR_NGROK_6024`, with an empty JavaScript root instead of the fixture.
- Our existing allowlist correctly rejected that warning page's fonts, stylesheet,
  and JavaScript. Without its script, the warning page rendered blank.
- The fixture itself contains inline CSS, no scripts, and no external assets.
  No required first-party fixture asset was being incorrectly rejected.

The original run stored a count, not a per-request network log. A fresh Chromium
reproduction matched its HTTP status, blank image, review status, and **10**
blocked requests. The full request trace is in
[diagnostics/ngrok-review-before.json](diagnostics/ngrok-review-before.json).

Every request below was GET and was aborted for `hostname_not_permitted`:

| Host | Path | Chromium resource type |
| --- | --- | --- |
| assets.ngrok.com | /fonts/euclid-square/EuclidSquare-Regular-WebS.woff | font |
| assets.ngrok.com | /fonts/euclid-square/EuclidSquare-RegularItalic-WebS.woff | font |
| assets.ngrok.com | /fonts/euclid-square/EuclidSquare-Medium-WebS.woff | font |
| assets.ngrok.com | /fonts/euclid-square/EuclidSquare-MediumItalic-WebS.woff | font |
| assets.ngrok.com | /fonts/ibm-plex-mono/IBMPlexMono-Text.woff | font |
| assets.ngrok.com | /fonts/ibm-plex-mono/IBMPlexMono-TextItalic.woff | font |
| assets.ngrok.com | /fonts/ibm-plex-mono/IBMPlexMono-SemiBold.woff | font |
| assets.ngrok.com | /fonts/ibm-plex-mono/IBMPlexMono-SemiBoldItalic.woff | font |
| cdn.ngrok.com | /static/css/error.css | stylesheet |
| cdn.ngrok.com | /static/js/error.js | script |

The HTML also references a favicon, but it was not one of the 10 intercepted
requests in this reproduction.

## Narrow fix

`merchant_capture.py` now adds `ngrok-skip-browser-warning: 1` only when fetching
this exact owner-authorized synthetic fixture URL:

`https://stooge-slinging-divisible.ngrok-free.dev/demo/reviews`

The existing permitted-HTTPS-host and GET/HEAD checks execute first. All other
URLs receive no additional header, including other paths on this tunnel, other
ngrok hosts, and third-party merchant pages. Browser identity, host restrictions,
DNS-rebinding settings, and `max_redirects=0` are preserved. The ngrok asset hosts
remain blocked. There is no CAPTCHA interaction, proxy rotation, or global header.

This is ngrok's [documented header for its developer warning page](https://ngrok.com/docs/pricing-limits/free-plan-limits#using-headers),
used only for the test fixture we own. If our tunnel hostname changes, update the
single `AUTHORIZED_NGROK_FIXTURE_URL` constant deliberately and configure that
exact permitted hostname. Do not broaden this to all ngrok URLs.

## Verification completed

26 local test methods passed:

- `test_ngrok_fixture.py`: 3 scoped-header, permitted-host, and browser-identity/redirect regressions.
- `test_review_capture.py`: all 10 synthetic-review browser tests.
- `test_capture_checks.py`: all 4 existing access/redirect/timeout tests.
- `test_capture_image.py`: all 8 metadata and genuine PNG-block tests.
- `test_mcp.py` with `MCP_TEST_URL=in-process`: existing risk and tool-schema test.

The existing local MCP server was restarted, retaining its project configuration.
The existing ngrok tunnel was not restarted or reconfigured.

A real MCP client then called the **public HTTPS `/mcp` endpoint**, while Chromium
loaded the **public HTTPS fixture URL**. This was not an intercepted response or
an in-process transport test. Results:

- `success: true`, HTTP 200, `content_status: useful_content`.
- `blocked_request_count: 0`.
- `review_capture.status: captured`; 5 synthetic reviews appeared across 3 viewports.
- `truncated: false`.
- Three genuine `image/png` blocks: 134902, 124736, and 113527 bytes.
- All three decoded client-returned PNGs were visually inspected. Synthetic
  labels and written review bodies are readable.
- An authorized browser-identity HTTP request returned HTML byte-for-byte
  identical to `fixtures/reviews.html`; SHA-256:
  `74a483ec36904b779738e30fed5447f872e7255e7de86b382fcfacfe7ac27e6c`.

Result metadata and received-image paths:
[diagnostics/ngrok-review-after.json](diagnostics/ngrok-review-after.json).

## Terminal instructions

Keep **both the local MCP server and the existing ngrok tunnel running**. Only
the Python MCP server needs restarting after Python code changes. Neither the
fixture file nor ngrok configuration was changed to fix this failure.

The fixed MCP server was already restarted during debugging. If restarting it
from your Terminal later, stop the current project server first, wait for it to
release port 8000, and then run:

```bash
cd /Users/atharvjoshi/Downloads/coding/merchant-risk-mcp
MCP_SCREENSHOT_ALLOWED_HOSTS=stooge-slinging-divisible.ngrok-free.dev .venv/bin/python server.py
```

Leave that Terminal running. Leave the existing ngrok Terminal running as well.
Use a second Terminal to repeat the same real public MCP test:

```bash
cd /Users/atharvjoshi/Downloads/coding/merchant-risk-mcp
.venv/bin/python test_capture.py \
  --mcp-url https://stooge-slinging-divisible.ngrok-free.dev/mcp \
  --page-url https://stooge-slinging-divisible.ngrok-free.dev/demo/reviews \
  --merchant-name "Synthetic Maple Lane Fixture" \
  --capture-mode reviews --max-review-screenshots 3 --include-image
```

The test saves the exact received PNG bytes to `-received-mcp-image.png` files.
Open those printed paths in Preview. No tool schema changed in this fix, so a
ChatGPT metadata refresh is not needed solely for this patch; retry the same
connected tool call. The public HTTP MCP client test is verified; a subsequent
Work conversation is a separate client verification.
