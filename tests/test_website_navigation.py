import os
import socket
import unittest
from unittest.mock import patch

from website.navigation import Navigator, Reply, get_document

ROOT = "https://store.example/"
NEXT = "https://seller.example/item"


class NavigationTests(unittest.IsolatedAsyncioTestCase):
    async def test_bad_hops_never_sent(self):
        for target in ("http://store.example", "https://invalid.example/shop", "https://127.0.0.1/",
                       "https://store.example/submit", "https://store.example/cart", NEXT + "?token=hidden",
                       "https://user:pass@store.example/", "https://store.example:444/path"):
            pages = {ROOT: Reply(302, location=target)}
            if target.endswith(("cart", "submit")):
                pages[target] = Reply(200)
            nav = Navigator(ROOT, pages)
            visit, body = await nav.visit("storefront", ROOT)
            self.assertEqual(nav.sent, [ROOT])
            self.assertIsNone(body)
            self.assertIsNone(visit.final_url)
            self.assertNotIn("hidden", visit.model_dump_json())

    async def test_loop_and_limit(self):
        pages = {ROOT: Reply(301, location=NEXT), NEXT: Reply(302, location=ROOT)}
        nav = Navigator(ROOT, pages)
        visit, _ = await nav.visit("checkout", ROOT)
        self.assertEqual(visit.outcome, "redirect-loop")
        self.assertEqual(nav.sent, [ROOT, NEXT])
        pages = {ROOT + str(n): Reply(302, location=f"/{n+1}") for n in range(6)}
        nav = Navigator(ROOT, pages)
        visit, _ = await nav.visit("storefront", ROOT + "0")
        self.assertEqual(visit.outcome, "redirect-limit")
        self.assertEqual(len(nav.sent), 4)

    async def test_live_gate_is_separate_from_host_permission(self):
        with patch.dict(os.environ, {"MCP_SCREENSHOT_ALLOWED_HOSTS": "store.example,seller.example",
                                     "WEBSITE_READ_ONLY_URLS": ""}), patch(
            "website.navigation.get_document", return_value=Reply(302, location=NEXT)
        ) as get:
            visit, body = await Navigator(ROOT).visit("storefront", ROOT)
            get.assert_called_once_with(ROOT)
            self.assertEqual(visit.outcome, "read-only-approval-required")
            self.assertIsNone(body)

    def test_mixed_dns_denied_before_socket(self):
        for addr in ("127.0.0.1", "10.1.1.1", "::1", "::ffff:127.0.0.1", "169.254.169.254", "ff02::1"):
            with patch.object(socket, "getaddrinfo", return_value=[
                (2, 1, 6, "", ("8.8.8.8", 443)), (2, 1, 6, "", (addr, 443))
            ]), patch.object(socket, "create_connection") as connect:
                with self.assertRaises(PermissionError):
                    get_document(ROOT)
                connect.assert_not_called()

    def test_public_ip_pinned_and_tls_name_preserved(self):
        with patch.object(socket, "getaddrinfo", return_value=[(2, 1, 6, "", ("8.8.8.8", 443))]) as dns, \
                patch.object(socket, "create_connection") as connect, \
                patch("ssl.create_default_context") as tls, \
                patch("http.client.HTTPSConnection") as https:
            get_document(ROOT)
            dns.assert_called_once()
            connect.assert_called_once_with(("8.8.8.8", 443), timeout=6)
            tls.return_value.wrap_socket.assert_called_once_with(connect.return_value, server_hostname="store.example")
            self.assertEqual(https.return_value.request.call_args.args, ("GET", "/"))
