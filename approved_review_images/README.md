# Operator-approved images only

Placing an image and an approved metadata record here makes that image readable
by MCP clients connected to this server. No upload, download, copying, or approval
is performed by `load_review_screenshot`. Approval is your declaration of permitted
use, not an independent license/rights verification by the server.

Choose an identifier matching `[a-z0-9][a-z0-9_-]{0,63}`, for example
`paradiso-approved-01`. Use two regular files, with no links or subdirectories:

- `paradiso-approved-01.png` (or `.jpg`/`.jpeg`, exactly one).
- `paradiso-approved-01.json` with the metadata below.

Limits: image <= 2 MiB, metadata <= 16 KiB; width 64–2048, height 64–4096,
at most 8 million pixels; one PNG/JPEG frame. Files must decode fully and match
their filename format. Images are delivered whole, without resizing or cropping.
Prepare readable viewport images locally before approval if a file is too large.

## Local operator procedure

1. Confirm you have permission to store and send the image to the connected AI
   client. Review the content, source, merchant identity, and any personal data.
   Public visibility alone is not permission. Do not import review-site images
   automatically, use symlinks, or copy unapproved third-party files here.
2. Copy only your approved file into this directory under the chosen identifier.
   The MCP tool never accepts the original path as an argument.

   ```bash
   cp "/path/to/your-permitted-screenshot.png" approved_review_images/paradiso-approved-01.png
   ```

   Replace the placeholder with your own approved source file. This is a manual
   operator action, not a command the MCP tool runs or an instruction to download
   review images from a third-party website.
3. From the project root, calculate its hash:

   ```bash
   shasum -a 256 approved_review_images/paradiso-approved-01.png
   ```

4. Save this JSON alongside it, replacing every example value with your actual
   declarations. This example does not approve any Caffe Paradiso review:

   ```json
   {
     "approved": true,
     "merchant_name": "REPLACE WITH EXACT MERCHANT LABEL",
     "declared_review_source": "REPLACE WITH REVIEW PLATFORM OR SOURCE",
     "source_url": "https://example.com/actual-source-page",
     "capture_date": "2026-10-24",
     "permission_basis": "REPLACE WITH YOUR DOCUMENTED PERMISSION BASIS AND USE SCOPE",
     "sha256": "REPLACE_WITH_THE_64_CHARACTER_LOWERCASE_SHA256",
     "evidence_kind": "operator_declared_reviews"
   }
   ```

   The source URL is provenance text, never visited by this tool. Use an actual
   HTTP(S) source reference without credentials. `capture_date` is an ISO calendar
   date. These declarations are not independently authenticated.
5. Invoke `load_review_screenshot` with the matching merchant name and
   `screenshot_id: "paradiso-approved-01"`. No restart is needed for a newly approved
   pair. A merchant-label mismatch or changed file hash fails without an image.

`evidence_kind` must be `operator_declared_reviews`, `synthetic_fixture`, or
`authorized_validation_sample`. Test assets must never be described as genuine
customer reviews. The project-owned demo record `synthetic-review-demo`, if
installed for end-to-end testing, is explicitly synthetic.

To withdraw an image, remove its JSON approval record first, then remove the image.
The tool does not create caches or copies of loaded images. This does not retract
images already delivered to a client; handle those according to your agreed use.
Do not commit operator images or metadata: this directory ignores both in Git.
