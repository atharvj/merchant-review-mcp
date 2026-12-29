"""Run against a running server: .venv/bin/python -m unittest tests.test_mcp"""

import json
import os
import unittest

from mcp import Client

MCP_URL = os.environ.get("MCP_TEST_URL", "in-process")


class MerchantRiskMCPTest(unittest.IsolatedAsyncioTestCase):
    async def test_tool_over_http(self):
        target = MCP_URL
        if target == "in-process":
            from server import mcp
            target = mcp
        async with Client(target, read_timeout_seconds=10) as client:
            tools = (await client.list_tools()).tools
            by_name = {tool.name: tool for tool in tools}
            self.assertEqual(set(by_name), {"evaluate_merchant_risk", "capture_merchant_page", "load_review_screenshot"})
            ingestion = by_name["load_review_screenshot"]
            self.assertEqual(set(ingestion.input_schema["required"]), {"merchant_name", "screenshot_id"})
            self.assertTrue(ingestion.annotations.read_only_hint)
            self.assertFalse(ingestion.annotations.open_world_hint)
            capture = by_name["capture_merchant_page"]
            self.assertEqual(set(capture.input_schema["required"]), {"merchant_name", "page_url"})
            self.assertIs(capture.input_schema["properties"]["include_image"]["default"], False)
            self.assertEqual(capture.input_schema["properties"]["capture_mode"]["default"], "page")
            self.assertEqual(capture.input_schema["properties"]["max_review_screenshots"]["maximum"], 3)
            from capture.merchant_capture import CaptureResult
            self.assertEqual(capture.output_schema, CaptureResult.model_json_schema())
            self.assertFalse(capture.annotations.read_only_hint)
            self.assertTrue(capture.annotations.open_world_hint)
            tool = by_name["evaluate_merchant_risk"]
            self.assertEqual(tool.input_schema["required"], ["merchant_name"])
            self.assertIn("website_url", tool.input_schema["properties"])
            self.assertIsNotNone(tool.output_schema)
            self.assertTrue(tool.annotations.read_only_hint)
            self.assertFalse(tool.annotations.open_world_hint)

            for name, level in (
                ("Demo Safe Store", "LOW"),
                ("Demo Review Store", "MEDIUM"),
                ("Demo Risk Store", "HIGH"),
                ("Unlisted Example Store", "UNKNOWN"),
            ):
                with self.subTest(merchant=name):
                    arguments = {"merchant_name": name}
                    result = await client.call_tool("evaluate_merchant_risk", arguments)
                    self.assertFalse(result.is_error)
                    data = result.structured_content
                    self.assertEqual(
                        set(data), {"merchant_name", "risk_level", "reason", "demo_only"}
                    )
                    self.assertEqual(data["merchant_name"], name)
                    self.assertEqual(data["risk_level"], level)
                    self.assertIs(data["demo_only"], True)
                    self.assertIn("No real risk assessment", data["reason"])
                    print(json.dumps(data, indent=2))

                    # Adding a URL cannot change the result, even for UNKNOWN.
                    arguments["website_url"] = "https://unused.example"
                    repeated = await client.call_tool("evaluate_merchant_risk", arguments)
                    self.assertFalse(repeated.is_error)
                    self.assertEqual(repeated.structured_content, data)

            invalid = await client.call_tool("evaluate_merchant_risk", {})
            self.assertTrue(invalid.is_error)  # SDK rejects a missing required name.


if __name__ == "__main__":
    unittest.main(verbosity=2)
