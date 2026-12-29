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
        payload = {"case_id": "a"*32, "note_version": 0, "decision": {
            "revision": 1, "action": "approve", "note": "Check units", "reviewer": "Demo reviewer"
        }}
        with patch.object(hosted.handler, "store") as store:
            store.return_value.decide.return_value = {"status": "approved"}
            self.assertEqual(self.post(payload, "reviewer")[0], 200)
            store.return_value.decide.assert_called_once_with(payload["case_id"], payload["decision"], 0)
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
                "case_id": "c" * 32, "note_version": 0,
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

    def test_shared_handoff_roles_and_read_cursor(self):
        body = {"case_id": "e" * 32, "handoff": "Compare timestamps", "note_version": 2}
        with patch.object(hosted.handler, "store") as factory:
            store = factory.return_value
            store.latest.return_value = 17
            store.handoff.return_value = {"text": body["handoff"]}
            for role in ("reviewer", "admin"):
                self.assertEqual(self.post(body, role)[0], 403)
                code, data = self.post({"inbox": "version"}, role)
                self.assertEqual((code, json.loads(data)), (200, {"version": 17}))
            self.assertEqual(self.post(body, "engineer")[0], 200)
            store.handoff.assert_called_once_with(body["case_id"], body["handoff"], 2)

    @patch.dict(os.environ, {"SPECTATOR_SUPABASE": "enabled"})
    def test_two_browsers_use_same_server_workspace(self):
        with patch.object(hosted, "Store") as factory:
            factory.return_value.listing.return_value = [{"case_id": "a" * 32}]
            for role in ("engineer", "reviewer", "admin"):
                code, data = self.post({"inbox": "new"}, role)
                self.assertEqual(code, 200)
                self.assertEqual(json.loads(data)["cases"][0]["case_id"], "a" * 32)
                factory.assert_called_with("spectator-public-v1")
            factory.return_value.seed.assert_not_called()

    def test_routing_actions_are_scoped(self):
        with patch.object(hosted.handler, "store") as factory:
            store = factory.return_value
            store.mutate.return_value = {"ok": True}
            for action, value in (("assign", {"assignee": "Review lead"}),
                                  ("resubmit", {"note": "Amend"}),
                                  ("escalate", {"note": "Check upstream"})):
                payload = dict(case_id="e"*32, action=action, note_version=1, **value)
                self.assertEqual(self.post(payload, "admin")[0], 403)
                self.assertEqual(self.post(payload, "reviewer")[0], 200 if action == "escalate" else 403)
                self.assertEqual(self.post(payload, "engineer")[0], 200)
                self.assertEqual(self.post(dict(payload, revision=1), "engineer")[0], 400)
                self.assertEqual(self.post(dict(payload, action="execute"), "engineer")[0], 400)
