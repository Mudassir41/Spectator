import json
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from http.client import HTTPConnection
from pathlib import Path

from spectator.api import server
from spectator.review import Reviews, Conflict

DATA = Path(__file__).resolve().parents[1] / "examples/investigations.json"
DECISION = dict(revision=1, action="send_back", reviewer="ops", note="Verify contract")


class TestReviews(unittest.TestCase):
    def setUp(self):
        self.reviews = Reviews(json.loads(DATA.read_text()))
        self.key = self.reviews.snapshot()[0]["case_id"]

    def test_racing_reviewers(self):
        def vote(action):
            try:
                return self.reviews.decide(self.key, dict(DECISION, action=action))["status"]
            except Conflict:
                return "conflict"
        with ThreadPoolExecutor(3) as pool:
            outcomes = list(pool.map(vote, ["approve", "reject", "send_back"]))
        self.assertEqual(outcomes.count("conflict"), 2)
        self.assertEqual(len(self.reviews.get(self.key)["history"]), 1)

    def test_gate(self):
        for item in self.reviews.snapshot()[-2:]:
            with self.assertRaises(Conflict):
                self.reviews.decide(item["case_id"], DECISION)
        with self.assertRaises(Conflict):
            self.reviews.decide(self.key, dict(DECISION, revision=2))
        for bad in ({"revision": True}, {"action": "apply"}, {"note": " "},
                    {"reviewer": None}, {"proposal": {}}, {"note": "a"*501}):
            with self.assertRaises(ValueError):
                self.reviews.decide(self.key, dict(DECISION, **bad))
        result = self.reviews.decide(self.key, dict(DECISION, note="password=hidden123"))
        self.assertNotIn("hidden123", str(result["history"]))
        result["history"].clear()
        self.assertEqual(len(self.reviews.get(self.key)["history"]), 1)

    def test_http(self):
        with server(self.reviews, 0, lambda items: "local") as http:
            thread = threading.Thread(target=http.serve_forever, args=(0.01,))
            thread.start()
            try:
                def request(method, path, origin=None):
                    conn = HTTPConnection(*http.server_address, timeout=2)
                    headers = {"Content-Type": "application/json", "X-Spectator": "review",
                               "Origin": origin or f"http://127.0.0.1:{http.server_port}"}
                    conn.request(method, path, json.dumps(DECISION), headers)
                    response = conn.getresponse()
                    body = json.loads(response.read())
                    conn.close()
                    return response.status, body
                path = "/api/reviews/" + self.key
                self.assertEqual(request("POST", path, "https://example.org")[0], 403)
                self.assertEqual(request("POST", path + "/apply")[0], 404)
                self.assertEqual(request("POST", path)[1]["status"], "sent_back")
                self.assertEqual(request("POST", path)[0], 409)
                self.assertEqual(request("GET", path)[1]["history"][0]["note"], DECISION["note"])
            finally:
                http.shutdown()
                thread.join()
