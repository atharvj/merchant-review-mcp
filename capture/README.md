# Screenshots

After [setup](../README.md#run-locally), use the main MCP service or run the original three capture and demo tools separately on port 8000 with `MCP_BROWSER_HEADLESS=1 .venv/bin/python server.py`.

Call `capture_merchant_page` with `merchant_name`, `page_url` and `include_image: true`. Set `capture_mode` to `reviews` to look for written reviews. Set `max_review_screenshots` to 1, 2 or 3. Check the content status before treating an image as review evidence.

Only capture sites you have permission to test. Set `MCP_SCREENSHOT_ALLOWED_HOSTS` to comma-separated exact hostnames. Books to Scrape is a practice site allowed by default.

The [local image tool](../approved_review_images/README.md) keeps operator-supplied screenshots separate. Developer checks now run as modules from the root, for example `.venv/bin/python -m scripts.check_capture --headless --include-image`.
