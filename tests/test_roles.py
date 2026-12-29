import importlib.util
import os
import json
import threading
import unittest
from http.client import HTTPConnection
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

from spectator.dashboard import local_server, request_role

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("spectator_hosted_lab", ROOT / "api" / "lab.py")
hosted = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(hosted)


class RoleHeaderTests(unittest.TestCase):
    def test_request_role_accepts_demo_roles_only(self):
        self.assertEqual(request_role({"X-Spectator-Role": "engineer"}), "engineer")
        self.assertEqual(request_role({"X-Spectator-Role": "reviewer"}), "reviewer")
        self.assertEqual(request_role({"X-Spectator-Role": "admin"}), "admin")
        self.assertIsNone(request_role({}))
        self.assertIsNone(request_role({"X-Spectator-Role": "owner"}))
        self.assertIsNone(request_role({"X-Spectator-Role": "Engineer"}))


class LocalRoleTests(unittest.TestCase):
    def test_local_lab_requires_engineer_role(self):
        with local_server(0, False) as server:
            thread = threading.Thread(target=server.serve_forever, args=(0.01,))
            thread.start()
            try:
                origin = f"http://127.0.0.1:{server.server_port}"

                def post(role=None):
                    conn = HTTPConnection(*server.server_address, timeout=3)
                    headers = {"Content-Type": "application/json", "Origin": origin}
                    if role:
                        headers["X-Spectator-Role"] = role
                    conn.request("POST", "/api/lab", '{"scenario":"healthy"}', headers)
                    res = conn.getresponse()
                    body = res.read()
                    conn.close()
                    return res.status, body

                self.assertEqual(post()[0], 403)
                self.assertEqual(post("admin")[0], 403)
                self.assertEqual(post("reviewer")[0], 403)
                status, body = post("engineer")
                self.assertEqual(status, 200)
                self.assertEqual(json.loads(body)["status"], "withheld")
            finally:
                server.shutdown()
                thread.join()


class HostedRoleTests(unittest.TestCase):
    def setUp(self):
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), hosted.handler)
        self.thread = threading.Thread(target=self.server.serve_forever, args=(0.01,))
        self.thread.start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.thread.join)
        self.addCleanup(self.server.shutdown)

    def post(self, payload, role=None):
        conn = HTTPConnection(*self.server.server_address, timeout=3)
        headers = {"Content-Type": "application/json"}
        if role:
            headers["X-Spectator-Role"] = role
        conn.request("POST", "/api/lab", json.dumps(payload), headers)
        res = conn.getresponse()
        body = res.read()
        conn.close()
        return res.status, body

    def test_hosted_get_needs_no_role(self):
        conn = HTTPConnection(*self.server.server_address, timeout=3)
        conn.request("GET", "/api/lab")
        res = conn.getresponse()
        body = json.loads(res.read())
        conn.close()
        self.assertEqual(res.status, 200)
        self.assertIn("supabase", body)

    def test_hosted_decision_uses_the_demo_reviewer(self):
        payload = {"case_id": "a"*32, "decision": {
            "revision": 1, "action": "approve", "note": "Check units", "reviewer": "Demo reviewer"
        }}
        with patch.object(hosted.handler, "store") as store:
            store.return_value.decide.return_value = {"status": "approved"}
            self.assertEqual(self.post(payload, "reviewer")[0], 200)
            store.return_value.decide.assert_called_once_with(payload["case_id"], payload["decision"])
            payload["decision"]["reviewer"] = "Admin"
            self.assertEqual(self.post(payload, "reviewer")[0], 400)
            self.assertEqual(store.return_value.decide.call_count, 1)

    @patch.dict(os.environ, {"SPECTATOR_SUPABASE": "disabled"})
    def test_hosted_posts_require_role_and_action(self):
        inbox = [{"case_id": "a" * 32, "status": "pending"}]
        scenario = {"case_id": "b" * 32, "status": "pending", "report": {}, "proposal": {}}
        with patch.object(hosted, "new_inbox", return_value=inbox), patch.object(
            hosted, "investigate_lab", return_value=scenario
        ):
            self.assertEqual(self.post({"inbox": "new"})[0], 403)
            self.assertEqual(self.post({"inbox": "new"}, "owner")[0], 403)
            for role in ("engineer", "reviewer", "admin"):
                status, body = self.post({"inbox": "new"}, role)
                self.assertEqual(status, 200)
                self.assertEqual(json.loads(body), inbox)
            self.assertEqual(self.post({"scenario": "schema"}, "reviewer")[0], 403)
            self.assertEqual(self.post({"scenario": "schema"}, "admin")[0], 403)
            status, body = self.post({"scenario": "schema"}, "engineer")
            self.assertEqual(status, 200)
            self.assertEqual(json.loads(body)["case_id"], "b" * 32)
            decision = {
                "case_id": "c" * 32,
                "decision": {
                    "revision": 1,
                    "action": "approve",
                    "reviewer": "Demo reviewer",
                    "note": "Units confirmed",
                },
            }
            self.assertEqual(self.post(decision, "engineer")[0], 403)
            self.assertEqual(self.post(decision, "admin")[0], 403)
            self.assertEqual(self.post(decision, "reviewer")[0], 400)
