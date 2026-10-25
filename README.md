# Merchant Risk MCP

The existing MCP screenshot tool captured a real published review of **Ave Coffee,
Warsaw**, directly from Mangrove's public interface and returned a readable PNG to
ChatGPT Work. See [live review evidence and reproduction commands](LIVE_REVIEW_EVIDENCE.md)
and the [saved client-received PNG](evidence/mangrove/ave-coffee-review.png).
Review by **eigenval**, via MapComplete and Mangrove / Open Reviews Association,
under **CC BY 4.0**; full source and attribution are in
[the evidence directory](evidence/mangrove/README.md). No review text was invented.

The reproducible, licensed historical restaurant-review image benchmark is documented in
[SENTIMENT_EVALUATION.md](SENTIMENT_EVALUATION.md): 30 UCI Yelp sentences, six unlabeled
HTML pages, actual MCP PNG delivery, and an offline scorer for real ChatGPT Work predictions.
No experiment predictions or performance scores are generated automatically.

A Python MCP server I built to experiment with connecting custom tools to AI agents.

The server exposes an `evaluate_merchant_risk` tool that returns mock risk assessments for fictional merchants. It supports different risk levels and returns structured results that an AI agent can use.

I built it using the Python MCP SDK and Streamable HTTP, then connected it to ChatGPT Work through an HTTPS tunnel. I also wrote a test script and used server logs to verify that the agent was actually calling my Python code.

This was mainly a project to get some hands-on experience with MCP, HTTP debugging, and AI tool integration.

The risk evaluations use synthetic data, not real merchant information.

## Browser screenshot proof of concept

The second tool, `capture_merchant_page(merchant_name, page_url, include_image=False)`, uses Python
Playwright to open Chromium and save one PNG under `screenshots/`. Chromium is
the browser engine used by Chrome. **Headed** means a visible browser window;
**headless** means the same task runs without a window. Headed is the default.
The window closes automatically after the capture.

The server still uses official MCP SDK **2.3.0**, Streamable HTTP, localhost port
**8000**, and the **`/mcp`** endpoint. Its existing risk lookup is unchanged.
No LLM API key or model call is used by the screenshot tool.

### Install once (macOS Terminal)

```bash
cd /Users/atharvjoshi/Downloads/coding/merchant-risk-mcp
.venv/bin/python -m pip install -r requirements.txt
PLAYWRIGHT_BROWSERS_PATH="$PWD/.playwright-browsers" .venv/bin/python -m playwright install chromium
```

The first command installs Python dependencies into the existing virtual
environment; the second downloads Chromium into this project. Playwright and
Chromium have already been installed if Codex completed these steps for you.

### Run the local browser test first

```bash
cd /Users/atharvjoshi/Downloads/coding/merchant-risk-mcp
.venv/bin/python test_capture.py
```

A Chromium window should briefly appear. The test calls the registered MCP tool
using the official SDK's in-process connection, navigates to
`https://books.toscrape.com/`, and prints the structured result and PNG path.
It does not start a second HTTP server or change your tunnel. An in-process
connection means the MCP client and server run together inside the test program.

