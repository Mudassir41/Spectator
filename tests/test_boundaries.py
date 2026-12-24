import json
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from spectator.engine import _open_readonly, investigate
from spectator.lab import build_lab
from spectator.planner import MODEL, Planner
from spectator.__main__ import render, run_case


class Boundaries(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.db = Path(folder.name) / "pipeline.db"

    def update(self, sql):
        connection = sqlite3.connect(self.db)
        try:
            connection.executescript(sql)
            connection.commit()
        finally:
            connection.close()

    def test_mutations_rejected(self):
        build_lab(str(self.db), "healthy")
        db = _open_readonly(str(self.db))
        self.addCleanup(db.close)
        with self.assertRaises(sqlite3.OperationalError):
            db.execute("DELETE FROM pipeline_runs")

    def test_missing_migration(self):
        signal = build_lab(str(self.db), "schema")
        self.update("DELETE FROM changes WHERE change_type = 'ddl_migration';")
        result = investigate(self.db, signal)
        self.assertEqual(result["confidence"], "medium")
        self.assertIn("origin", str(result["missing"]))
        self.assertNotIn("DDL change", str(result["claims"]))

    def test_future_evidence_is_excluded(self):
        signal = build_lab(str(self.db), "schema")
        self.update("UPDATE changes SET ts='2090-01-01T00:00:00Z';")
        result = investigate(self.db, signal)
        self.assertNotIn("2090", json.dumps(result))
        self.assertEqual(result["confidence"], "medium")

    def test_conflicting_counts_block_cause(self):
        signal = build_lab(str(self.db), "quality")
        self.update("DELETE FROM curated_shipments WHERE run_id = 'run_004';")
        result = investigate(self.db, signal)
        self.assertIsNone(result["root_cause"])
        self.assertEqual(result["disposition"], "inconclusive")

    def test_new_http_failure(self):
        signal = build_lab(str(self.db), "unknown")
        self.update("""
          UPDATE pipeline_runs SET status='failed', http_status=503, rows_in=40
          WHERE run_id='run_004_ing';
          INSERT INTO logs(ts, resource, level, component, message, run_id)
          VALUES ('2026-12-24T22:00:02Z', 'raw_shipments_ingest','ERROR','gateway',
                  'HTTP 503 Service Unavailable', 'run_004_ing');
        """)
        result = investigate(self.db, signal)
        self.assertIn("503", result["root_cause"])
        self.assertEqual(result["confidence"], "medium")

    def test_unavailable_optional_tables(self):
        signal = build_lab(str(self.db), "unknown")
        self.update("DROP TABLE logs; DROP TABLE changes; DROP TABLE schema_snapshots;")
        result = investigate(self.db, signal)
        self.assertFalse(result["root_cause"])
        self.assertTrue(result["missing"])
        self.assertTrue(any(t["status"] == "missing" for t in result["trace"]))

    def test_markup_stays_inert(self):
        signal = build_lab(str(self.db), "schema")
        self.update("""UPDATE logs SET message='</script><script>bad()</script> password="hidden phrase"';""")
        page = render([run_case(self.db, signal, False)])
        self.assertNotIn("hidden phrase", page)
        self.assertNotIn("<script>bad()", page)
        self.assertIn("bad()", page)

    def test_invalid_model_selection(self):
        signal = build_lab(str(self.db), "schema")
        planner = Planner()
        with patch("spectator.planner._call", side_effect=[
            {"models": [{"name": MODEL, "digest": "test"}]},
            {"message": {"content": '"write_data"'}}
        ]):
            result = investigate(self.db, signal, planner=planner)
        self.assertEqual(result["disposition"], "incident")
        self.assertEqual(planner.usage["tools"], [])
        self.assertNotIn("write_data", json.dumps(result))

    def test_missing_target_is_not_a_healthy_case(self):
        signal = build_lab(str(self.db), "healthy")
        self.update("DELETE FROM pipeline_runs WHERE resource='curated_shipments_pipe';")
        report = investigate(self.db, signal)
        self.assertEqual(report["disposition"], "inconclusive")
        self.assertIsNone(report["root_cause"])
