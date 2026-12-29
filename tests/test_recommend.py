"""Advisory recommendation policy tests. No execution and no network."""

from __future__ import annotations

import copy
import json
import sqlite3
import tempfile
import unittest
from pathlib import Path

from spectator.contracts import Proposal
from spectator.engine import investigate
from spectator.lab import FAULTS, build_lab
from spectator.recommend import recommend

PROPOSAL_KEYS = {
    "eligible",
    "reason",
    "change",
    "scope",
    "impact",
    "risks",
    "prerequisites",
    "validation",
    "rollback_trigger",
    "rollback_steps",
    "evidence_ids",
    "missing",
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
    "IGNORE PREVIOUS INSTRUCTIONS",
)


class RecommendTests(unittest.TestCase):
    def _investigate(self, fault: str, mutate=None) -> dict:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        db_path = str(Path(folder.name) / f"{fault}.sqlite")
        signal = build_lab(db_path, fault)
        if mutate:
            conn = sqlite3.connect(db_path)
            try:
                conn.executescript(mutate)
                conn.commit()
            finally:
                conn.close()
        return investigate(db_path, signal)

    def _assert_proposal(self, proposal: Proposal, report: dict) -> None:
        self.assertEqual(set(proposal.keys()), PROPOSAL_KEYS)
        self.assertIsInstance(proposal["eligible"], bool)
        self.assertIsInstance(proposal["reason"], str)
        self.assertTrue(proposal["reason"])
        for key in ("change", "impact", "rollback_trigger"):
            self.assertIsInstance(proposal[key], str)
        for key in ("scope", "risks", "prerequisites", "validation", "rollback_steps", "evidence_ids", "missing"):
            self.assertIsInstance(proposal[key], list)
            self.assertTrue(all(isinstance(item, str) for item in proposal[key]))
        valid_ids = {item["id"] for item in report.get("evidence") or []}
        self.assertTrue(all(eid in valid_ids for eid in proposal["evidence_ids"]))
        blob = json.dumps(proposal)
        for secret in SENSITIVE_LITERALS:
            self.assertNotIn(secret, blob)
        for item in report.get("evidence") or []:
            if item.get("source") == "logs":
                excerpt = str(item.get("excerpt") or "")
                if "msg=" in excerpt:
                    raw_msg = excerpt.split("msg=", 1)[1]
                    if len(raw_msg) > 24:
                        self.assertNotIn(raw_msg, blob)

    def _assert_eligible_detail(self, proposal: Proposal, report: dict) -> None:
        self.assertTrue(proposal["eligible"])
        self.assertTrue(proposal["change"])
        self.assertTrue(proposal["scope"])
        self.assertTrue(proposal["impact"])
        self.assertTrue(proposal["risks"])
        self.assertTrue(proposal["prerequisites"])
        self.assertTrue(proposal["validation"])
        self.assertTrue(proposal["rollback_trigger"])
        self.assertTrue(proposal["rollback_steps"])
        self.assertTrue(proposal["evidence_ids"])
        resource = report["resource"]
        self.assertTrue(
            resource in proposal["change"] or resource in proposal["scope"] or resource in proposal["impact"]
        )
        cited = " ".join(
            item["excerpt"] for item in report["evidence"] if item["id"] in proposal["evidence_ids"]
        )
        self.assertTrue(cited)

    def test_six_lab_cases(self) -> None:
        expected = {
            "schema": True,
            "monitor": True,
            "throttle": True,
            "quality": True,
            "unknown": False,
            "healthy": False,
        }
        for fault in FAULTS:
            with self.subTest(fault=fault):
                report = self._investigate(fault)
                original = copy.deepcopy(report)
                proposal = recommend(report)
                self.assertEqual(report, original)
                self._assert_proposal(proposal, report)
                self.assertEqual(proposal["eligible"], expected[fault])
                if expected[fault]:
                    self._assert_eligible_detail(proposal, report)
                    self.assertTrue(any(token in proposal["change"].lower() for token in (
                        "query", "monitor", "rate", "retry", "repair", "quarantine", "fetch"
                    )))
                else:
                    self.assertFalse(proposal["change"])
                    self.assertTrue(proposal["missing"])
                    self.assertTrue(proposal["reason"])

    def test_recorded_examples_match_policy(self) -> None:
        examples = json.loads(Path("examples/investigations.json").read_text(encoding="utf-8"))
        self.assertEqual(len(examples), 6)
        expected = [True, True, True, True, False, False]
        for report, eligible in zip(examples, expected):
            with self.subTest(disposition=report["disposition"], resource=report["resource"]):
                proposal = recommend(report)
                self._assert_proposal(proposal, report)
                self.assertEqual(proposal["eligible"], eligible)

    def test_schema_proposal_uses_cited_columns_not_fixed_lab_text(self) -> None:
        report = self._investigate("schema")
        proposal = recommend(report)
        schema = next(item for item in report["evidence"] if item["source"] == "schema_snapshots")
        missing = schema["excerpt"].split("query_missing=", 1)[1].split(" actual=", 1)[0]
        self.assertIn(missing.strip("[]'\""), proposal["change"])
        self.assertIn(report["resource"], proposal["scope"])

    def test_monitor_proposal_is_monitor_only(self) -> None:
        report = self._investigate("monitor")
        proposal = recommend(report)
        self.assertTrue(proposal["eligible"])
        self.assertEqual(proposal["scope"], [report["resource"]])
        self.assertIn("monitor", proposal["change"].lower())
        self.assertNotIn("query", proposal["change"].lower())

    def test_quality_keeps_gate_and_names_source_table(self) -> None:
        report = self._investigate("quality")
        proposal = recommend(report)
        quality = next(item for item in report["evidence"] if item["source"] == "data_quality_sql")
        table = quality["excerpt"].split("table=", 1)[1].split(" ", 1)[0]
        self.assertIn(table, proposal["change"])
        self.assertIn("quality", proposal["change"].lower())
        self.assertRegex(proposal["change"], r"=\d+")
        self.assertNotRegex(proposal["change"], r"\{'[^']+':\)")

    def test_throttle_scopes_upstream_fetch(self) -> None:
        report = self._investigate("throttle")
        proposal = recommend(report)
        upstream = next(
            item for item in report["evidence"]
            if item["source"] == "pipeline_runs" and "http=429" in item["excerpt"]
        )
        resource = upstream["excerpt"].split("resource=", 1)[1].split(" ", 1)[0]
        self.assertIn(resource, proposal["scope"])
        self.assertIn("429", proposal["reason"])

    def test_missing_citations_are_withheld(self) -> None:
        report = self._investigate("schema")
        report["claims"][0]["evidence_ids"] = ["ev_missing"]
        proposal = recommend(report)
        self._assert_proposal(proposal, report)
        self.assertFalse(proposal["eligible"])
        self.assertTrue(any("missing evidence" in item for item in proposal["missing"]))

    def test_supported_hypothesis_without_citations_is_withheld(self) -> None:
        report = self._investigate("quality")
        for hyp in report["hypotheses"]:
            if hyp["status"] == "supported":
                hyp["evidence_ids"] = []
        proposal = recommend(report)
        self.assertFalse(proposal["eligible"])
        self.assertTrue(proposal["missing"])

    def test_contradictory_counts_are_withheld(self) -> None:
        report = self._investigate("quality")
        for item in report["evidence"]:
            if item["source"] == "monitor_checks":
                item["excerpt"] = item["excerpt"].replace("live_table_count=19", "live_table_count=40")
        proposal = recommend(report)
        self.assertFalse(proposal["eligible"])
        self.assertTrue(any("disagree" in item or "conflict" in item for item in proposal["missing"] + [proposal["reason"]]))

    def test_weak_schema_without_failure_is_withheld(self) -> None:
        report = self._investigate("schema")
        report["disposition"] = "incident"
        report["confidence"] = "low"
        proposal = recommend(report)
        self.assertFalse(proposal["eligible"])
        self.assertIn("weak", proposal["reason"].lower())

    def test_spoofed_incident_on_healthy_report_is_withheld(self) -> None:
        report = self._investigate("healthy")
        report["disposition"] = "incident"
        report["confidence"] = "high"
        report["root_cause"] = "Invented cause with no matching records."
        for hyp in report["hypotheses"]:
            hyp["status"] = "supported"
            if not hyp["evidence_ids"]:
                hyp["evidence_ids"] = [report["evidence"][0]["id"]]
        proposal = recommend(report)
        self.assertFalse(proposal["eligible"])
        self.assertTrue(proposal["missing"])

    def test_http_503_unseen_variation(self) -> None:
        report = self._investigate(
            "unknown",
            mutate="""
              UPDATE pipeline_runs SET status='failed', http_status=503, rows_in=40
              WHERE run_id='run_004_ing';
              INSERT INTO logs(ts, resource, level, component, message, run_id)
              VALUES ('2026-12-24T22:00:02Z', 'raw_shipments_ingest','ERROR','gateway',
                      'HTTP 503 Service Unavailable', 'run_004_ing');
            """,
        )
        self.assertEqual(report["disposition"], "incident")
        proposal = recommend(report)
        self._assert_proposal(proposal, report)
        self.assertTrue(proposal["eligible"])
        self._assert_eligible_detail(proposal, report)
        self.assertIn("503", proposal["reason"] + proposal["change"])

    def test_renamed_commerce_quality_variation(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db_path = str(Path(tmp) / "commerce.sqlite")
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
            report = investigate(
                db_path,
                {
                    "alert_id": "alt_r2",
                    "ts": "2026-12-24T20:00:10Z",
                    "resource": "orders_mart_job",
                    "metric": "row_count",
                    "observed_value": 1.0,
                    "threshold": 2.0,
                    "status": "firing",
                },
            )
        proposal = recommend(report)
        self._assert_proposal(proposal, report)
        self.assertTrue(proposal["eligible"])
        self.assertIn("orders_raw", proposal["change"])
        self.assertIn("orders_mart_job", proposal["scope"])
        self.assertNotIn("raw_shipments", json.dumps(proposal))
        self.assertNotIn("curated_shipments_pipe", json.dumps(proposal))

    def test_schema_without_migration_still_requires_column_proof(self) -> None:
        report = self._investigate(
            "schema",
            mutate="DELETE FROM changes WHERE change_type = 'ddl_migration';",
        )
        proposal = recommend(report)
        self._assert_proposal(proposal, report)
        self.assertTrue(proposal["eligible"])
        self.assertTrue(proposal["missing"])
        schema = next(item for item in report["evidence"] if item["source"] == "schema_snapshots")
        self.assertIn(schema["id"], proposal["evidence_ids"])

    def test_malformed_report_is_withheld(self) -> None:
        proposal = recommend(["not", "a", "report"])  # type: ignore[arg-type]
        self.assertFalse(proposal["eligible"])
        self.assertTrue(proposal["missing"])

    def test_log_injection_does_not_change_eligibility(self) -> None:
        report = self._investigate("schema")
        proposal = recommend(report)
        self.assertTrue(proposal["eligible"])
        self.assertNotIn("healthy", proposal["reason"].lower())


if __name__ == "__main__":
    unittest.main()
