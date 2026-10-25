# Successful live review screenshot — Ave Coffee / Mangrove

Verified October 24, 2026 (America/Chicago). Capture timestamps in the MCP metadata are UTC, early October 25.

**Outcome: success.** The existing connected `capture_merchant_page` MCP tool captured Mangrove's own public interface displaying a real published user review about an identifiable café. It returned a genuine, readable PNG image block. The image was received and visually read in this conversation, saved from the exact returned payload, and independently reproduced through the official Python MCP HTTP client. No controlled-page recreation, synthetic content, dataset benchmark, new MCP tool or paid API was needed.

The repository includes the unchanged [client-received PNG](evidence/mangrove/ave-coffee-review.png)
with its [source and license attribution](evidence/mangrove/README.md). The original
local screenshot paths below are retained as capture evidence.

## Merchant and exact source

- **Ave Coffee**, Ząbkowska 28, Warsaw, Poland. The merchant's own site specifies unit 41: https://avecoffee.pl/ . This is not Caffe Paradiso and is not near UIUC.
- Mangrove's subject: `geo:52.2539263,21.0428884?q=Ave%20Coffee&u=30`.
- Linked OpenStreetMap object: https://www.openstreetmap.org/node/9937389408 . Its name, coordinates, street number and website match the merchant's official site. The source XML was retained in `diagnostics/mangrove/business-osm.xml`. OpenStreetMap data is attributed to OpenStreetMap contributors under ODbL: https://www.openstreetmap.org/copyright . No map tiles were downloaded.
- Author's published nickname: **eigenval**.
- Review issue time from the signed record: **2026-10-22T12:11:18Z**.
- Exact written review, unchanged: **“A tiny cafe that serves and sells locally-roasted beans. Lovely service.”**
- Review identifier/signature: `1f0YGeiiZtPkhVFAdJKJxoIK_Jn41Rk0xpQ_r-YHxYK3DWVUIHXAFSZXYOSnTwfxEktBKJGYvDOmRvtNis_Gsg`.
- Public platform page captured: https://mangrove.reviews/list?signature=1f0YGeiiZtPkhVFAdJKJxoIK_Jn41Rk0xpQ_r-YHxYK3DWVUIHXAFSZXYOSnTwfxEktBKJGYvDOmRvtNis_Gsg
- Official API source: https://api.mangrove.reviews/review/1f0YGeiiZtPkhVFAdJKJxoIK_Jn41Rk0xpQ_r-YHxYK3DWVUIHXAFSZXYOSnTwfxEktBKJGYvDOmRvtNis_Gsg
- Original originating client, as declared by the review: https://mapcomplete.org/cafes_and_pubs.html?z=14.5&lat=52.2539263&lon=21.0428884#node/9937389408 . The screenshot was taken on Mangrove, not on MapComplete.

This is a genuine external published review, not text authored for this project. Its ES256 JWT signature was verified with its public key; all signed text/rating/date/metadata match the API record. The API reorders the subject URI's query parameters, so parsed URI equivalence was checked. A valid signature does not verify a purchase, real-world reviewer identity, or the truth of the review. No sentiment or merchant-risk conclusions are asserted.

## Permission and attribution

Mangrove's current terms explicitly permit attributed reuse of its openly licensed reviews: https://mangrove.reviews/terms , section 8. The service provides a documented public retrieval API: https://docs.mangrove.reviews/ . This review has **no license override**, so the terms' default **CC BY 4.0** applies: https://creativecommons.org/licenses/by/4.0/ . Imported reviews can instead specify CC BY-SA 4.0; the per-review metadata must be checked rather than assuming one license for every record. The API software's Apache license is distinct from the review-content license.

Credit for this review: **eigenval, review of Ave Coffee, via MapComplete and Mangrove / Open Reviews Association; CC BY 4.0**. Use the original review link above when sharing the screenshot. Review text is unchanged. We captured the platform's rendered page without replacing, translating or inventing content. The captured UI shows the author, merchant, date, origin, OSM reference and Mangrove's CC BY 4.0 footer. No endorsement is implied.

The exact fetched terms HTML is retained in `diagnostics/mangrove/terms.html`. The `/robots.txt` response was HTTP 200 **HTML**, not a valid robots policy; it is retained as `robots-response.html`. Authorization here is based on the express review reuse terms and documented public API, not on an assumed robots permission. No challenge, login or access-control bypass was attempted.

## Bounded local-business investigation

The documented `GET /reviews` API was queried first, before assuming local reviews existed:

| Lookup | Actual result |
| --- | --- |
| `q=Paradiso`, written reviews, examples excluded, limit 20 | HTTP 200, 3 reviews, all unrelated businesses outside Urbana; no Caffe Paradiso match. |
| `q=Urbana`, written reviews, examples excluded, limit 20 | HTTP 200, 0 reviews. |
| `GET /geo?xmin=-88.30&ymin=40.05&xmax=-88.15&ymax=40.16` | HTTP 200, 0 reviews in this UIUC/Urbana/Champaign-area bounding box. |
| `q=coffee`, written reviews, examples excluded, limit 12 | HTTP 200, 12 reviews; selected the identifiable Ave Coffee review. |

