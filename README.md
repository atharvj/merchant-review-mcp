# Merchant Review MCP

A small Python MCP server that lets ChatGPT Work take screenshots of merchant pages and read them.

I used Playwright for browser capture and the official MCP SDK to send the screenshots back as images. It can also capture review sections or load an approved screenshot saved locally.

I tested it with a real review of Ave Coffee on Mangrove, and ChatGPT could read the returned image.

[Example screenshot](evidence/mangrove/ave-coffee-review.png)
