import json
import threading
import unittest
from http.client import HTTPConnection
from pathlib import Path
from unittest.mock import patch

from spectator.dashboard import investigate_lab, local_server


class DashboardTests(unittest.TestCase):
    def test_fresh_cases_read_sql_without_ollama(self):
        expected = {
            "schema": ("incident", "pending"),
            "monitor": ("false_alarm", "pending"),
            "quality": ("incident", "pending"),
            "throttle": ("incident", "pending"),
            "unknown": ("inconclusive", "withheld"),
            "healthy": ("healthy", "withheld"),
        }
        with patch("spectator.planner._call") as inference:
            for scenario, outcome in expected.items():
                with self.subTest(scenario=scenario):
                    package = investigate_lab({"scenario": scenario})
                    report = package["report"]
                    self.assertEqual((report["disposition"], package["status"]), outcome)
                    self.assertTrue(report["trace"])
                    ids = {e["id"] for e in report["evidence"]}
                    self.assertTrue(ids.issuperset(package["proposal"]["evidence_ids"]))
            inference.assert_not_called()

    def test_reject_non_lab_inputs(self):
        for value in [None, [], {}, {"scenario": "undefined"}, {"scenario": "schema", "db": "source.sqlite"}]:
            with self.assertRaises(ValueError):
                investigate_lab(value)

    def test_replays_match_review_packages(self):
        root = Path(__file__).resolve().parents[1]
        packages = json.loads((root / "public/cases.json").read_text())
        originals = sorted((root / "examples/approval").glob("*.json"))
        self.assertEqual(len(packages), len(originals))
        for case, path in zip(packages, originals):
            original = json.loads(path.read_text())
            self.assertEqual(case, {k: original[k] for k in case})
            self.assertEqual(case["report"]["usage"]["status"], "local model")
            self.assertFalse(case["history"])

    def test_loopback_is_scoped(self):
        with local_server(0, False) as server:
            t = threading.Thread(target=server.serve_forever, args=(0.01,))
            t.start()
            try:
                def request(method, path, origin=None, role=None):
                    conn = HTTPConnection(*server.server_address, timeout=3)
                    headers = {"Content-Type": "application/json"}
                    if origin:
                        headers["Origin"] = origin
                    if role:
                        headers["X-Spectator-Role"] = role
                    conn.request(method, path, '{"scenario":"schema"}', headers)
                    res = conn.getresponse()
                    body = res.read()
                    conn.close()
                    return res.status, body

                self.assertIn(b'data-mode="offline"', request("GET", "/")[1])
                self.assertEqual(request("GET", "/../README.md")[0], 404)
                self.assertEqual(request("POST", "/api/lab", "https://example.org")[0], 403)
                self.assertEqual(request("POST", "/api/apply")[0], 404)
                origin = f"http://127.0.0.1:{server.server_port}"
                self.assertEqual(request("POST", "/api/lab", origin)[0], 403)
                self.assertEqual(request("POST", "/api/lab", origin, "reviewer")[0], 403)
                self.assertEqual(request("POST", "/api/lab", origin, "engineer")[0], 200)
            finally:
                server.shutdown()
                t.join()
