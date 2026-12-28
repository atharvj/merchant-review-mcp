# Review API v1

Start with the returns case. Show `result.seller`, `result.summary.text` and the first question. Compare the two policy excerpts using `conflicts[0].evidence_ids` and the `result.evidence` dictionary. Each ID belongs to its run. All examples and images are synthetic.

[Request schema](https://raw.githubusercontent.com/atharvj/merchant-review-mcp/9aa8dfd1652e60a258f74228f97e94cb9b9ca7f3/examples/reviews/request.schema.json) · [Run schema](https://raw.githubusercontent.com/atharvj/merchant-review-mcp/9aa8dfd1652e60a258f74228f97e94cb9b9ca7f3/examples/reviews/run.schema.json) · [Store policy PNG](https://raw.githubusercontent.com/atharvj/merchant-review-mcp/9aa8dfd1652e60a258f74228f97e94cb9b9ca7f3/examples/reviews/images/store-policy.png) · [Seller policy PNG](https://raw.githubusercontent.com/atharvj/merchant-review-mcp/9aa8dfd1652e60a258f74228f97e94cb9b9ca7f3/examples/reviews/images/seller-policy.png)

| Case | Request | Response | What to show |
| --- | --- | --- | --- |
| Returns | [POST body](https://raw.githubusercontent.com/atharvj/merchant-review-mcp/9aa8dfd1652e60a258f74228f97e94cb9b9ca7f3/examples/reviews/returns.request.json) | [Complete](https://raw.githubusercontent.com/atharvj/merchant-review-mcp/9aa8dfd1652e60a258f74228f97e94cb9b9ca7f3/examples/reviews/returns.json) | USD 64 vs 100 median (−36%). Exclude the USD 39 refurbished offer. Show two unverified allegations and the possible policy conflict. |
| Payment | [POST body](https://raw.githubusercontent.com/atharvj/merchant-review-mcp/9aa8dfd1652e60a258f74228f97e94cb9b9ca7f3/examples/reviews/payment.request.json) | [Complete](https://raw.githubusercontent.com/atharvj/merchant-review-mcp/9aa8dfd1652e60a258f74228f97e94cb9b9ca7f3/examples/reviews/payment.json) | New payment domain, same seller and terms. One prompt refund, zero complaints. |
| Service | [POST body](https://raw.githubusercontent.com/atharvj/merchant-review-mcp/9aa8dfd1652e60a258f74228f97e94cb9b9ca7f3/examples/reviews/service.request.json) | [Partial](https://raw.githubusercontent.com/atharvj/merchant-review-mcp/9aa8dfd1652e60a258f74228f97e94cb9b9ca7f3/examples/reviews/service.json) | Pricing doesn't apply. Reviews are unverified. Keep the cancellation policy visible. |

## Try it locally

In Terminal 1, run from a clean checkout. Leave this process running until you press Control-C. The report demo needs no keys or browser install.

```sh
git clone --branch feature/review-report-v1 --single-branch https://github.com/atharvj/merchant-review-mcp.git
cd merchant-review-mcp
python3.12 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python -m review_api --fixtures
```

In Terminal 2, start in the same repository root. Replace `returns` with `payment` or `service` to switch cases. The image command applies to returns.

```sh
base=http://127.0.0.1:8010/v1/reviews
id=$(curl -fsS "$base" -H 'Content-Type: application/json' --data-binary @examples/reviews/returns.request.json | .venv/bin/python -c 'import json,sys; print(json.load(sys.stdin)["run_id"])')
sleep 1
curl -fsS "$base/$id" | .venv/bin/python -m json.tool
echo "$base/$id/evidence/store-policy"
```

Open the printed URL in a browser. Use `seller-policy` for the other image. Static sample IDs illustrate the format. Use the ID from POST for local requests. For a separate frontend dev server, proxy only `/v1/reviews` to the loopback server and set the upstream Host and Origin to match that server. Keep credentials out of the browser.

## Client behavior

- POST returns 202 and a `Location` header. Use the supplied fixture identity. Optional location and product/review URLs must match the selected case if supplied. Live mode returns 503 `live_unavailable`.
- Poll GET `/v1/reviews/{run_id}` while `queued` or `running`. A fast run may skip a visible loading state. Render `result` for `complete` and `partial`. For `failed`, show `error` (`timeout` after 10 seconds or `execution_failed`).
- Show each section's coverage, reason codes and gaps separately. Label allegations as unverified. A null count means unknown. Blocked sources only explain gaps.
- For a non-null image, GET `/v1/reviews/{run_id}/evidence/{evidence_id}` returns PNG bytes. Show “Image unavailable” when null or missing. No filesystem access is needed.
- Handle 422 invalid input or fixture mismatch, 413 oversized body, 409 pending image, 404 unknown run/evidence or missing image, and 503 busy. The local process keeps up to 128 runs in memory. Restarting clears them.
- MCP at `http://127.0.0.1:8010/mcp` shares these runs via `start_review` (wrap the POST body in `request`), `get_review` and `get_review_image`. The original `server.py` command stays unchanged.

Run `.venv/bin/python -m unittest test_review_api` offline. Regenerate JSON and schemas with `.venv/bin/python -m review_api.export`.
