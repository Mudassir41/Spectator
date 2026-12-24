"""Unittest suite for Spectator Level 1 core (lab + engine)."""

from __future__ import annotations

import hashlib
import json
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from spectator.engine import investigate
from spectator.lab import FAULTS, build_lab

REQUIRED_KEYS = {
    "disposition",
    "severity",
    "domain",
    "failure_domain",
    "confidence",
    "root_cause",
    "summary",
    "resource",
    "evidence",
    "claims",
    "timeline",
    "hypotheses",
    "trace",
    "missing",
    "impact",
    "comparison",
}

SENSITIVE_LITERALS = (
    "sk-live-demo00001234567890",
    "sk-live-secret9988776655",
    "abc999secretkey",
    "AKIAEXAMPLEKEY123456",
    "ops-oncall@example.com",
    "jane.doe@example.com",
    "123-45-6789",
    "+1-555-019-2834",
)


class SpectatorCoreTests(unittest.TestCase):
    def _assert_report_schema(self, report: dict) -> None:
        self.assertEqual(set(report.keys()), REQUIRED_KEYS)
        # Strict JSON serializability
        serialized = json.dumps(report)
        self.assertIsInstance(serialized, str)

        self.assertIn(report["disposition"], {"incident", "false_alarm", "inconclusive", "healthy"})
        self.assertIn(report["confidence"], {"high", "medium", "low"})
        self.assertIsInstance(report["severity"], str)
        self.assertIsInstance(report["domain"], str)
        self.assertTrue(report["root_cause"] is None or isinstance(report["root_cause"], str))
        self.assertIsInstance(report["summary"], str)
        self.assertIsInstance(report["resource"], str)

        valid_ids = set()
        for ev in report["evidence"]:
            self.assertEqual(set(ev.keys()), {"id", "source", "time", "excerpt"})
            for k, v in ev.items():
                self.assertIsInstance(v, str, f"evidence.{k} must be str")
            valid_ids.add(ev["id"])

        for claim in report["claims"]:
            self.assertEqual(set(claim.keys()), {"text", "evidence_ids"})
            self.assertTrue(all(eid in valid_ids for eid in claim["evidence_ids"]))

        for ev_t in report["timeline"]:
            self.assertEqual(set(ev_t.keys()), {"time", "event", "evidence_ids"})
            self.assertTrue(all(eid in valid_ids for eid in ev_t["evidence_ids"]))

        for hyp in report["hypotheses"]:
            self.assertEqual(set(hyp.keys()), {"title", "status", "reason", "evidence_ids"})
            self.assertTrue(all(eid in valid_ids for eid in hyp["evidence_ids"]))

        for step in report["trace"]:
            self.assertEqual(set(step.keys()), {"tool", "purpose", "status", "evidence_ids"})
            self.assertTrue(all(eid in valid_ids for eid in step["evidence_ids"]))

        for item in report["missing"]:
            self.assertIsInstance(item, str)

        for imp in report["impact"]:
            self.assertEqual(set(imp.keys()), {"resource", "direction", "status", "evidence_ids"})
            self.assertTrue(all(eid in valid_ids for eid in imp["evidence_ids"]))

        for cmp_row in report["comparison"]:
            self.assertEqual(set(cmp_row.keys()), {"field", "before", "after"})
            for v in cmp_row.values():
                self.assertIsInstance(v, str)

        # No sensitive raw values anywhere in serialized report
        for secret in SENSITIVE_LITERALS:
            self.assertNotIn(secret, serialized, f"Leaked sensitive value: {secret}")

    def _run_scenario(self, fault: str, **kwargs) -> tuple[dict, dict, str]:
        with tempfile.TemporaryDirectory() as tmp:
            db_path = str(Path(tmp) / f"lab_{fault}.sqlite")
            alert = build_lab(db_path, fault)
            before_hash = hashlib.sha256(Path(db_path).read_bytes()).hexdigest()
            report = investigate(db_path, alert, **kwargs)
            after_hash = hashlib.sha256(Path(db_path).read_bytes()).hexdigest()
            self.assertEqual(before_hash, after_hash, "investigate() must not modify the DB")
            return alert, report, db_path

    def test_six_scenarios(self) -> None:
        cases = {
            "schema": ("incident", True, "schema"),
            "throttle": ("incident", True, "429"),
            "quality": ("incident", True, "quality"),
            "monitor": ("false_alarm", True, "monitor"),
            "unknown": ("inconclusive", False, None),
            "healthy": ("healthy", False, None),
        }
        for fault, (expected_disp, has_root, expected_token) in cases.items():
            with self.subTest(fault=fault):
                alert, report, _ = self._run_scenario(fault)
                self._assert_report_schema(report)
                self.assertEqual(report["disposition"], expected_disp)
                if has_root:
                    self.assertIsInstance(report["root_cause"], str)
                    self.assertIn(expected_token, report["root_cause"].lower())
                else:
                    self.assertIsNone(report["root_cause"])
                if fault == "unknown":
                    self.assertTrue(report["missing"], "unknown scenario should report missing telemetry")
                if fault == "schema":
                    self.assertNotEqual(report["disposition"], "healthy")
                # Alert must not contain fault label key
                self.assertNotIn("fault", alert)

    def test_no_fault_labels_in_db_or_alert(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db_path = str(Path(tmp) / "check_labels.db")
            alert = build_lab(db_path, "throttle")
            alert_text = json.dumps(alert).lower()
            self.assertNotIn("throttle", alert_text)
            self.assertNotIn("fault", alert_text)

            conn = sqlite3.connect(db_path)
            try:
                tables = [
                    r[0]
                    for r in conn.execute(
                        "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
                    ).fetchall()
                ]
                for tbl in tables:
                    cols = [c[1].lower() for c in conn.execute(f'PRAGMA table_info("{tbl}")').fetchall()]
                    self.assertNotIn("fault", cols)
                    self.assertNotIn("fault_id", cols)
                    self.assertNotIn("scenario", cols)
            finally:
                conn.close()

    def test_lab_isolation_and_no_overwrite(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db_path = str(Path(tmp) / "existing.sqlite")
            build_lab(db_path, "healthy")
            with self.assertRaises(FileExistsError):
                build_lab(db_path, "schema")

        with self.assertRaises(ValueError):
            build_lab("/etc/spectator_forbidden.db", "healthy")

        with self.assertRaises(ValueError):
            build_lab("http://example.com/remote.db", "healthy")

    def test_cli_emits_single_json(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db_path = str(Path(tmp) / "cli_run.db")
            proc = subprocess.run(
                [sys.executable, "-m", "spectator.lab", "--db", db_path, "--fault", "schema"],
                capture_output=True,
                text=True,
                check=True,
            )
            lines = [ln for ln in proc.stdout.splitlines() if ln.strip()]
            self.assertEqual(len(lines), 1)
            payload = json.loads(lines[0])
            self.assertEqual(payload["status"], "firing")
            self.assertNotIn("schema", json.dumps(payload).lower())

    def test_planner_called_once_and_fallback(self) -> None:
        calls: list[tuple[dict, list[str]]] = []

        def good_planner(summary: dict, tools: list[str]) -> list[str]:
            calls.append((summary, tools))
            return ["inspect_logs", "inspect_schema_query", "not_a_real_tool"]

        _, report, _ = self._run_scenario("schema", planner=good_planner)
        self._assert_report_schema(report)
        self.assertEqual(len(calls), 1)
        self.assertEqual(report["disposition"], "incident")
        # Follow-ups should still include all verification tools (no skipped checks)
        tool_names = [t["tool"] for t in report["trace"]]
        self.assertIn("inspect_schema_query", tool_names)
        self.assertIn("inspect_logs", tool_names)
        self.assertIn("inspect_data_quality", tool_names)
        self.assertIn("inspect_monitor_check", tool_names)
        # Verify planner summary itself has no raw secrets
        summary_str = json.dumps(calls[0][0])
        for secret in SENSITIVE_LITERALS:
            self.assertNotIn(secret, summary_str)

        bad_calls = 0

        def failing_planner(summary: dict, tools: list[str]) -> list[str]:
            nonlocal bad_calls
            bad_calls += 1
            raise RuntimeError("Ollama unreachable")

        _, report2, _ = self._run_scenario("throttle", planner=failing_planner)
        self._assert_report_schema(report2)
        self.assertEqual(bad_calls, 1)
        self.assertEqual(report2["disposition"], "incident")

    def test_renamed_entities(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db_path = str(Path(tmp) / "renamed.sqlite")
            conn = sqlite3.connect(db_path)
            conn.executescript(
                """
                CREATE TABLE resources (
                    name TEXT PRIMARY KEY, kind TEXT, domain TEXT, owner TEXT,
                    source_table TEXT, target_table TEXT, active INTEGER
                );
                CREATE TABLE dependencies (upstream TEXT, downstream TEXT, kind TEXT);
                CREATE TABLE pipeline_runs (
                    run_id TEXT PRIMARY KEY, resource TEXT, started_at TEXT, ended_at TEXT,
                    status TEXT, rows_in INTEGER, rows_out INTEGER, rows_rejected INTEGER,
                    http_status INTEGER, error_type TEXT, error_message TEXT, query_ref TEXT
                );
                CREATE TABLE metrics (
                    id INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT, resource TEXT,
                    metric TEXT, value REAL, unit TEXT, run_id TEXT
                );
                CREATE TABLE schema_snapshots (
                    id INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT, resource TEXT,
                    table_name TEXT, columns_json TEXT, expected_columns_json TEXT, query_sql TEXT
                );
                CREATE TABLE changes (
                    change_id TEXT PRIMARY KEY, ts TEXT, resource TEXT,
                    change_type TEXT, summary TEXT, actor TEXT, detail TEXT
                );
                CREATE TABLE logs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT, resource TEXT,
                    level TEXT, component TEXT, message TEXT, run_id TEXT
                );
                CREATE TABLE monitor_checks (
                    check_id TEXT PRIMARY KEY, ts TEXT, resource TEXT, metric TEXT,
                    reported_value REAL, threshold REAL, comparison_op TEXT,
                    window_desc TEXT, window_offset_min INTEGER, target_table TEXT, run_id TEXT
                );
                CREATE TABLE orders_raw (batch_id TEXT, order_id TEXT, total_usd REAL);
                CREATE TABLE orders_mart (order_id TEXT, total_usd REAL, run_id TEXT);
                """
            )
            conn.executemany(
                "INSERT INTO resources VALUES (?, ?, ?, ?, ?, ?, 1)",
                [
                    ("orders_ingest_job", "ingestion", "commerce", "rev-ops", "orders_raw", "orders_raw"),
                    ("orders_mart_job", "pipeline", "commerce", "rev-ops", "orders_raw", "orders_mart"),
                    ("finance_summary", "consumer", "commerce", "finance", "orders_mart", "finance_summary"),
                ],
            )
            conn.executemany(
                "INSERT INTO dependencies VALUES (?, ?, ?)",
                [
                    ("orders_ingest_job", "orders_mart_job", "table_read"),
                    ("orders_mart_job", "finance_summary", "sql_aggregate"),
                ],
            )
            # Baseline healthy runs + quality defect latest run
            conn.executemany(
                "INSERT INTO orders_raw VALUES (?, ?, ?)",
                [
                    ("b1", "O1", 10.0), ("b1", "O2", 20.0),
                    ("b2", "O3", -5.0), ("b2", "O3", -2.0), ("b2", "O4", 15.0),
                ],
            )
            conn.execute("INSERT INTO orders_mart VALUES ('O4', 15.0, 'r2')")
            conn.executemany(
                "INSERT INTO pipeline_runs VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                [
                    ("r1", "orders_mart_job", "2026-12-24T19:00:00Z", "2026-12-24T19:00:10Z",
                     "succeeded", 2, 2, 0, 200, None, None, "SELECT order_id, total_usd FROM orders_raw"),
                    ("r2", "orders_mart_job", "2026-12-24T20:00:00Z", "2026-12-24T20:00:10Z",
                     "degraded", 3, 1, 2, 200, None, None, "SELECT order_id, total_usd FROM orders_raw"),
                ],
            )
            conn.executemany(
                "INSERT INTO metrics (ts, resource, metric, value, unit, run_id) VALUES (?, ?, ?, ?, ?, ?)",
                [
                    ("2026-12-24T19:00:10Z", "orders_mart_job", "row_count", 2, "rows", "r1"),
                    ("2026-12-24T20:00:10Z", "orders_mart_job", "row_count", 1, "rows", "r2"),
                ],
            )
            conn.execute(
                "INSERT INTO schema_snapshots (ts, resource, table_name, columns_json, expected_columns_json, query_sql) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (
                    "2026-12-24T20:00:00Z",
                    "orders_mart_job",
                    "orders_raw",
                    json.dumps(["batch_id", "order_id", "total_usd"]),
                    json.dumps(["batch_id", "order_id", "total_usd"]),
                    "SELECT order_id, total_usd FROM orders_raw",
                ),
            )
            conn.execute(
                "INSERT INTO logs (ts, resource, level, component, message, run_id) VALUES (?, ?, ?, ?, ?, ?)",
                (
                    "2026-12-24T20:00:10Z",
                    "orders_mart_job",
                    "WARN",
                    "validator",
                    "Quarantined 2 duplicate/non_positive records",
                    "r2",
                ),
            )
            conn.execute(
                "INSERT INTO monitor_checks VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                ("chk1", "2026-12-24T20:00:10Z", "orders_mart_job", "row_count", 1.0, 2.0, "<", "latest", 0, "orders_mart", "r2"),
            )
            conn.commit()
            conn.close()

            alert = {
                "alert_id": "alt_r2",
                "ts": "2026-12-24T20:00:10Z",
                "resource": "orders_mart_job",
                "metric": "row_count",
                "observed_value": 1.0,
                "threshold": 2.0,
                "status": "firing",
            }
            report = investigate(db_path, alert)
            self._assert_report_schema(report)
            self.assertEqual(report["domain"], "commerce")
            self.assertEqual(report["resource"], "orders_mart_job")
            self.assertEqual(report["disposition"], "incident")
            self.assertIn("quality", (report["root_cause"] or "").lower())


if __name__ == "__main__":
    unittest.main()
