"""Check provider boundaries without credentials or network calls."""
import io
import json
import os
import unittest
from unittest.mock import patch

from spectator.dashboard import investigate_lab
from spectator.hosted import HostedPlanner, GEMINI, telemetry
from spectator.persistence import Store
from spectator.review import Conflict


def workflow_row(case, version=0):
    return dict(package=case, revision=1, status="pending", decision=None, handoff=None,
                note_version=version, created_at="2026-12-29T00:00:00Z", first_browser=None,
                assignee=None, escalated=False, review_events=[])


class HostedTests(unittest.TestCase):
    @patch.dict(os.environ, {"GEMINI_API_KEY": "fake-value"})
    @patch("spectator.hosted.urlopen")
    def test_gemini_tool_selection(self, fetch):
        result = {"candidates": [{"finishReason": "STOP",
                                  "content": {"parts": [{"text": '{"action":"A"}'}]}}],
                  "modelVersion": "test", "usageMetadata": {"promptTokenCount": 10,
                  "candidatesTokenCount": 5, "totalTokenCount": 15}}
        fetch.return_value = io.BytesIO(json.dumps(result).encode())
        case = investigate_lab({"scenario": "schema"}, planner=HostedPlanner())
        info = case["report"]["usage"]
        self.assertEqual(info["tools"], ["inspect_schema_query"])
        self.assertEqual(info["total_tokens"], 15)
        self.assertEqual(info["model"], GEMINI)
        self.assertNotIn("fake-value", json.dumps(case))
        req = fetch.call_args.args[0]
        self.assertNotIn("fake-value", req.full_url)
        self.assertNotIn("raw_shipments", req.data.decode())
        self.assertEqual(case["status"], "pending")

    @patch.dict(os.environ, {"GEMINI_API_KEY": "fake-value"})
    @patch("spectator.hosted.semantic_choice", return_value=("B", {"model": "test"}))
    @patch("spectator.hosted.urlopen")
    def test_invalid_action_uses_encoder(self, fetch, encoder):
        result = {"candidates": [{"finishReason": "STOP",
                                  "content": {"parts": [{"text": '{"action":"execute"}'}]}}]}
        fetch.return_value = io.BytesIO(json.dumps(result).encode())
        case = investigate_lab({"scenario": "throttle"}, planner=HostedPlanner())
        self.assertEqual(case["report"]["usage"]["tools"], ["inspect_logs"])
        self.assertEqual(case["report"]["usage"]["status"], "MiniLM")
        self.assertEqual(encoder.call_count, 1)

    def test_untrusted_text_excluded(self):
        self.assertNotIn("private", telemetry(dict(error_type="private", rows_in="private",
                                                   upstream=[{"http_status": "private"}])))

    @patch.dict(os.environ, {"SUPABASE_URL": "https://example.supabase.co",
                             "SUPABASE_SECRET_KEY": "sb_secret_test"})
    @patch("spectator.persistence.urlopen")
    def test_workspace_scoping_and_racing_write(self, fetch):
        store = Store("workspace-a")
        case = investigate_lab({"scenario": "schema"})
        get_response = json.dumps([workflow_row(case)]).encode()
        store.browser = "first-session"
        fetch.side_effect = [io.BytesIO(get_response), io.BytesIO(b"[]")]
        with self.assertRaises(Conflict):
            store.decide(case["case_id"], {"action": "approve", "reviewer": "Demo reviewer",
                                          "revision": 1, "note": "Check units"})
        for call in fetch.call_args_list:
            self.assertIn("workspace=eq.workspace-a", call.args[0].full_url)
            self.assertIn("status=eq.pending", call.args[0].full_url)
        self.assertEqual(fetch.call_args.args[0].method, "PATCH")

    @patch.dict(os.environ, {"SUPABASE_URL": "https://example.supabase.co",
                             "SUPABASE_SECRET_KEY": "sb_secret_test"})
    def test_conditional_handoff_masks_and_detects_stale_writes(self):
        store = Store("test")
        row = workflow_row(investigate_lab({"scenario": "schema"}), 1)
        with patch.object(store, "call", side_effect=[[row], [{"case_id": "e" * 32}], []]) as call:
            note = store.handoff("e" * 32, "Test value name@example.org", 1)
            self.assertNotIn("name@example.org", note["note"])
            _, query, body = call.call_args.args
            self.assertEqual(query["note_version"], "eq.1")
            self.assertEqual(query["status"], "eq.pending")
            self.assertEqual(body["note_version"], 2)
            with self.assertRaises(Conflict):
                store.handoff("e" * 32, "An old draft", 1)
            for version in (-1, True, "2"):
                with self.assertRaises(ValueError):
                    store.handoff("e" * 32, "Check timestamp", version)

    @patch.dict(os.environ, {"SUPABASE_URL": "https://example.supabase.co",
                             "SUPABASE_SECRET_KEY": "sb_secret_test"})
    def test_first_visitors_use_identical_seed_ids(self):
        store = Store("test")
        with patch.object(store, "add") as insert:
            store.seed([{"case_id":"first"}, {"case_id":"second"}])
            store.seed([{"case_id":"third"}, {"case_id":"fourth"}])
            first, second = [c.args[0] for c in insert.call_args_list]
            self.assertEqual(first, second)
            self.assertNotEqual(first[0]["case_id"], first[1]["case_id"])
