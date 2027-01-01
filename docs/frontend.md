# Frontend handoff · v2

Use the [README server](../README.md#run-locally) if it is already running. Otherwise, after installation, run `.venv/bin/python -m review_api --fixtures --master` from the repository root. Leave it running at `http://127.0.0.1:8010`.

In a second terminal, open the same directory and run `.venv/bin/python -m scripts.smoke`. It starts a synthetic investigation through MCP, polls, compares HTTP results and verifies the bytes of every image. Stop the server with Ctrl-C.

## Public URL investigations

For local public-page testing, start this server in place of the default demo server. Leave it running on loopback.

```sh
.venv/bin/python -m review_api --fixtures --master --public-web
```

In another terminal, submit a [URL request](../examples/investigation/url.schema.json).

```sh
curl -i http://127.0.0.1:8010/v2/investigations/url \
  -H 'Content-Type: application/json' \
  -d '{"url":"https://www.adafruit.com/product/3400","search":false}'
```

The MCP equivalent is `investigate_url` with `{"request":{"url":"https://www.adafruit.com/product/3400","search":false}}`. Search defaults to true and sends public terms to an external service. See [access and privacy](../investigation/README.md#public-url-mode). Both accept `merchant_name`, `location`, `business_type`, `product_urls`, `competitor_urls` and `review_urls`. The last three take arrays. Show the analyst which inputs were supplied. Label review evidence with `kind=api` as a local transcript. For price evidence, `origin=retail-catalog` may have a response hash and provider ID without an image. `origin=cheapshark` is a third-party quote.

Read the `Location` header from the 202 response, or poll `get_investigation` using the returned `run_id`. Reuse the existing v2 report, cancellation, history and image calls below. The expanded request carries `public_entry`. Keep the original request to resubmit. The normal start route rejects this flag. Display missing prices and inaccessible sources explicitly. Render quotations as plain text. Stop the local server with Ctrl-C.

## Wire contract

| Action | HTTP relative to the base | MCP at `/mcp` |
| --- | --- | --- |
| Start from a URL, local opt-in | POST `/v2/investigations/url` | `investigate_url(request, idempotency_key?)` |
| Start | POST `/v2/investigations` with JSON | `start_investigation(request, idempotency_key?)` |
| Read progress or previous report | GET `/v2/investigations/{run_id}` | `get_investigation(run_id)` |
| Fetch original | GET `/v2/investigations/{run_id}/evidence/{evidence_id}` | `get_review_image(run_id, evidence_id)` |
| Cancel work, keep record | DELETE `/v2/investigations/{run_id}` | `cancel_investigation(run_id)` |
| Browse history | GET `/v2/investigations` | `list_investigations(filters?)` |
| Permanently delete terminal run | DELETE `/v2/history/{run_id}`, operator only | unavailable |

Send the [request](../examples/investigation/request.json) unchanged with Content-Type application/json. MCP uses named arguments. An optional `Idempotency-Key` header accepts 1–128 ASCII letters, digits, periods, hyphens or underscores. Reuse the same key and body for a retry. Reusing a key for a different request returns 409. Keys expire with the record. POST returns 202 with the current run and a relative Location, including on replay. Poll about once per second while queued or running. Back off on 503.

[Request schema](../examples/investigation/request.schema.json) · [Run schema](../examples/investigation/run.schema.json) · [History schema](../examples/investigation/history.schema.json) · [Filter schema](../examples/investigation/filters.schema.json) · [Error schema](../examples/investigation/error.schema.json)

[Queued](../examples/investigation/queued.json) → [Running](../examples/investigation/running.json) → [Completed](../examples/investigation/run.json) / [Partial](../examples/investigation/partial.json) / [Failed](../examples/investigation/failed.json) / [Cancelled](../examples/investigation/cancelled.json)

* Use `schema_version`, `run_id` and UTC `created_at` / `updated_at`. Display each `progress` state and detail independently. Only completed and partial runs have `result`. Partial results can have absent specialists. A timeout can preserve completed work. An interrupted process leaves a failed record with `error: interrupted` on restart.
* Display `executive_summary`, `coverage`, `limitations` and `questions`. Each `relationships` item has basis, explanation, relevance, limitation, supporting `evidence_ids` and `counterevidence`. Use `citations[].role`, exact quote and review ID to distinguish statements in a shared image. Match the included review with the same local evidence ID and review ID in `reviews.records`. Its `box` is left, top, width and height in pixels. Older records may omit citations.
* Map image keys through `result.evidence`. Use the **full dictionary key** in the endpoint. The nested specialist uses `local_id`. HTTP returns original PNG or JPEG bytes. MCP returns base64 image content. Check `sha256` before display. Keep source URLs and UTC capture times visible. Treat all text as untrusted plain text. Never render scraped HTML.
* Customer accounts are unverified. Keep general, targeted, seller and operator samples distinct. Unknown resolution differs from an outstanding incident. Keep price decimals as strings and use the currency field. Null means unavailable. `plan` and `synthesis` describe choices. `usage.models` gives per-lane inference counts. Model questions are unconfirmed.
* [History](../examples/investigation/history.json) is newest first. Use `?merchant=lark&status=completed&since=2026-01-01&until=2026-12-31&limit=20&offset=0`. Merchant is a case-insensitive substring. Dates are inclusive UTC creation dates. Limit 1–100. Use `next_offset` until null. Refresh from zero if new records arrive.
* [Application errors](../examples/investigation/error.json) include 403 forbidden, 404 missing report or image, 409 pending or conflicting key, 413 oversized request, 422 invalid input and 503 busy, disabled or unavailable. Check HTTP status first. Host, Origin, proxy and protocol failures may be plain text. v1 [fixture envelopes](../examples/reviews/README.md) remain supported.

```sh
base=http://127.0.0.1:8010/v2/investigations
id=$(curl -fsS "$base" -H 'Content-Type: application/json' -d @examples/investigation/request.json | .venv/bin/python -c 'import json,sys;print(json.load(sys.stdin)["run_id"])')
while true; do
  state=$(curl -fsS "$base/$id" | .venv/bin/python -c 'import json,sys;print(json.load(sys.stdin)["status"])')
  case "$state" in
    queued|running) sleep 1 ;;
    completed|partial) break ;;
    *) echo "No report available"; break ;;
  esac
done
# For this completed synthetic run
eid=$(curl -fsS "$base/$id" | .venv/bin/python -c 'import json,sys;print(next(iter(json.load(sys.stdin)["result"]["evidence"])))')
mkdir -p screenshots
curl -fsS "$base/$id/evidence/$eid" -o "screenshots/$id.png"
```

## Trust boundary

Use a trusted single-user machine. The local listener has no login. Anyone able to reach it with the allowed Host can read that workspace. Keep it on loopback and never tunnel it. A browser client can use a same-origin development proxy. For example, in Vite’s server configuration, restrict the listener and proxy only investigation routes. Reject foreign browser origins before rewriting the header.

```js
server: {
  host: '127.0.0.1', port: 5173, strictPort: true, cors: false,
  proxy: {
    '^/v2/investigations(?:/|[?]|$)': {
      target: 'http://127.0.0.1:8010', changeOrigin: true,
      bypass(req, res) {
        const origin = req.headers.origin
        if (req.headers.host !== '127.0.0.1:5173' ||
            (origin && origin !== 'http://127.0.0.1:5173') ||
            (!origin && !['GET','HEAD'].includes(req.method))) return false
        req.headers.origin = 'http://127.0.0.1:8010'
      }
    }
  }
}
```

Keep cloud identity, model configuration and deletion secrets on a trusted server. In production authenticate users and map each to an authorized workspace before forwarding any operation. Never accept a browser-supplied workspace as authorization.

## Private storage

`REVIEW_STATE_DIR` defaults to `.local-state` and `REVIEW_WORKSPACE` to `local`. Use a separate private root outside Git and separate OS permissions per operator. One process owns a workspace. Each v2 report and its original image bytes share a SQLite transaction. Identical images within a run reuse bytes. Reads validate the original checksums. This avoids dangling file paths and keeps backups simple. Stop the process before copying a database. The legacy specialists still use bounded caches. CLI exports have separate retention.

By default no reports expire. Positive `REVIEW_RETENTION_DAYS` expires records older than that many days by last update at startup. Back up before enabling. Permanent deletion is disabled unless `REVIEW_DELETE_TOKEN_FILE` points to a private file with a random token of at least 32 characters. Only an authorized operator should send `Authorization: Bearer <token>` to the deletion route. Deletion removes the report, key and image rows. Backups must be handled separately. Local SQLite relies on filesystem protections and disk encryption.
