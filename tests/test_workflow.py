"""Review policy tests with synthetic investigations and no network calls."""
from copy import deepcopy
import unittest

from spectator.dashboard import investigate_lab
from spectator.review import Conflict
from spectator.workflow import describe, transition, SEATS


class WorkflowTests(unittest.TestCase):
    def setUp(self):
        self.row = dict(package=investigate_lab({"scenario": "schema"}), revision=1,
                        created_at="2026-12-29T10:00:00Z", status="pending", decision=None,
                        handoff=None, assignee=None, first_browser=None, note_version=0,
                        escalated=False, review_events=[])

    def vote(self, seat=0, browser="a", action="approve", revision=None):
        decision = {"revision": revision or self.row["revision"], "action": action,
                    "reviewer": SEATS[seat], "note": "Check weight in kilograms."}
        self.row.update(transition(self.row, "decision", decision, browser, "reviewer"))

    def change(self, action, value):
        self.row.update(transition(self.row, action, value))

    def test_high_requires_two_seats_and_browsers(self):
        self.vote()
        self.assertEqual(self.row["status"], "pending")
        self.assertEqual(self.row["assignee"], SEATS[1])
        self.assertIsNone(self.row["decision"])
        self.assertTrue(describe(self.row, "a")["needs_other_browser"])
        for seat, browser in ((0, "b"), (1, "a"), (1, None)):
            with self.assertRaises(Conflict):
                self.vote(seat, browser)
        for action, value in (("assign", None), ("handoff", "Amend the note")):
            with self.assertRaises(Conflict):
                self.change(action, value)
        self.vote(1, "b")
        self.assertEqual(self.row["status"], "approved")
        self.assertEqual(describe(self.row, "c")["approvals"], list(SEATS))
        self.assertNotIn("first_browser", describe(self.row, "c"))
        self.assertIsNone(self.row["first_browser"])
        with self.assertRaises(Conflict):
            self.vote()

    def test_assigned_then_escalated(self):
        self.change("assign", SEATS[0])
        with self.assertRaises(Conflict):
            self.vote(1)
        self.change("assign", None)
        self.change("escalate", "Confirm units before cutover.")
        self.assertEqual(self.row["assignee"], SEATS[1])
        with self.assertRaises(Conflict):
            self.change("escalate", "Again")
        self.vote(1, "b")
        self.assertEqual(self.row["assignee"], SEATS[0])
        self.vote(0, "a", "reject")
        self.assertEqual(self.row["status"], "rejected")
        with self.assertRaises(Conflict):
            self.change("resubmit", "Unexpected")

    def test_return_resubmit_keeps_evidence_and_history(self):
        source = deepcopy(self.row["package"])
        self.change("handoff", "Prior note")
        self.change("escalate", "Missing contract")
        self.vote(1, "b")
        self.vote(0, "a", "send_back")
        with self.assertRaises(Conflict):
            self.change("resubmit", "Prior note")
        self.change("resubmit", "New scope with evidence reference E015.")
        for field in ("assignee", "first_browser", "decision"):
            self.assertIsNone(self.row[field])
        self.assertFalse(self.row["escalated"])
        self.assertEqual(describe(self.row, "a")["approvals"], [])
        with self.assertRaises(Conflict):
            self.vote(revision=1)
        self.vote()
        self.vote(1, "b")
        self.assertEqual(self.row["package"], source)
        self.assertEqual(self.row["revision"], 2)
        events = self.row["review_events"]
        self.assertEqual([e["revision"] for e in events], [1, 1, 1, 1, 1, 2, 2, 2])
        self.assertEqual(self.row["note_version"], len(events) - 1)
        self.assertEqual(self.row["decision"]["revision"], 2)
        self.assertEqual(events[4]["action"], "send_back")

    def test_deadlines_use_creation_and_restart_on_return(self):
        self.assertEqual(describe(self.row, None)["due_at"], "2026-12-29T10:30:00+00:00")
        self.row["package"] = investigate_lab({"scenario": "monitor"})
        self.assertEqual(describe(self.row, None)["due_at"], "2026-12-29T14:00:00+00:00")
        self.vote(action="send_back")
        self.assertIsNone(describe(self.row, None)["due_at"])
        self.change("resubmit", "Added the observed count.")
        self.assertGreater(describe(self.row, None)["due_at"], self.row["review_events"][-1]["time"])
        self.vote()
        self.assertEqual(self.row["status"], "approved")

    def test_prior_records_and_withheld(self):
        self.row.update(handoff={"time": "2026-12-29T10:10:00Z", "text": "Check time"},
                        status="approved", decision={"action": "approve", "revision": 1,
                        "reviewer": SEATS[0], "status": "approved", "note": "OK",
                        "time": "2026-12-29T10:20:00Z"})
        self.assertEqual([e["action"] for e in describe(self.row, None)["events"]],
                         ["created", "handoff", "approve"])
        self.row.update(status="withheld", decision=None)
        for action, value in (("handoff", "Test"), ("assign", SEATS[0]),
                              ("escalate", "Test"), ("resubmit", "Test")):
            with self.assertRaises(Conflict):
                self.change(action, value)

    def test_shape_and_redaction(self):
        for action, value in (("assign", "Admin"), ("handoff", " "), ("escalate", "X" * 281)):
            with self.assertRaises(ValueError):
                self.change(action, value)
        self.change("escalate", "Check name@example.org")
        self.assertNotIn("name@example.org", self.row["review_events"][-1]["note"])