[Books to Scrape](https://toscrape.com/) is an explicitly permitted automation
sandbox, not a real merchant. The test checks HTTP 200, `success: true`,
`content_status: "useful_content"`, the final URL, timestamp, and PNG header/size.
**Then open the exact PNG path printed by the test in Finder/Preview** and confirm
it shows the bookstore, book covers, and text rather than a blank/blocked page.
For example, paste that path into `open "/exact/path/printed/by/the/test.png"`.
A file existing alone does not establish useful page access.

Compare headless execution, then run regression and offline failure tests:

```bash
.venv/bin/python test_capture.py --headless
MCP_TEST_URL=in-process .venv/bin/python test_mcp.py
.venv/bin/python test_capture_checks.py
```

The last test uses real headless Chromium with intercepted local fixture HTML;
it never contacts a real login/CAPTCHA service. It checks blank, login, CAPTCHA,
access-denied, timeout, disallowed-URL, and disallowed-redirect failures.
Diagnostic PNGs are retained.

### Run through your existing HTTP server

After local tests pass, stop your existing server with Control+C, wait for its
shutdown, and restart **that server** from this folder:

```bash
.venv/bin/python server.py
```

For a headless server, use `MCP_BROWSER_HEADLESS=1 .venv/bin/python server.py`.
Use `MCP_BROWSER_HEADLESS=0` (or omit it) for a visible browser. A visible browser
requires a logged-in desktop session. Do not launch another copy on port 8000.
You can run `.venv/bin/python test_mcp.py` in a second Terminal for the existing
HTTP regression test after restarting. That test discovers both tools and checks
the original risk results without launching Chromium.

Example tool arguments:

```json
{"merchant_name": "Books to Scrape Demo", "page_url": "https://books.toscrape.com/"}
```

The result includes `merchant_name`, `requested_url`, `final_url`,
`screenshot_file_path` (absolute local path), `timestamp` (UTC), `success`,
`content_status`, `error`, `headless`, `http_status`, and `blocked_request_count`.
Invocations are logged in `invocations.log`. A local file path does not upload
the image or automatically make it viewable to a remote AI client. Use the optional
image output below when the client needs actual image bytes.

### Scope and content checks

Only `books.toscrape.com` is permitted by default. After confirming a site's
automation policy and obtaining any required permission, an operator can add
**exact hostnames**, separated by commas, using `MCP_SCREENSHOT_ALLOWED_HOSTS`
before starting the server. For example, for a site you own:

```bash
MCP_SCREENSHOT_ALLOWED_HOSTS=demo.your-owned-domain.com .venv/bin/python server.py
```

Subresources must also use permitted HTTPS hosts on port 443. Redirects are
stopped before following them: use the final permitted HTTPS URL directly.
HTTP requests, other hosts, credentials in URLs, non-GET/HEAD requests,
downloads, service workers, and WebSockets are blocked. A blocked resource count
indicates that parts of the page may be missing; inspect the PNG. The existing
ngrok/localhost allowlist validates incoming MCP connections separately.

The tool reads rendered text transiently to check for obvious failure pages.
It does not return/extract reviews, log in, click buttons, solve challenges,
retry blocked requests, rotate proxies, or disguise the browser. It uses a fresh
browser context, not your personal browser's cookies or signed-in sessions.

`success: true` means a PNG was saved from an HTTP-success page containing
substantial visible text with no detected blocker. These are **heuristics**:
unfamiliar, image-only, translated, or slow dynamic pages can be misclassified.
A one-second rendering pause follows page load; this does not guarantee every
site has finished rendering. Always inspect the screenshot. A useful screenshot
does not prove that reviews were retrieved, that the requested merchant matches
the site, or that the merchant is safe. Blocked/blank pages return `success: false`
even if an evidence PNG was saved. Errors before browser launch can have no PNG.

Official references: [Playwright Python library](https://playwright.dev/python/docs/library),
[screenshots](https://playwright.dev/python/docs/screenshots).

## Return an actual image to an MCP client

Set `include_image: true` to return a genuine `image/png` MCP image content block,
alongside the existing JSON metadata and text. Omitting it (or setting it to false)
preserves metadata-only behavior. The SDK remains **2.3.0**.

```json
{
  "merchant_name": "Books to Scrape",
  "page_url": "https://books.toscrape.com/",
  "include_image": true
}
```

The image is a **top-left preview**, up to **1280 x 1280 pixels**, losslessly encoded
as PNG. Cropping keeps text at its original pixel size instead of shrinking an
entire long page until it is unreadable. The original full-page PNG and its path
are preserved. The preview is capped at **1 MiB** of PNG bytes (base64 transport
adds roughly one third). If a readable preview exceeds this limit, attachment
fails explicitly rather than silently shrinking the text further.

All pre-existing `structuredContent` fields are preserved. Review mode adds the
nullable `review_capture` field described below.
The first `content` block contains the same metadata as JSON text. When requested,
another text block reports `image_output`, including `included`, `purpose`,
`cropped`, dimensions, byte count, and attachment errors. Clients can also read
the same information from result `_meta.image_output` (Python: `response.meta`).
If attachment succeeds, the final block has `type: "image"`, `mimeType: "image/png"`,
and `data` containing base64 PNG bytes, not a file URL or a path string.

`success` continues to describe **capture success**. Check `image_output.included`
separately to establish delivery of an image. A missing/corrupt/oversized file
does not erase the original capture metadata. Blocked/failed captures remain
`success: false`; an available PNG is labeled `diagnostic_only`. Neither an image
nor its metadata establishes that useful reviews were retrieved. No access or
browser restrictions are changed by image output.

### Install and run all tests

Pillow is the only new dependency; it encodes the readable PNG preview. Install
it into the existing virtual environment using the requirements file:

```bash
cd /Users/atharvjoshi/Downloads/coding/merchant-risk-mcp
.venv/bin/python -m pip install -r requirements.txt
```

If Chromium has not yet been installed, run the browser installation command
earlier in this README. Then:

```bash
MCP_TEST_URL=in-process .venv/bin/python test_mcp.py
.venv/bin/python test_capture_image.py
.venv/bin/python test_capture_checks.py
.venv/bin/python test_capture.py
.venv/bin/python test_capture.py --headless
.venv/bin/python test_capture.py --include-image
.venv/bin/python test_capture.py --headless --include-image
```

The image contract tests require no browser or network. They decode the genuine
MCP image block, check PNG pixels/size/MIME type, preserve original capture
metadata, and cover blocked captures and attachment failures. The live browser
tests use only the permitted Books to Scrape sandbox. For `--include-image`, the
test saves the **exact bytes received by the MCP client** to a file ending in
`-received-mcp-image.png`. Open the path printed by the test to inspect what was
actually transmitted. No base64 data is printed in Terminal.

### Restart the existing server and refresh the connected plugin

1. Leave your existing ngrok tunnel running. In the server's Terminal, press
   **Control+C** and wait for shutdown and the shell prompt.
2. Start that server again, from this project directory:

   ```bash
   cd /Users/atharvjoshi/Downloads/coding/merchant-risk-mcp
   .venv/bin/python server.py
   ```

   Headed mode remains the default. To run the server without a visible browser,
   use `MCP_BROWSER_HEADLESS=1 .venv/bin/python server.py` instead.
3. In a second Terminal, verify the actual HTTP connection:

   ```bash
   cd /Users/atharvjoshi/Downloads/coding/merchant-risk-mcp
   .venv/bin/python test_mcp.py
   .venv/bin/python test_capture.py --include-image --mcp-url http://127.0.0.1:8000/mcp
   ```

   You can test the current ngrok address from this same laptop as well:

   ```bash
   .venv/bin/python test_capture.py --include-image --mcp-url https://stooge-slinging-divisible.ngrok-free.dev/mcp
   ```

   Use your current tunnel address if it has changed. For `--mcp-url`, the browser
   runs in the **server** process; `--headless` on the test cannot change that
   server's browser mode.
4. Open [ChatGPT Plugins](https://chatgpt.com/plugins), open **Merchant Risk Demo**,
   and select **Refresh**. Confirm the discovered `capture_merchant_page` input
   includes `include_image`. See [OpenAI's refresh instructions](https://developers.openai.com/plugins/deploy/connect-chatgpt#refresh-metadata).
5. Start a **new conversation**, select the plugin, and ask:

   > Call capture_merchant_page for merchant "Books to Scrape", page_url
   > "https://books.toscrape.com/", with include_image=true. Report capture status
   > and whether you actually received an image block. Describe only what you can
   > see in the image; do not infer visual verification from a local file path.

The local tests demonstrate MCP client delivery. They do not prove that the
connected ChatGPT plugin has refreshed or that its model can see the image;
confirm that with the real tool call in the new conversation.

Official SDK reference: [image content and the Image helper](https://py.sdk.modelcontextprotocol.io/servers/media/).

## Optional review-section capture

`capture_mode: "reviews"` locates a rendered heading or named region such as
**Reviews**, **Customer Reviews**, **Ratings and Reviews**, or **Customer Feedback**.
It requires visible written review bodies in review cards, articles, or
blockquotes beneath that label. A heading, star counter, or hidden section alone
does not establish review retrieval. The detector checks text transiently; it
does not return review text as structured data, authenticate reviews, score
sentiment, or call an LLM.

The default `capture_mode: "page"` preserves the existing behavior. Review mode
adds `max_review_screenshots` (default **2**, minimum **1**, hard maximum **3**).
Set `include_image: true` to receive each captured review viewport as a genuine
PNG MCP image block. Without it, screenshots are still saved locally and their
metadata is returned, with no image blocks.

Each review screenshot is **1280 x 900**, at the browser's original pixel scale.
The tool scrolls the heading into view and then moves down with a 120-pixel
overlap, stopping at the configured limit or the end of detected review content.
It does not click tabs, expand hidden reviews, load more pages, or sign in.
The original full-page screenshot is retained at `screenshot_file_path`.
All original review viewport PNGs are retained under `screenshots/` as well.

The existing capture metadata is retained. An additional nullable
`review_capture` object reports:

- `status`: `captured`, `section_not_found`, `no_visible_reviews`, `blocked`,
  `not_attempted`, or `error`.
- The section label, written review items detected, and the number appearing
  in captured viewports.
- A `screenshots` array containing each file path, timestamp, index, viewport
  size, scroll position, and visible review indices (local page indices, not
  customer identifiers).
- `truncated`: whether detected review content remains below the final viewport.

For a successful navigation with no review section, `http_status` can be 200 and
`content_status` can be `useful_content`, while `success` is **false** and
`review_capture.status` is `section_not_found`. This is different from a browser
timeout or access denial. In review mode, `success: true` requires an actual
viewport containing detected written review content. It means neither complete
coverage nor proof of authentic reviews. Read `truncated` and inspect the images.

When images are requested, the text and `_meta.image_output.images` entries map
each `screenshot_index` to its original file and its zero-based `content_index`
within the MCP result. Every attached image has its own byte size, dimensions,
purpose, and attachment error. A later blocker stops capture and marks the result
unsuccessful; previously saved images become `diagnostic_only`. No missing-review
case silently falls back to presenting the top of the page as review evidence.

The detector is intentionally conservative: it examines up to 10 labels and
100 review cards, looking for a visible paragraph of at least 60 characters and
10 words. Very short reviews, unfamiliar markup, other languages, dynamically
loaded content, or internal scrolling panels may be missed. This version scrolls
the document and stops rather than saving a duplicate or empty viewport.
Existing permitted-host, HTTPS, request-method, redirect, and blocked-page checks
remain in place. Review mode does not authorize automation on prohibited sites.

### Synthetic local review fixture and tests

`fixtures/reviews.html` contains five realistic but **entirely synthetic** reviews
of a fictional merchant. A visible synthetic-content banner appears in every
viewport. The reviews deliberately begin below the initial screen.

The existing HTTP server serves this one fixed fixture at **`/demo/reviews`**.
This does not add an MCP tool or an arbitrary file-reading endpoint. Automated
tests intercept a permitted HTTPS URL and fulfill it with this local HTML; no
live review site or extra HTTP server is involved.

No new dependencies are required. From the project directory, run:

```bash
cd /Users/atharvjoshi/Downloads/coding/merchant-risk-mcp
.venv/bin/python test_review_capture.py
MCP_TEST_URL=in-process .venv/bin/python test_mcp.py
.venv/bin/python test_capture_image.py
.venv/bin/python test_capture_checks.py
.venv/bin/python test_capture.py --headless --include-image
```

The review suite checks detection, scrolling below the first screen, missing and
hidden sections, heading-only sections, blockers, timeouts, the 1–3 screenshot
limit, partial coverage, PNG pixels and font size, MCP image metadata mapping,
and the fixture's HTTP route. It saves received image bytes under filenames
ending `-review-01-received-mcp-image.png` (and 02/03) for visual inspection.

To watch just the positive three-viewport test in a visible browser:

```bash
.venv/bin/python test_review_capture.py ReviewCaptureTests.test_multiple_viewports_and_mcp_images --headed
```

### Restart, test through the tunnel, and refresh ChatGPT Work

1. Keep your existing ngrok tunnel running. Stop the existing MCP server with
   **Control+C** and wait for shutdown.
2. Restart it with your **exact current tunnel hostname** permitted as a browser
   destination, because the fixture is served through that tunnel. With the
   hostname used earlier in this project:

   ```bash
   cd /Users/atharvjoshi/Downloads/coding/merchant-risk-mcp
   MCP_SCREENSHOT_ALLOWED_HOSTS=stooge-slinging-divisible.ngrok-free.dev .venv/bin/python server.py
   ```

   If the tunnel hostname changed, replace it here and set `MCP_PUBLIC_HOST` to
   that same exact hostname for incoming MCP Host validation. Do not allow `*`.
   No HTTP/file-scheme exception or localhost browser destination is needed.
3. From a second Terminal on this laptop, test the actual running tool and the
   synthetic page through your current HTTPS tunnel:

   ```bash
   cd /Users/atharvjoshi/Downloads/coding/merchant-risk-mcp
   .venv/bin/python test_mcp.py
   .venv/bin/python test_capture.py --include-image --capture-mode reviews --max-review-screenshots 3 --merchant-name "Synthetic Maple Lane Fixture" --page-url https://stooge-slinging-divisible.ngrok-free.dev/demo/reviews --mcp-url http://127.0.0.1:8000/mcp
   ```

   Expect capture success, `review_capture.status: "captured"`, and three PNG
   image blocks. Open the received PNG files printed by the test.
4. Open [ChatGPT Plugins](https://chatgpt.com/plugins), open **Merchant Risk Demo**,
   select **Refresh**, and confirm `capture_mode` and `max_review_screenshots`
   appear alongside `include_image`. Start a new Work conversation and select
   the plugin. [Official metadata refresh instructions](https://developers.openai.com/plugins/deploy/connect-chatgpt#refresh-metadata).
5. Ask it to call `capture_merchant_page` with:

   ```json
   {
     "merchant_name": "Synthetic Maple Lane Fixture",
     "page_url": "https://stooge-slinging-divisible.ngrok-free.dev/demo/reviews",
     "capture_mode": "reviews",
     "max_review_screenshots": 3,
     "include_image": true
   }
   ```

   Ask the agent to report `review_capture.status`, `truncated`, the number of
   received image blocks, and what written text it can actually see. It should
   identify the content as synthetic. Refresh and the new connected Work call
   need your account verification; local tests do not establish their success.

### ngrok warning-page troubleshooting

An HTTP-200 blank page with 10 blocked ngrok font/CSS/script requests was traced
to ngrok's browser warning page, not the synthetic fixture. The capture now uses
ngrok's documented warning header only for our exact authorized fixture URL.
The permitted-host checks and redirect restrictions remain in place; do not
allow ngrok's asset hosts or disable the blank-page check to address this.

See [the confirmed diagnosis, all ten requests, test results, and restart commands](NGROK_FIXTURE_DEBUG.md).
The additional scoped-header regression suite is `.venv/bin/python test_ngrok_fixture.py`.

## Human-assisted review-image ingestion

The additional MCP tool **`load_review_screenshot(merchant_name, screenshot_id)`**
loads an operator-approved local image and returns its actual MCP image content.
The two existing tools, Playwright behavior, permitted-host policy, ngrok fixture
exception, DNS-rebinding protection, and `/mcp` endpoint are preserved. There are
now three tools. No new dependencies are required.

This fallback makes no browser requests. It does not download, copy, approve, or
interpret review images, visit a declared source URL, verify reviews, score
sentiment, or produce a merchant-risk conclusion.

### Approve screenshots locally

Use the fixed `approved_review_images/` directory. Read its complete
[operator procedure and metadata template](approved_review_images/README.md).
For each approved identifier, place exactly one `<identifier>.png`, `.jpg`, or
`.jpeg` and a matching `<identifier>.json` approval record. The record declares
the merchant, review source, source URL, capture date, permission basis, evidence
kind, `approved: true`, and the image's SHA-256 hash.

The identifier contains only 1–64 lowercase ASCII letters/digits, underscores,
and hyphens, beginning with a letter or digit. It is **not a filename, path, or
URL**. An identifier cannot select a different file through metadata. A merchant
label mismatch, missing approval, or changed hash fails without returning an image.

Files must be regular files with no symlinks, hardlinks, or special devices. The
directory itself cannot be a symlink. The loader opens it once and uses file
descriptors relative to that directory with `O_NOFOLLOW`, preventing traversal
and check/open symlink races. It applies bounded reads before decoding:

| Limit | Value |
| --- | --- |
| Image bytes | At most 2 MiB |
| Metadata bytes | At most 16 KiB |
| Width | 64–2048 pixels |
| Height | 64–4096 pixels |
| Total pixels | At most 8 million |
| Formats | One fully decodable PNG or JPEG frame, matching its filename |

The whole original image is returned, without cropping, resizing, or re-encoding.
PNG input produces `image/png`; JPEG input produces `image/jpeg`. Prefer readable
viewport-sized screenshots. Oversized images must be prepared locally and
reapproved by the operator; the MCP tool does not silently alter them.

The result has structured provenance plus the actual image block. Important fields:

- `evidence_origin: "operator_supplied"`, `automatic_capture_performed: false`.
- Operator-declared source, source URL and capture date, permission basis, and
  evidence kind (`operator_declared_reviews`, `synthetic_fixture`, or
  `authorized_validation_sample`).
- `success`, MIME type, width/height, byte size, SHA-256, and any error code/message.
- `review_content_verified: false`: success means the approved file was validated
  and delivered, not that reviews, business identity, or reuse rights were verified.

Only images permitted for this intended use should be approved. Approval records
are operator attestations, not an independent rights check. Do not assume public
reviews are licensed for reuse. The approval folder's images and records are
ignored by Git. Removing a record prevents future loads but cannot retract an
image already delivered to a client.

### Test without genuine third-party screenshots

The ingestion security tests use our existing visibly synthetic fixture PNG and
locally created neutral PNG/JPEG validation cards. They run without a browser or
external network access. A clearly labeled `synthetic-review-demo` record was
explicitly staged for this implementation's end-to-end test; it is not genuine
customer evidence. No third-party screenshot has been imported or approved.

```bash
cd /Users/atharvjoshi/Downloads/coding/merchant-risk-mcp
.venv/bin/python test_review_ingestion.py
MCP_TEST_URL=in-process .venv/bin/python test_mcp.py
.venv/bin/python test_capture_image.py
.venv/bin/python test_review_capture.py
.venv/bin/python test_capture_checks.py
.venv/bin/python test_ngrok_fixture.py
```

If using a fresh checkout, the approval directory intentionally contains no image
records. Follow the operator procedure to approve the project-owned synthetic
test PNG at `fixtures/ingestion/synthetic-reviews.png` if you want to repeat that
demo. Never label it as real customer evidence.

### Restart and verify actual HTTP MCP image delivery

Keep the existing ngrok tunnel running. Stop the existing MCP server first and
wait for it to release port 8000. Then start one server, preserving your current
browser host configuration:

```bash
cd /Users/atharvjoshi/Downloads/coding/merchant-risk-mcp
MCP_SCREENSHOT_ALLOWED_HOSTS=stooge-slinging-divisible.ngrok-free.dev .venv/bin/python server.py
```

The permitted-host variable above preserves the existing automatic synthetic
fixture capture; ingestion itself never visits the internet and does not need a
browser hostname permission. Keep the server Terminal and ngrok running. New
operator image/JSON pairs do not require another server restart.

In a second Terminal on this laptop, verify the staged synthetic image:

```bash
cd /Users/atharvjoshi/Downloads/coding/merchant-risk-mcp
.venv/bin/python check_review_ingestion.py \
  --merchant-name "Synthetic Maple Lane Fixture" \
  --screenshot-id synthetic-review-demo \
  --mcp-url http://127.0.0.1:8000/mcp
```

For the public tunnel, use the same command with
`--mcp-url https://stooge-slinging-divisible.ngrok-free.dev/mcp` instead, or your
current tunnel endpoint. The check decodes and verifies the actual client-returned
bytes, checks their SHA-256/dimensions, and saves them under
`screenshots/ingested-synthetic-review-demo-received.png` for visual inspection.
It does not import anything into the approval folder.

### Refresh ChatGPT Work and invoke the new tool

Open [ChatGPT Plugins](https://chatgpt.com/plugins), open **Merchant Risk Demo**,
select **Refresh**, and confirm that `load_review_screenshot` is listed with only
`merchant_name` and `screenshot_id`. Start a new Work conversation, select the
plugin, and ask for this call:

```json
{
  "merchant_name": "Synthetic Maple Lane Fixture",
  "screenshot_id": "synthetic-review-demo"
}
```

Ask the agent to confirm an actual image block was received and describe only
what it sees. It must identify this demo as synthetic and operator-supplied.
For genuine images, first follow the local approval procedure, then use the
approved merchant label and identifier. Do not pass a path or URL to the tool.

Local/HTTP MCP tests do not establish that Work has refreshed its tool metadata;
verify the new connected tool call in that conversation. See
[OpenAI's refresh instructions](https://developers.openai.com/plugins/deploy/connect-chatgpt#refresh-metadata).
