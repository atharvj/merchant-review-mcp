# Approved screenshots

Put a screenshot you have permission to share here as `my-review.png` (or `.jpg`/`.jpeg`), with a matching `my-review.json`. These files stay out of Git.

Get the image hash with `shasum -a 256 approved_review_images/my-review.png`, then fill in the following record.

```json
{
  "approved": true,
  "merchant_name": "Merchant name",
  "declared_review_source": "Review source",
  "source_url": "https://example.com/review",
  "capture_date": "2026-11-07",
  "permission_basis": "Why you have permission to share this image",
  "sha256": "Paste the image hash here",
  "evidence_kind": "operator_declared_reviews"
}
```

Call `load_review_screenshot` with that merchant name and `screenshot_id="my-review"`.
Use lowercase letters, numbers, hyphens or underscores for IDs. Paths and links are rejected.
Images must be PNG/JPEG, at most 2 MiB, 64–2048 pixels wide, 64–4096 high and at most 8 million pixels. Symlinks aren't accepted.

For test images, use `synthetic_fixture` or `authorized_validation_sample` as the evidence kind. Remove the JSON record to stop serving an image.

The image-loading tests use a [screenshot](../fixtures/ingestion/synthetic-reviews.png) of the project's [synthetic review page](../fixtures/reviews.html). All names and reviews in the fixture are fictional.