The actual URLs, timestamps and responses are in `diagnostics/mangrove/paradiso.json`, `urbana.json`, `uiuc-box.json` and `coffee.json`. An initial radius-subject query returned HTTP 400 and was not treated as evidence of absence; it was replaced by the documented geographic bounding-box endpoint. These bounded results do not prove no local reviews exist under any identifier. Once the real Warsaw café review was found, the search stopped. No Google Places request, billing activation or API key was needed.

## Actual MCP delivery evidence

- Exact connected-plugin client image: `screenshots/ave-coffee-mangrove-mcp-received.png`.
- **1280 × 900 PNG, 75,000 bytes**, uncropped.
- SHA-256: `e5f321de14a16ad403bd7b137570cf31d9f2ac48790609cf65d43a121928e12b`.
- Full actual plugin response, including the base64 **image/png** content block: `diagnostics/mangrove/mcp-plugin-response.json`.
- Readable summary/proof: `diagnostics/mangrove/image-delivery-proof.json`.
- API review including signature/JWT: `diagnostics/mangrove/selected-review.json`.
- Signature verification result: `diagnostics/mangrove/jwt-verification.json`.
- Independently reproduced public HTTP capture: `diagnostics/mangrove/public-http-capture.log`.

The actual connected-plugin response reported:

```json
{
  "success": true,
  "http_status": 200,
  "content_status": "useful_content",
  "error": null,
  "blocked_request_count": 12,
  "review_capture": null
}
```

`review_capture` is null because **page mode** was used. Written-review retrieval was confirmed separately by actually reading the returned PNG and matching it to the API text, rather than inferring it from HTTP 200 or the screenshot's existence. The exact returned base64 decoded to the saved file; its pixels match the full original screenshot. A separate repeat with the same registered tool confirmed that the exact review and merchant heading were visible, with the complete review inside the viewport at the platform's native 14px font.

## Preserved restrictions and blocked ancillary resources

No project Python implementation, tests, dependency pins, HTTP endpoint or transport-security configuration changed. Only the existing server's runtime `MCP_SCREENSHOT_ALLOWED_HOSTS` was extended with the exact names `mangrove.reviews` and `api.mangrove.reviews`; the existing tunnel hostname was retained. No wildcard hosts, arbitrary paths, stealth, proxy rotation, CAPTCHA bypass or relaxed redirect rules were added.

The 12 blocked requests were inspected during a repeat using temporary observation hooks around the same production capture tool. See `diagnostics/mangrove/network-and-layout-check.json`:

- Eight image GETs to `a.tile.openstreetmap.org`, `b.tile.openstreetmap.org`, `c.tile.openstreetmap.org`: hosts not permitted.
- Two stylesheet GETs to `cdn.jsdelivr.net`, `fonts.googleapis.com`: hosts not permitted.
- One identity lookup GET to `open-reviews.net`: host not permitted.
- One aggregate-data POST to `api.mangrove.reviews`: method not permitted; production capture remains GET/HEAD only.

The map is consequently blank and aggregate/profile decorations may be incomplete. The requested written review, author and merchant heading are nevertheless visibly present and readable. These ancillary failures were not concealed or bypassed. The review page's GET data request succeeded within the existing host restrictions.

## Exact reproduction and test commands

The updated runtime configuration is already running on localhost port 8000. Keep the existing `ngrok http 8000` process running unchanged. No second server or tunnel is needed.

To reproduce the actual HTTP MCP capture using the existing test script:

```sh
cd /Users/atharvjoshi/Downloads/coding/merchant-risk-mcp
.venv/bin/python test_capture.py \
  --include-image \
  --mcp-url https://stooge-slinging-divisible.ngrok-free.dev/mcp \
  --merchant-name 'Ave Coffee — Warsaw, Poland' \
  --page-url 'https://mangrove.reviews/list?signature=1f0YGeiiZtPkhVFAdJKJxoIK_Jn41Rk0xpQ_r-YHxYK3DWVUIHXAFSZXYOSnTwfxEktBKJGYvDOmRvtNis_Gsg'
```

The script prints the new original and client-received PNG paths. Inspect the received image:

```sh
open screenshots/ave-coffee-mangrove-mcp-received.png
```

Run all existing regressions and the actual running HTTP tool/schema check:

```sh
MCP_TEST_URL=in-process .venv/bin/python -m unittest discover -p 'test_*.py' -v
.venv/bin/python test_mcp.py
```

**Actual results:** 59 regression tests passed in 33.670 seconds; the separate HTTP tool test passed; the public HTTP image test passed. Logs are saved in `diagnostics/mangrove/`. Hashes confirmed all pre-existing Python files and `requirements.txt` unchanged. No new benchmark or unrelated tool was added.

If a future restart is needed, stop the existing `server.py` process with Control-C in its terminal, then run:

```sh
MCP_SCREENSHOT_ALLOWED_HOSTS=stooge-slinging-divisible.ngrok-free.dev,mangrove.reviews,api.mangrove.reviews \
  .venv/bin/python server.py
```

This keeps Chromium visible by default. To repeat in a new ChatGPT Work conversation, select Merchant Risk Demo and request `capture_merchant_page` with the exact public review URL above, `merchant_name="Ave Coffee — Warsaw, Poland"`, `capture_mode="page"`, `include_image=true`. The connected plugin was actually invoked successfully during this assignment; this is not merely a proposed test. No metadata refresh is necessary because no tools/schemas changed.
