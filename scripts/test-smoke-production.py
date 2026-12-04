#!/usr/bin/env python3
"""Regression coverage for proxy responses and interrupted production requests."""

import importlib.util
from http.client import IncompleteRead
from pathlib import Path
import unittest
from unittest.mock import patch


spec = importlib.util.spec_from_file_location(
    "smoke_production", Path(__file__).with_name("smoke-production.py")
)
smoke = importlib.util.module_from_spec(spec)
spec.loader.exec_module(smoke)


class ProductionSmokeTest(unittest.TestCase):
    def test_edge_holding_page_has_actionable_error(self):
        with patch.object(smoke, "request", return_value=(
            b"<html>Applying secure edge configuration</html>",
            {"Content-Type": "text/html"},
        )):
            with self.assertRaisesRegex(RuntimeError, "example.test.*non-JSON.*text/html"):
                smoke.request_json("https://example.test/w/api.php")

    def test_transient_transport_errors_retry(self):
        for error in (TimeoutError("read timed out"), ConnectionResetError(), IncompleteRead(b"")):
            with self.subTest(error=type(error).__name__), \
                    patch("sys.argv", ["smoke", "--attempts", "2", "--delay", "0"]), \
                    patch.object(smoke, "configured_hosts", return_value=["example.test"]), \
                    patch.object(smoke, "smoke", side_effect=[error, "healthy"]) as probe, \
                    patch.object(smoke.time, "sleep"):
                smoke.main()
                self.assertEqual(probe.call_count, 2)

    def test_skin_probe_fetches_real_html_assets_and_decodes_query_strings(self):
        markup = b'<link rel="stylesheet" href="/w/load.php?modules=skin&amp;only=styles"><script src="/w/load.php?modules=startup"></script><img src="/w/images/WikiApiary_Bee.png">'
        def response(url):
            if "only=styles" in url:
                self.assertNotIn("amp;", url)
                return b".skin-foreground{--wa-brand:#ffcc00}", {"Content-Type": "text/css; charset=UTF-8"}
            if "startup" in url:
                return b"mw.loader = {};", {"Content-Type": "text/javascript"}
            return b"image" * 50, {"Content-Type": "image/png"}
        with patch.object(smoke, "request", side_effect=response) as probe:
            smoke.verify_skin("https://example.test", markup)
            self.assertEqual(probe.call_count, 3)

    def test_skin_probe_rejects_error_bodies_and_missing_native_design(self):
        markup = b'<link rel="stylesheet" href="/w/load.php?modules=skin"><script src="/w/load.php?modules=startup"></script><img src="/w/images/WikiApiary_Bee.png">'
        with patch.object(smoke, "request", return_value=(b"Service busy, please retry", {"Content-Type": "text/plain"})):
            with self.assertRaisesRegex(RuntimeError, "skin stylesheet returned text/plain"):
                smoke.verify_skin("https://example.test", markup)
        def legacy(url):
            if "modules=skin" in url:
                return b"body{color:black}", {"Content-Type": "text/css"}
            if "startup" in url:
                return b"mw.loader = {};", {"Content-Type": "text/javascript"}
            return b"image" * 50, {"Content-Type": "image/png"}
        with patch.object(smoke, "request", side_effect=legacy):
            with self.assertRaisesRegex(RuntimeError, "native WikiApiary design"):
                smoke.verify_skin("https://example.test", markup)
        with self.assertRaisesRegex(RuntimeError, "missing native skin"):
            smoke.verify_skin("https://example.test", b"<html>WikiApiary</html>")

    def test_persistent_timeout_still_fails(self):
        with patch("sys.argv", ["smoke", "--attempts", "2", "--delay", "0"]), \
                patch.object(smoke, "configured_hosts", return_value=["example.test"]), \
                patch.object(smoke, "smoke", side_effect=TimeoutError("read timed out")) as probe, \
                patch.object(smoke.time, "sleep"):
            with self.assertRaisesRegex(SystemExit, "failed after 2 attempts.*read timed out"):
                smoke.main()
            self.assertEqual(probe.call_count, 2)


if __name__ == "__main__":
    unittest.main()
