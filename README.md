# Merchant Risk MCP

I built a Python MCP server for my Credio internship that lets ChatGPT Work capture webpages and receive screenshots it can read.

## What I proved

ChatGPT Work called my tool, captured a real published review of **Ave Coffee in Warsaw** from **Mangrove Reviews**, and read the returned PNG.

[View the screenshot](evidence/mangrove/ave-coffee-review.png) · [Source and proof](LIVE_REVIEW_EVIDENCE.md)

## What it does

- **Capture pages and review sections** using Playwright.
- **Return actual images** through MCP, alongside capture details.
- **Load operator-approved screenshots** from a protected local folder.
- **Demonstrate merchant-risk results** with fictional examples only.

Built with **Python, the official MCP SDK, Playwright and Chromium**. Includes 59 tests. Browser access is restricted to approved hosts; blocked pages are reported as failures.

The captured review is by **eigenval**, shared through Mangrove under **CC BY 4.0**. [Full attribution](evidence/mangrove/README.md).

[Setup and testing](TECHNICAL_GUIDE.md) · [Optional sentiment experiment](SENTIMENT_EVALUATION.md)
