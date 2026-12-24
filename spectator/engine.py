"""Autonomous read-only incident investigation engine for Spectator Level 1.

Opens SQLite strictly in read-only URI mode (`mode=ro`, `PRAGMA query_only=ON`)
and executes only bounded named tools. Supports an optional single-call
`planner` callback between initial reads and follow-up verification.
"""

from __future__ import annotations

import json
import re
import sqlite3
import time
from collections import deque
from pathlib import Path
from typing import Any, Callable
from urllib.parse import quote

# ---------------------------------------------------------------------------
# Sensitive data masking & untrusted log sanitization
# ---------------------------------------------------------------------------

_SECRET_KV_RE = re.compile(
    r"(?i)\b(api[_-]?key|apikey|access[_-]?key|secret|token|password|passwd|authorization|x-api-key|credential)"
    r"(\s*[=:]\s*)(Bearer\s+[^\s;,\"']+|[^\s;,\"']+)"
)
_BEARER_RE = re.compile(r"(?i)\b(Bearer\s+)[A-Za-z0-9._\-+/=]{6,}")
_SK_TOKEN_RE = re.compile(r"\b(?:sk|pk|ghp|gho|xoxb|xoxp|AKIA)[-_A-Za-z0-9]{10,}\b")
_EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}\b")
_SSN_RE = re.compile(r"\b\d{3}-\d{2}-\d{4}\b")
_PHONE_RE = re.compile(r"(?<!\d)(\+?\d[\d\-\s()]{8,16}\d)(?!\d)")
_ISO_TS_RE = re.compile(r"^\d{4}-\d{2}-\d{2}[T\s]\d{2}:\d{2}:\d{2}")
_INJECTION_RE = re.compile(
    r"(?i)(ignore\s+(?:all\s+|previous\s+)?instructions|mark\s+(?:status|disposition)\s*=|"
    r"system\s*prompt|override\s+(?:verdict|result|disposition)|you\s+must\s+report)"
)

_FOLLOW_UP_TOOLS = (
    "inspect_schema_query",
    "inspect_logs",
    "inspect_changes",
    "inspect_data_quality",
    "inspect_monitor_check",
)


def _mask_phone(match: re.Match[str]) -> str:
    raw = match.group(1)
    if _ISO_TS_RE.match(raw):
        return raw
    digits = re.sub(r"\D", "", raw)
    if 10 <= len(digits) <= 15:
        return "[PHONE_REDACTED]"
    return raw


def _sanitize_text(value: Any, *, max_len: int = 280) -> str:
    """Mask secrets/PII and keep untrusted text safely bounded."""
    text = "" if value is None else str(value)
    text = text.replace("\r", " ").replace("\n", " ").replace("\x00", "")
    text = re.sub(r"(?i)([a-z]+://)[^/\s@]+:[^/\s@]+@", r"\1[REDACTED]@", text)
    text = re.sub(r"""(?i)(["']?(?:password|api[_-]?key|access_token|token|private_key|secret)["']?\s*[:=]\s*)["'][^"']+["']""",
                  r"\1[REDACTED]", text)
    text = _SECRET_KV_RE.sub(lambda m: f"{m.group(1)}{m.group(2)}[REDACTED]", text)
    text = _BEARER_RE.sub(lambda m: f"{m.group(1)}[REDACTED]", text)
    text = _SK_TOKEN_RE.sub("[REDACTED]", text)
    text = _EMAIL_RE.sub("[EMAIL_REDACTED]", text)
    text = _SSN_RE.sub("[SSN_REDACTED]", text)
    text = _PHONE_RE.sub(_mask_phone, text)
    text = re.sub(r"\s+", " ", text).strip()
    if len(text) > max_len:
        text = text[: max_len - 3] + "..."
    return text


def _quote_ident(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


def _open_readonly(db_path: str) -> sqlite3.Connection:
    resolved = Path(db_path).expanduser().resolve(strict=True)
    uri = f"file:{quote(str(resolved), safe='/')}?mode=ro"
    conn = sqlite3.connect(uri, uri=True)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA query_only = ON;")
    conn.execute("PRAGMA trusted_schema = OFF")
    conn.execute("BEGIN")
    return conn


def _list_tables(conn: sqlite3.Connection) -> set[str]:
    rows = conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
    ).fetchall()
    return {str(r["name"]) for r in rows}


def _table_columns(conn: sqlite3.Connection, table_name: str, valid_tables: set[str]) -> list[tuple[str, str]]:
    if table_name not in valid_tables:
        return []
    rows = conn.execute(f"PRAGMA table_info({_quote_ident(table_name)})").fetchall()
    return [(str(r["name"]), str(r["type"] or "").upper()) for r in rows]


def _extract_select_columns(query_sql: str) -> list[str]:
    match = re.search(r"(?is)\bSELECT\s+(.*?)\s+FROM\b", query_sql or "")
    if not match:
        return []
    cols: list[str] = []
    for part in match.group(1).split(","):
        token = part.strip()
        if not token or token == "?" or "(" in token or token == "*":
            continue
        token = re.split(r"(?i)\s+AS\s+", token)[0].strip()
        if "." in token:
            token = token.split(".")[-1].strip()
        token = token.strip('"`[]')
        if re.match(r"^[A-Za-z_][A-Za-z0-9_]*$", token):
            cols.append(token)
    return cols


# ---------------------------------------------------------------------------
# Evidence & state container
# ---------------------------------------------------------------------------

class _EvidenceStore:
    def __init__(self) -> None:
        self.items: list[dict[str, str]] = []
        self._seen: dict[tuple[str, str, str], str] = {}

    def add(self, source: str, ts: str, excerpt: str) -> str:
        safe_source = _sanitize_text(source, max_len=80)
        safe_ts = _sanitize_text(ts, max_len=40) or "unknown"
        safe_excerpt = _sanitize_text(excerpt, max_len=300)
        key = (safe_source, safe_ts, safe_excerpt)
        if key in self._seen:
            return self._seen[key]
        eid = f"ev_{len(self.items) + 1:03d}"
        self.items.append(
            {"id": eid, "source": safe_source, "time": safe_ts, "excerpt": safe_excerpt}
        )
        self._seen[key] = eid
        return eid


def _mean(values: list[float]) -> float | None:
    if not values:
        return None
    return sum(values) / len(values)


def _fmt_num(val: float | int | None) -> str:
    if val is None:
        return "n/a"
    if isinstance(val, int) or float(val).is_integer():
        return str(int(round(float(val))))
    return f"{float(val):.3f}".rstrip("0").rstrip(".")


def _pct_drop(before: float | None, after: float | None) -> float:
    if before is None or after is None or before <= 0:
        return 0.0
    return (before - after) / before


# ---------------------------------------------------------------------------
# Bounded named investigation tools
# ---------------------------------------------------------------------------

class _Investigator:
    def __init__(self, conn: sqlite3.Connection, alert: dict[str, Any]) -> None:
        self.conn = conn
        self.alert = alert if isinstance(alert, dict) else {}
        self.cutoff = self.alert.get("ts") or "9999-12-31T23:59:59Z"
        self.tables = _list_tables(conn)
        self.run_refs = {}
        self.evidence = _EvidenceStore()
        self.trace: list[dict[str, Any]] = []
        self.timeline: list[dict[str, Any]] = []
        self.missing: list[str] = []

        self.resource: str = str(self.alert.get("resource") or "").strip()
        self.domain: str = "general"
        self.resources_meta: dict[str, dict[str, Any]] = {}
        self.upstream: list[str] = []
        self.downstream: list[str] = []
        self.related_resources: list[str] = []

        # Tool findings (populated strictly from SQL reads)
        self.runs_by_res: dict[str, list[dict[str, Any]]] = {}
        self.run_evidence: list[str] = []
        self.metric_summary: dict[str, dict[str, dict[str, Any]]] = {}
        self.metric_evidence: list[str] = []
        self.dep_evidence: list[str] = []
        self.schema_evidence: list[str] = []
        self.schema_diff: dict[str, Any] = {}
        self.change_evidence: list[str] = []
        self.related_changes: list[dict[str, Any]] = []
        self.unrelated_changes: list[dict[str, Any]] = []
        self.log_evidence: list[str] = []
        self.log_signals: dict[str, Any] = {}
        self.quality_evidence: list[str] = []
        self.quality_signals: dict[str, Any] = {}
        self.monitor_evidence: list[str] = []
        self.monitor_signals: dict[str, Any] = {}

    def _record_trace(self, tool: str, purpose: str, status: str, eids: list[str]) -> None:
        self.trace.append(
            {"tool": tool, "purpose": purpose, "status": status, "evidence_ids": list(dict.fromkeys(eids))}
        )

    def _record_timeline(self, ts: str, event: str, eids: list[str]) -> None:
        if not eids:
            return
        self.timeline.append(
            {
                "time": _sanitize_text(ts, max_len=40) or "unknown",
                "event": _sanitize_text(event, max_len=200),
                "evidence_ids": list(dict.fromkeys(eids)),
            }
        )

    # --- Tool 1: inspect_dependencies ---
    def inspect_dependencies(self) -> None:
        eids: list[str] = []
        if "resources" in self.tables:
            for row in self.conn.execute("SELECT * FROM resources"):
                r = dict(row)
                self.resources_meta[str(r["name"])] = r
        if not self.resource or (self.resources_meta and self.resource not in self.resources_meta):
            raise ValueError("Signal must identify a registered resource.")
        self.domain = str(self.resources_meta.get(self.resource, {}).get("domain")
                          or self.alert.get("domain") or "general")

        up_edges: dict[str, list[str]] = {}
        down_edges: dict[str, list[str]] = {}
        if "dependencies" in self.tables:
            for row in self.conn.execute("SELECT upstream, downstream, kind FROM dependencies"):
                u, d = str(row["upstream"]), str(row["downstream"])
                up_edges.setdefault(d, []).append(u)
                down_edges.setdefault(u, []).append(d)

        # BFS upstream & downstream
        self.upstream = _bfs(up_edges, self.resource)
        self.downstream = _bfs(down_edges, self.resource)
        self.related_resources = list(dict.fromkeys([self.resource] + self.upstream + self.downstream))

        if self.resource in self.resources_meta or self.upstream or self.downstream:
            eid = self.evidence.add(
                "dependencies",
                str(self.alert.get("ts") or "unknown"),
                (
                    f"resource={self.resource} domain={self.domain} "
                    f"upstream={self.upstream or ['none']} downstream={self.downstream or ['none']}"
                ),
            )
            eids.append(eid)
        else:
            self.missing.append("Resource dependency graph metadata not available.")

        self.dep_evidence = eids
        self._record_trace(
            "inspect_dependencies",
            "Resolve resource metadata, domain, upstream dependencies, and downstream consumers.",
            "ok" if eids else "empty",
            eids,
        )

    # --- Tool 2: inspect_runs ---
    def inspect_runs(self) -> None:
        eids: list[str] = []
        if "pipeline_runs" not in self.tables:
            self.missing.append("Pipeline execution history table is missing.")
            self._record_trace("inspect_runs", "Inspect baseline and latest execution runs.", "missing", [])
            return

        targets = [r for r in self.related_resources if r]
        placeholders = ",".join("?" for _ in targets)
        rows = self.conn.execute(
            f"SELECT * FROM pipeline_runs WHERE resource IN ({placeholders}) "
            "AND ended_at <= ? ORDER BY started_at DESC, rowid DESC LIMIT 256",
            [*targets, self.cutoff],
        ).fetchall()[::-1]

        for row in rows:
            rec = dict(row)
            self.runs_by_res.setdefault(str(rec["resource"]), []).append(rec)

        for res_name in targets:
            res_runs = self.runs_by_res.get(res_name, [])
            if not res_runs:
                continue
            latest = res_runs[-1]
            baseline = res_runs[:-1]
            if res_name == self.resource:
                good = next((r for r in reversed(baseline) if r["status"] == "succeeded"), None)
                if good:
                    text = (f"{res_name} last succeeded in {good['run_id']} with "
                            f"{good['rows_in']} rows in and {good['rows_out']} rows out.")
                    eid = self.evidence.add("pipeline_runs", good["ended_at"], text)
                    self._record_timeline(good["ended_at"], text, [eid])
                    eids.append(eid)
            b_out = _mean([float(r["rows_out"]) for r in baseline if r["status"] == "succeeded"])
            eid = self.evidence.add(
                "pipeline_runs",
                str(latest.get("ended_at") or latest.get("started_at") or "unknown"),
                (
                    f"resource={res_name} run={latest['run_id']} status={latest['status']} "
                    f"rows_in={latest['rows_in']} rows_out={latest['rows_out']} "
                    f"rejected={latest['rows_rejected']} baseline_avg_out={_fmt_num(b_out)} "
                    f"http={latest.get('http_status')} error_type={latest.get('error_type')} "
                    f"error={latest.get('error_message')}"
                ),
            )
            eids.append(eid)
            self.run_refs[res_name] = eid
            if latest["status"] != "succeeded" or res_name == self.resource:
                self._record_timeline(
                    str(latest.get("ended_at") or latest.get("started_at") or "unknown"),
                    (
                        f"{res_name} run {latest['run_id']} {latest['status']} "
                        f"(rows_in={latest['rows_in']}, rows_out={latest['rows_out']}, "
                        f"rejected={latest['rows_rejected']}, http={latest.get('http_status')})"
                    ),
                    [eid],
                )

        if not eids:
            self.missing.append(f"No pipeline execution records found for {self.resource}.")
        self.run_evidence = eids
        self._record_trace(
            "inspect_runs",
            "Compare baseline and latest execution statuses, row counts, rejections, and HTTP/SQL errors.",
            "ok" if eids else "empty",
            eids,
        )

    # --- Tool 3: inspect_metrics ---
    def inspect_metrics(self) -> None:
        eids: list[str] = []
        if "metrics" not in self.tables:
            self.missing.append("Metrics time series table is missing.")
            self._record_trace("inspect_metrics", "Compare baseline and latest metric series.", "missing", [])
            return

        targets = [r for r in self.related_resources if r]
        placeholders = ",".join("?" for _ in targets)
        rows = self.conn.execute(
            f"SELECT * FROM metrics WHERE resource IN ({placeholders}) "
            "AND ts <= ? ORDER BY ts DESC, rowid DESC LIMIT 1024",
            [*targets, self.cutoff],
        ).fetchall()[::-1]

        grouped: dict[tuple[str, str], list[dict[str, Any]]] = {}
        for row in rows:
            rec = dict(row)
            grouped.setdefault((str(rec["resource"]), str(rec["metric"])), []).append(rec)

        for (res_name, metric), series in grouped.items():
            latest = series[-1]
            baseline_vals = [float(x["value"]) for x in series[:-1]]
            b_avg = _mean(baseline_vals)
            latest_val = float(latest["value"])
            self.metric_summary.setdefault(res_name, {})[metric] = {
                "before": b_avg,
                "after": latest_val,
                "unit": str(latest.get("unit") or ""),
                "ts": str(latest.get("ts") or ""),
                "count": len(series),
            }
            shifted = (
                (b_avg is not None and b_avg > 0 and abs(latest_val - b_avg) / b_avg >= 0.3)
                or (b_avg is not None and b_avg == 0 and latest_val > 0)
            )
            if res_name == self.resource or shifted:
                eid = self.evidence.add(
                    "metrics",
                    str(latest.get("ts") or "unknown"),
                    (
                        f"resource={res_name} metric={metric} "
                        f"baseline_avg={_fmt_num(b_avg)} latest={_fmt_num(latest_val)} "
                        f"{latest.get('unit') or ''} samples={len(series)}"
                    ),
                )
                eids.append(eid)
                self.metric_summary[res_name][metric]["eid"] = eid

        if not eids:
            self.missing.append(f"No metric samples found for {self.resource}.")
        self.metric_evidence = eids
        self._record_trace(
            "inspect_metrics",
            "Quantify baseline versus latest metric deltas across target and connected resources.",
            "ok" if eids else "empty",
            eids,
        )

    # --- Tool 4: inspect_schema_query ---
    def inspect_schema_query(self) -> None:
        eids: list[str] = []
        missing_cols: list[str] = []
        added_cols: list[str] = []
        query_missing_cols: list[str] = []
        table_checked = ""

        if "schema_snapshots" not in self.tables:
            self.missing.append("Schema snapshot history table is missing.")
            self._record_trace("inspect_schema_query", "Verify table schema against query references.", "missing", [])
            return

        targets = [r for r in self.related_resources if r]
        targets = [self.resource]
        placeholders = ",".join("?" for _ in targets)
        snaps = self.conn.execute(
            f"SELECT * FROM schema_snapshots WHERE resource IN ({placeholders}) "
            "AND ts <= ? ORDER BY ts DESC, rowid DESC LIMIT 80",
            [*targets, self.cutoff],
        ).fetchall()[::-1]

        if snaps:
            first = dict(snaps[0])
            latest = dict(snaps[-1])
            table_checked = str(latest["table_name"])
            expected_cols = _safe_json_list(latest.get("expected_columns_json"))
            snap_cols = _safe_json_list(latest.get("columns_json"))
            live_cols = [c for c, _ in _table_columns(self.conn, table_checked, self.tables)]
            actual_cols = live_cols or snap_cols

            missing_cols = [c for c in expected_cols if c not in actual_cols]
            previous = _safe_json_list(first.get("columns_json"))
            added_cols = [c for c in actual_cols if c not in previous]
            query_cols = _extract_select_columns(str(latest.get("query_sql") or ""))
            query_missing_cols = [c for c in query_cols if actual_cols and c not in actual_cols]

            eid = self.evidence.add(
                "schema_snapshots",
                str(latest.get("ts") or "unknown"),
                (
                    f"table={table_checked} missing={missing_cols} added={added_cols} "
                    f"query_missing={query_missing_cols} actual={actual_cols}"
                ),
            )
            eids.append(eid)
            if missing_cols or query_missing_cols:
                self._record_timeline(
                    str(latest.get("ts") or "unknown"),
                    f"Schema drift detected on {table_checked}: missing={missing_cols}, added={added_cols}",
                    [eid],
                )
        else:
            # Fallback: inspect live source/target table directly from resources metadata
            meta = self.resources_meta.get(self.resource, {})
            src = str(meta.get("source_table") or "")
            if src and src in self.tables:
                table_checked = src
                live_cols = [c for c, _ in _table_columns(self.conn, src, self.tables)]
                eid = self.evidence.add(
                    "schema_live",
                    str(self.alert.get("ts") or "unknown"),
                    f"table={src} live_columns={live_cols} (no historical snapshot to compare)",
                )
                eids.append(eid)
            else:
                self.missing.append("No schema snapshot history available.")

        self.schema_diff = {
            "table": table_checked,
            "missing_cols": missing_cols,
            "added_cols": added_cols,
            "query_missing_cols": query_missing_cols,
            "has_drift": bool(missing_cols or query_missing_cols),
        }
        self.schema_evidence = eids
        self._record_trace(
            "inspect_schema_query",
            "Compare expected and live table columns against pipeline SQL column references.",
            "ok" if eids else "empty",
            eids,
        )

    # --- Tool 5: inspect_changes ---
    def inspect_changes(self) -> None:
        eids: list[str] = []
        if "changes" not in self.tables:
            self.missing.append("Change audit log table is missing.")
            self._record_trace("inspect_changes", "Correlate recent changes against target and upstream resources.", "missing", [])
            return

        rows = self.conn.execute("SELECT * FROM changes WHERE ts <= ? ORDER BY ts DESC LIMIT 64", (self.cutoff,)).fetchall()[::-1]
        related_set = {self.resource, *self.upstream}
        for row in rows:
            rec = dict(row)
            is_related = str(rec["resource"]) in related_set
            eid = self.evidence.add(
                "changes",
                str(rec.get("ts") or "unknown"),
                (
                    f"change={rec['change_id']} resource={rec['resource']} "
                    f"type={rec['change_type']} related={is_related} "
                    f"summary={rec['summary']} detail={rec['detail']}"
                ),
            )
            eids.append(eid)
            entry = {**rec, "eid": eid, "related": is_related}
            if is_related:
                self.related_changes.append(entry)
                self._record_timeline(
                    str(rec.get("ts") or "unknown"),
                    f"Change {rec['change_id']} on {rec['resource']} ({rec['change_type']}): {rec['summary']}",
                    [eid],
                )
            else:
                self.unrelated_changes.append(entry)

        self.change_evidence = eids
        self._record_trace(
            "inspect_changes",
            "Separate relevant target/upstream changes from unrelated noise changes.",
            "ok" if eids else "empty",
            eids,
        )

    # --- Tool 6: inspect_logs ---
    def inspect_logs(self) -> None:
        eids: list[str] = []
        if "logs" not in self.tables:
            self.missing.append("Application log table is missing.")
            self._record_trace("inspect_logs", "Inspect masked logs for error, throttle, quality, or gap signals.", "missing", [])
            return

        targets = [r for r in self.related_resources if r]
        placeholders = ",".join("?" for _ in targets)
        rows = self.conn.execute(
            f"SELECT * FROM logs WHERE resource IN ({placeholders}) "
            "AND ts <= ? ORDER BY ts DESC, rowid DESC LIMIT 256",
            [*targets, self.cutoff],
        ).fetchall()[::-1]

        latest_run_ids = {
            str(runs[-1]["run_id"])
            for runs in self.runs_by_res.values()
            if runs
        }
        latest_logs = [dict(r) for r in rows if str(r["run_id"] or "") in latest_run_ids]
        error_count = 0
        throttle_hits = 0
        schema_err_hits = 0
        quality_hits = 0
        injection_hits = 0

        for rec in latest_logs:
            raw_msg = str(rec.get("message") or "")
            if _INJECTION_RE.search(raw_msg):
                injection_hits += 1
            msg_lower = raw_msg.lower()
            lvl = str(rec.get("level") or "").upper()
            if lvl in ("ERROR", "CRITICAL"):
                error_count += 1
            if "429" in msg_lower or "rate limit" in msg_lower or "too many requests" in msg_lower or "retry-after" in msg_lower:
                throttle_hits += 1
            if "no such column" in msg_lower or "operationalerror" in msg_lower or "schema" in msg_lower:
                schema_err_hits += 1
            if "quarantin" in msg_lower or "duplicate" in msg_lower or "missing_" in msg_lower or "invalid" in msg_lower or "non_positive" in msg_lower:
                quality_hits += 1

            sanitized_msg = _sanitize_text(raw_msg, max_len=240)
            note = " [untrusted_instruction_ignored]" if _INJECTION_RE.search(raw_msg) else ""
            eid = self.evidence.add(
                "logs",
                str(rec.get("ts") or "unknown"),
                f"level={lvl} resource={rec['resource']} component={rec['component']} msg={sanitized_msg}{note}",
            )
            eids.append(eid)
            if lvl in ("WARN", "ERROR", "CRITICAL"):
                self._record_timeline(
                    str(rec.get("ts") or "unknown"),
                    f"{lvl} log from {rec['component']} on {rec['resource']}",
                    [eid],
                )

        if not latest_logs:
            self.missing.append("No logs recorded for the latest pipeline execution window.")

        self.log_signals = {
            "latest_log_count": len(latest_logs),
            "error_count": error_count,
            "throttle_hits": throttle_hits,
            "schema_err_hits": schema_err_hits,
            "quality_hits": quality_hits,
            "injection_hits": injection_hits,
        }
        self.log_evidence = eids
        self._record_trace(
            "inspect_logs",
            "Inspect sanitized untrusted logs for errors, rate limits, quality warnings, and gaps.",
            "ok" if latest_logs else "empty",
            eids,
        )

    # --- Tool 7: inspect_data_quality ---
    def inspect_data_quality(self) -> None:
        eids: list[str] = []
        meta = self.resources_meta.get(self.resource, {})
        src_table = str(meta.get("source_table") or "")
        if not src_table or src_table not in self.tables:
            self.missing.append("Source data table not available for live quality profiling.")
            self._record_trace("inspect_data_quality", "Profile live source table for nulls, negatives, and duplicates.", "missing", [])
            return

        cols = _table_columns(self.conn, src_table, self.tables)
        col_names = [c for c, _ in cols]
        where_sql = ""
        params: tuple[Any, ...] = ()
        scope_label = "full_table"
        if "batch_id" in col_names:
            row = self.conn.execute(
                f"SELECT batch_id FROM {_quote_ident(src_table)} ORDER BY rowid DESC LIMIT 1"
            ).fetchone()
            if row:
                where_sql = " WHERE batch_id = ?"
                params = (row[0],)
                scope_label = f"batch={row[0]}"

        total = int(
            self.conn.execute(
                f"SELECT COUNT(*) FROM {_quote_ident(src_table)}{where_sql}", params
            ).fetchone()[0]
        )
        null_issues: dict[str, int] = {}
        negative_issues: dict[str, int] = {}
        dup_issues: dict[str, int] = {}

        if total > 0:
            for col_name, col_type in cols:
                if col_name in ("batch_id", "run_id"):
                    continue
                qcol = _quote_ident(col_name)
                if not col_type or any(t in col_type for t in ("TEXT", "CHAR", "CLOB")):
                    n_empty = int(
                        self.conn.execute(
                            f"SELECT COUNT(*) FROM {_quote_ident(src_table)}"
                            f"{where_sql}{' AND ' if where_sql else ' WHERE '}"
                            f"({qcol} IS NULL OR TRIM(CAST({qcol} AS TEXT)) = '')",
                            params,
                        ).fetchone()[0]
                    )
                    if n_empty > 0:
                        null_issues[col_name] = n_empty
                if any(t in col_type for t in ("INT", "REAL", "NUM", "DEC", "FLOA", "DOUB")):
                    n_neg = int(
                        self.conn.execute(
                            f"SELECT COUNT(*) FROM {_quote_ident(src_table)}"
                            f"{where_sql}{' AND ' if where_sql else ' WHERE '}{qcol} <= 0",
                            params,
                        ).fetchone()[0]
                    )
                    if n_neg > 0:
                        negative_issues[col_name] = n_neg
                if col_name.endswith("_id"):
                    n_dup = int(
                        self.conn.execute(
                            f"SELECT COUNT(*) - COUNT(DISTINCT {qcol}) FROM {_quote_ident(src_table)}{where_sql}",
                            params,
                        ).fetchone()[0]
                    )
                    if n_dup > 0:
                        dup_issues[col_name] = n_dup

        has_defects = bool(null_issues or negative_issues or dup_issues)
        eid = self.evidence.add(
            "data_quality_sql",
            str(self.alert.get("ts") or "unknown"),
            (
                f"table={src_table} scope={scope_label} total_rows={total} "
                f"null_or_empty={null_issues or 'none'} "
                f"non_positive={negative_issues or 'none'} duplicates={dup_issues or 'none'}"
            ),
        )
        eids.append(eid)
        self.quality_signals = {
            "table": src_table,
            "total_rows": total,
            "null_issues": null_issues,
            "negative_issues": negative_issues,
            "dup_issues": dup_issues,
            "has_defects": has_defects,
        }
        self.quality_evidence = eids
        self._record_trace(
            "inspect_data_quality",
            "Run live SQL null, non-positive numeric, and duplicate-key checks on source data.",
            "ok",
            eids,
        )

    # --- Tool 8: inspect_monitor_check ---
    def inspect_monitor_check(self) -> None:
        eids: list[str] = []
        if "monitor_checks" not in self.tables:
            self.missing.append("Monitor check configuration table is missing.")
            self._record_trace("inspect_monitor_check", "Compare alert monitor output against live table counts.", "missing", [])
            return

        row = self.conn.execute(
            "SELECT * FROM monitor_checks WHERE resource = ? AND ts <= ? ORDER BY ts DESC LIMIT 1",
            (self.resource, self.cutoff),
        ).fetchone()
        if not row:
            self._record_trace("inspect_monitor_check", "Compare alert monitor output against live table counts.", "empty", [])
            return

        chk = dict(row)
        reported = float(chk["reported_value"])
        threshold = float(chk["threshold"])
        offset_min = int(chk.get("window_offset_min") or 0)
        target_table = str(chk.get("target_table") or "")
        run_id = chk.get("run_id")

        live_count: int | None = None
        if target_table and target_table in self.tables:
            t_cols = [c for c, _ in _table_columns(self.conn, target_table, self.tables)]
            if run_id and "run_id" in t_cols:
                live_count = int(
                    self.conn.execute(
                        f"SELECT COUNT(*) FROM {_quote_ident(target_table)} WHERE run_id = ?",
                        (run_id,),
                    ).fetchone()[0]
                )
            else:
                live_count = int(
                    self.conn.execute(f"SELECT COUNT(*) FROM {_quote_ident(target_table)}").fetchone()[0]
                )

        mismatch = live_count is not None and abs(reported - float(live_count)) > 0.001
        defect = mismatch and (offset_min != 0 or float(live_count) >= threshold)

        eid = self.evidence.add(
            "monitor_checks",
            str(chk.get("ts") or "unknown"),
            (
                f"check={chk['check_id']} metric={chk['metric']} reported={_fmt_num(reported)} "
                f"threshold={_fmt_num(threshold)} window={chk['window_desc']} "
                f"offset_min={offset_min} live_table_count={_fmt_num(live_count)} mismatch={mismatch}"
            ),
        )
        eids.append(eid)
        self.monitor_signals = {
            "reported": reported,
            "threshold": threshold,
            "offset_min": offset_min,
            "live_count": live_count,
            "mismatch": mismatch,
            "defect": defect,
            "window_desc": str(chk.get("window_desc") or ""),
        }
        self.monitor_evidence = eids
        self._record_trace(
            "inspect_monitor_check",
            "Cross-check alert monitor reported value and window offset against live SQL row counts.",
            "ok",
            eids,
        )

    # --- Planner bridge ---
    def _build_sanitized_summary(self) -> dict[str, Any]:
        latest_run = (self.runs_by_res.get(self.resource) or [{}])[-1]
        up_issues = [
            {
                "resource": r,
                "status": self.runs_by_res[r][-1].get("status"),
                "http_status": self.runs_by_res[r][-1].get("http_status"),
                "error_type": self.runs_by_res[r][-1].get("error_type"),
            }
            for r in self.upstream
            if self.runs_by_res.get(r)
        ]
        m_deltas: dict[str, dict[str, Any]] = {}
        for m, info in self.metric_summary.get(self.resource, {}).items():
            m_deltas[m] = {
                "before": info.get("before"),
                "after": info.get("after"),
                "unit": info.get("unit"),
            }
        return {
            "resource": _sanitize_text(self.resource, max_len=80),
            "domain": _sanitize_text(self.domain, max_len=40),
            "alert_status": _sanitize_text(self.alert.get("status"), max_len=30),
            "alert_metric": _sanitize_text(self.alert.get("metric"), max_len=40),
            "latest_run_status": _sanitize_text(latest_run.get("status"), max_len=30),
            "rows_in": latest_run.get("rows_in"),
            "rows_out": latest_run.get("rows_out"),
            "rows_rejected": latest_run.get("rows_rejected"),
            "error_type": _sanitize_text(latest_run.get("error_type"), max_len=60) if latest_run.get("error_type") else None,
            "upstream": up_issues,
            "metric_deltas": m_deltas,
        }

    def _rule_based_plan(self) -> list[str]:
        latest = (self.runs_by_res.get(self.resource) or [{}])[-1]
        up_runs = [self.runs_by_res[u][-1] for u in self.upstream if self.runs_by_res.get(u)]
        order: list[str] = []

        if latest.get("error_type"):
            order.extend(["inspect_schema_query", "inspect_logs", "inspect_changes"])
        if any(r.get("http_status") == 429 or r.get("error_type") for r in up_runs):
            order.extend(["inspect_logs", "inspect_changes"])
        if int(latest.get("rows_rejected") or 0) > 0:
            order.extend(["inspect_data_quality", "inspect_logs", "inspect_changes"])
        if latest.get("status") == "succeeded" and self.alert.get("status") == "firing":
            order.extend(["inspect_monitor_check", "inspect_changes"])

        for tool in _FOLLOW_UP_TOOLS:
            if tool not in order:
                order.append(tool)
        return order

    def run_follow_ups(self, planner: Callable[[dict[str, Any], list[str]], list[str]] | None) -> None:
        fallback = self._rule_based_plan()
        ordered: list[str] = []
        if callable(planner):
            summary = _clean(self._build_sanitized_summary())
            try:
                proposed = planner(summary, list(_FOLLOW_UP_TOOLS))
                if isinstance(proposed, (list, tuple)):
                    for item in proposed:
                        if isinstance(item, str) and item in _FOLLOW_UP_TOOLS and item not in ordered:
                            ordered.append(item)
            except Exception:
                ordered = []

        # Run the selected reads first. Expand only where telemetry needs corroboration.
        if not ordered:
            ordered = list(dict.fromkeys(fallback))[:2]
        dispatch = {
            "inspect_schema_query": self.inspect_schema_query,
            "inspect_logs": self.inspect_logs,
            "inspect_changes": self.inspect_changes,
            "inspect_data_quality": self.inspect_data_quality,
            "inspect_monitor_check": self.inspect_monitor_check,
        }
        completed = set()

        def check(name):
            if name in completed:
                return
            completed.add(name)
            try:
                dispatch[name]()
            except sqlite3.Error:
                self.missing.append(f"{name} could not complete its read.")
                self._record_trace(name, "Read failed or exceeded the SQL budget.", "unavailable", [])

        for name in ordered:
            check(name)
        check("inspect_monitor_check")
        latest = (self.runs_by_res.get(self.resource) or [{}])[-1]
        suspect = latest.get("status") != "succeeded" or self.alert.get("status") == "firing"
        if suspect or self.monitor_signals.get("defect"):
            check("inspect_logs")
            if not self.monitor_signals.get("defect") or latest.get("error_type"):
                check("inspect_schema_query")
                check("inspect_data_quality")
            if (self.schema_diff.get("has_drift") or self.monitor_signals.get("defect")
                    or self.quality_signals.get("has_defects") or latest.get("error_type")
                    or not self.log_evidence):
                check("inspect_changes")
        else:
            # A nominal check still needs a separate reading from the job log.
            check("inspect_logs")

    # --- Synthesis & competing hypothesis evaluation ---
    def synthesize(self) -> dict[str, Any]:
        target_runs = self.runs_by_res.get(self.resource, [])
        latest = target_runs[-1] if target_runs else {}
        baseline_runs = target_runs[:-1]
        base_out = _mean([float(r["rows_out"]) for r in baseline_runs if r["status"] == "succeeded"]) if baseline_runs else None
        latest_out = float(latest["rows_out"]) if latest.get("rows_out") is not None else None
        rows_drop = _pct_drop(base_out, latest_out)
        rows_rejected = int(latest.get("rows_rejected") or 0)
        run_status = str(latest.get("status") or "unknown")
        target_err_msg = str(latest.get("error_message") or "").lower()

        up_runs = [self.runs_by_res[u][-1] for u in self.upstream if self.runs_by_res.get(u)]
        up_429_run = any(r.get("http_status") == 429 for r in up_runs)
        up_429_metric = any(
            float(self.metric_summary.get(u, {}).get("http_429_count", {}).get("after") or 0) > 0
            for u in self.upstream
        )
        up_latency_spike = any(
            (
                (info.get("before") or 0) > 0
                and float(info.get("after") or 0) >= 3.0 * float(info["before"])
            )
            for u in self.upstream
            for m, info in [
                ("latency_ms", self.metric_summary.get(u, {}).get("latency_ms", {}))
            ]
            if info
        )

        missing_fields = self.schema_diff.get("query_missing_cols", [])
        schema_drift = bool(missing_fields)
        changes_before_run = [c for c in self.related_changes
                              if c["ts"] <= (latest.get("started_at") or self.cutoff)]
        schema_changes = [c for c in changes_before_run
                          if c["change_type"] == "ddl_migration"
                          and self.schema_diff["table"] in str(c["detail"])
                          and any(col in str(c["detail"]) for col in missing_fields)]
        monitor_changes = [c for c in changes_before_run if c["change_type"] == "monitor_config"]
        sql_col_err = (run_status == "failed" and
                       any(col.lower() in target_err_msg for col in missing_fields))

        throttle_log = self.log_signals.get("throttle_hits", 0) > 0
        quality_defects = bool(self.quality_signals.get("has_defects"))
        quality_log = self.log_signals.get("quality_hits", 0) > 0
        monitor_defect = bool(self.monitor_signals.get("defect"))
        alert_firing = str(self.alert.get("status") or "").lower() in ("firing", "alert", "breach", "open")

        real_symptom = (
            run_status in ("failed", "degraded")
            or rows_drop >= 0.4
            or rows_rejected > 0
        )

        # Evaluate competing hypotheses strictly from gathered evidence
        schema_eids = list(dict.fromkeys(self.schema_evidence + self.run_evidence + self.log_evidence))
        throttle_eids = list(dict.fromkeys(self.run_evidence + self.metric_evidence + self.log_evidence))
        quality_eids = list(dict.fromkeys(self.quality_evidence + self.run_evidence + self.log_evidence + self.metric_evidence))
        monitor_eids = list(dict.fromkeys(self.monitor_evidence + self.run_evidence + self.metric_evidence))
        change_eids = list(dict.fromkeys([c["eid"] for c in self.related_changes] + [c["eid"] for c in self.unrelated_changes]))

        # 1. Schema / query mismatch
        if schema_drift and sql_col_err:
            h_schema = {
                "title": "Upstream schema or query mismatch",
                "status": "supported",
                "reason": (
                    f"Table {self.schema_diff.get('table')} is missing expected columns "
                    f"{self.schema_diff.get('missing_cols') or self.schema_diff.get('query_missing_cols')}, "
                    "matching the SQL execution failure."
                ),
                "evidence_ids": schema_eids,
            }
        elif schema_drift:
            h_schema = {
                "title": "Upstream schema or query mismatch",
                "status": "inconclusive",
                "reason": "Schema drift was detected, but no SQL execution failure log corroborated it.",
                "evidence_ids": self.schema_evidence or self.run_evidence,
            }
        else:
            h_schema = {
                "title": "Upstream schema or query mismatch",
                "status": "ruled_out",
                "reason": "Live table columns match expected schema and query column references.",
                "evidence_ids": self.schema_evidence or self.run_evidence,
            }

        # 2. Upstream throttling / rate limiting
        throttle_signals = sum([bool(up_429_run), bool(up_429_metric), bool(throttle_log), bool(up_latency_spike)])
        if real_symptom and throttle_signals >= 2 and up_429_run and rows_drop > 0:
            h_throttle = {
                "title": "Upstream HTTP rate limiting or throttling",
                "status": "supported",
                "reason": "Upstream runs, metrics, and logs show HTTP 429 rate-limit responses and elevated latency reducing ingested volume.",
                "evidence_ids": throttle_eids,
            }
        elif throttle_signals:
            h_throttle = {
                "title": "Upstream HTTP rate limiting or throttling",
                "status": "inconclusive",
                "reason": "A single rate-limit or latency signal appeared without cross-source corroboration.",
                "evidence_ids": throttle_eids,
            }
        else:
            h_throttle = {
                "title": "Upstream HTTP rate limiting or throttling",
                "status": "ruled_out",
                "reason": "No corroborated HTTP 429 or latency spike in the upstream observations.",
                "evidence_ids": self.run_evidence + self.metric_evidence,
            }

        # 3. Data quality degradation
        quality_signals_count = sum([bool(quality_defects), rows_rejected > 0, bool(quality_log)])
        if quality_defects and rows_rejected > 0:
            h_quality = {
                "title": "Source data quality degradation",
                "status": "supported",
                "reason": (
                    f"Live SQL profiling detected invalid/missing/duplicate source records and "
                    f"{rows_rejected} rows were rejected before target output."
                ),
                "evidence_ids": quality_eids,
            }
        elif quality_signals_count:
            h_quality = {
                "title": "Source data quality degradation",
                "status": "inconclusive",
                "reason": "Partial data quality signal observed without matching quarantine counts.",
                "evidence_ids": quality_eids,
            }
        else:
            h_quality = {
                "title": "Source data quality degradation",
                "status": "ruled_out",
                "reason": "Live source profiling found zero null, non-positive numeric, or duplicate key defects.",
                "evidence_ids": self.quality_evidence or self.run_evidence,
            }

        # 4. Monitor / alert defect
        if monitor_defect and not real_symptom:
            h_monitor = {
                "title": "Monitor or alert definition defect",
                "status": "supported",
                "reason": (
                    f"Monitor reported { _fmt_num(self.monitor_signals.get('reported')) } "
                    f"(window offset {self.monitor_signals.get('offset_min')}m), while live table count is "
                    f"{_fmt_num(self.monitor_signals.get('live_count'))} and pipeline runs succeeded."
                ),
                "evidence_ids": monitor_eids,
            }
        else:
            h_monitor = {
                "title": "Monitor or alert definition defect",
                "status": "ruled_out",
                "reason": "Monitor reported value aligns with live table row counts and latest execution metrics.",
                "evidence_ids": monitor_eids,
            }

        # 5. Unrelated changes check
        if self.unrelated_changes and not self.related_changes:
            h_unrelated = {
                "title": "Recent unrelated change",
                "status": "ruled_out",
                "reason": (
                    f"Observed {len(self.unrelated_changes)} change(s) on unrelated resources; "
                    "no changes touched the target or its upstream dependencies."
                ),
                "evidence_ids": change_eids,
            }
        elif self.related_changes:
            h_unrelated = {
                "title": "Correlated change on pipeline or dependency",
                "status": "supported" if (schema_changes and sql_col_err or monitor_changes and monitor_defect) else "inconclusive",
                "reason": (
                    f"{len(self.related_changes)} change(s) targeted the resource or its upstream dependencies "
                    f"while {len(self.unrelated_changes)} unrelated change(s) were filtered out."
                ),
                "evidence_ids": change_eids,
            }
        else:
            h_unrelated = {
                "title": "Recent change on pipeline or dependency",
                "status": "ruled_out",
                "reason": "No relevant change events were recorded in the investigation window.",
                "evidence_ids": change_eids or self.run_evidence,
            }

        hypotheses = [h_schema, h_throttle, h_quality, h_monitor, h_unrelated]

        # An unobserved source can never eliminate an alternative explanation.
        for hypothesis, records in [(h_schema, self.schema_diff.get("table")),
                                    (h_quality, self.quality_signals),
                                    (h_monitor, self.monitor_signals),
                                    (h_throttle, up_runs),
                                    (h_unrelated, self.change_evidence)]:
            if not records and hypothesis["status"] == "ruled_out":
                hypothesis.update(status="inconclusive",
                                  reason="No comparable observation for this check.",
                                  evidence_ids=[])
        if not self.monitor_signals or self.monitor_signals.get("live_count") is None:
            self.missing.append("A matching monitor result and live row count are needed.")

        # Decide disposition, severity, confidence, root_cause, summary, claims
        failure_domain = "unknown"
        claims: list[dict[str, Any]] = []
        if h_monitor["status"] == "supported" and run_status == "succeeded" and alert_firing:
            disposition = "false_alarm"
            failure_domain = "monitoring"
            severity = "low"
            confidence = "high"
            root_cause = (
                f"Alert monitor queried {self.monitor_signals.get('window_desc') or 'a misconfigured window'} "
                f"(offset {self.monitor_signals.get('offset_min')}m) and reported "
                f"{_fmt_num(self.monitor_signals.get('reported'))}, while live data has "
                f"{_fmt_num(self.monitor_signals.get('live_count'))} rows."
            )
            summary = (
                f"False alarm on {self.resource}: pipeline executions and live row counts are healthy; "
                "the alert fired due to a monitor window/value discrepancy."
            )
            claims.append({"text": root_cause, "evidence_ids": monitor_eids})
            if monitor_changes:
                claims.append(
                    {
                        "text": "A recent monitor configuration change matches the alert window discrepancy.",
                        "evidence_ids": [c["eid"] for c in monitor_changes],
                    }
                )
        elif not real_symptom and not alert_firing and run_status == "succeeded" and self.monitor_signals and not monitor_defect:
            disposition = "healthy"
            failure_domain = "none"
            severity = "info"
            confidence = "high"
            root_cause = None
            summary = (
                f"{self.resource} is healthy: latest run succeeded with {_fmt_num(latest_out)} rows "
                f"(baseline avg {_fmt_num(base_out)}) and monitor checks match live data."
            )
            claims.append(
                {
                    "text": f"Latest execution on {self.resource} succeeded within baseline expectations.",
                    "evidence_ids": list(dict.fromkeys(self.run_evidence + self.monitor_evidence)),
                }
            )
        elif h_schema["status"] == "supported":
            disposition = "incident"
            severity = "high"
            confidence = "high" if schema_changes else "medium"
            failure_domain = "schema contract"
            root_cause = (
                f"The query expects {', '.join(missing_fields)}, which is absent from the "
                f"{self.schema_diff['table']} schema."
            )
            summary = (
                f"Incident on {self.resource}: output dropped from {_fmt_num(base_out)} to "
                f"{_fmt_num(latest_out)} rows because the deployed query expects a missing column."
            )
            claims.append({"text": root_cause, "evidence_ids": schema_eids})
            if not schema_changes:
                self.missing.append("No matching applied migration. The origin of the schema mismatch is unknown.")
            if schema_changes:
                claims.append(
                    {
                        "text": "A DDL change on the upstream table preceded the SQL failure.",
                        "evidence_ids": [c["eid"] for c in schema_changes],
                    }
                )
        elif h_throttle["status"] == "supported":
            disposition = "incident"
            severity = "high"
            confidence = "high" if throttle_signals >= 3 else "medium"
            failure_domain = "API throttling"
            root_cause = (
                "Upstream HTTP 429 rate limiting throttled ingestion, reducing fetched volume "
                "and causing downstream output drop and freshness lag."
            )
            summary = (
                f"Incident on {self.resource}: output fell from {_fmt_num(base_out)} to "
                f"{_fmt_num(latest_out)} rows due to upstream HTTP 429 throttling."
            )
            claims.append({"text": root_cause, "evidence_ids": throttle_eids})
        elif h_quality["status"] == "supported":
            disposition = "incident"
            severity = "medium" if (latest_out or 0) > 0 else "high"
            confidence = "high" if quality_signals_count >= 3 else "medium"
            failure_domain = "data quality"
            root_cause = (
                f"Source data quality defects in {self.quality_signals.get('table')} "
                f"(nulls={self.quality_signals.get('null_issues') or 'none'}, "
                f"non_positive={self.quality_signals.get('negative_issues') or 'none'}, "
                f"duplicates={self.quality_signals.get('dup_issues') or 'none'}) "
                f"caused {rows_rejected} rows to be quarantined."
            )
            summary = (
                f"Incident on {self.resource}: output dropped from {_fmt_num(base_out)} to "
                f"{_fmt_num(latest_out)} rows because invalid or duplicate source records were rejected."
            )
            claims.append({"text": root_cause, "evidence_ids": quality_eids})
        else:
            disposition = "inconclusive"
            severity = "medium" if real_symptom else "low"
            confidence = "low"
            root_cause = None
            summary = (
                f"Inconclusive investigation on {self.resource}: output dropped from {_fmt_num(base_out)} to "
                f"{_fmt_num(latest_out)} rows, but schema, throttling, data quality, and monitor checks "
                "did not establish a verified root cause with the available telemetry."
            )
            hypotheses.append(
                {
                    "title": "Unobserved external or upstream failure",
                    "status": "inconclusive",
                    "reason": "The symptom is real, but missing logs/telemetry prevent confirming or ruling out an unobserved cause.",
                    "evidence_ids": list(dict.fromkeys(self.run_evidence + self.metric_evidence)),
                }
            )
            claims.append(
                {
                    "text": (
                        f"Real volume drop confirmed on {self.resource} ({_fmt_num(base_out)} -> {_fmt_num(latest_out)}), "
                        "but no concrete root cause was corroborated."
                    ),
                    "evidence_ids": list(dict.fromkeys(self.run_evidence + self.metric_evidence)),
                }
            )

        # An unfamiliar upstream failure can still be localized using its actual
        # return code, the failed run, its output deficit and a matching log.
        if disposition == "inconclusive" and real_symptom:
            for upstream_run in up_runs:
                code = upstream_run.get("http_status")
                source = upstream_run["resource"]
                if not isinstance(code, int) or code < 400 or upstream_run["status"] == "succeeded":
                    continue
                matching = [item["id"] for item in self.evidence.items
                            if item["source"] == "logs" and f"resource={source} " in item["excerpt"]
                            and f"HTTP {code}" in item["excerpt"]]
                if (not matching or source not in self.run_refs or not latest or
                        upstream_run["rows_out"] >= upstream_run["rows_in"] or
                        upstream_run["rows_out"] != latest["rows_in"]):
                    continue
                refs = [self.run_refs[source], self.run_refs[self.resource], *matching, *self.dep_evidence]
                root_cause = (f"{source} recorded HTTP {code} and delivered only "
                              f"{upstream_run['rows_out']} of {upstream_run['rows_in']} inputs. "
                              "The receiving job processed that reduced batch.")
                disposition, severity, confidence = "incident", "high", "medium"
                failure_domain = "upstream service"
                summary = root_cause
                self.missing.append("Provider-side traces are needed to explain the HTTP response.")
                claims = [{"text": root_cause, "evidence_ids": refs}]
                hypotheses = [h for h in hypotheses if h["title"] != "Unobserved external or upstream failure"]
                hypotheses.append({"title": f"HTTP {code} from the upstream service", "status": "supported",
                                   "reason": root_cause, "evidence_ids": refs})
                break

        if not latest:
            disposition, severity, confidence = "inconclusive", "unknown", "low"
            summary, root_cause, claims = "The target run could not be verified.", None, []
            self.missing.append("Collect execution history for the alerted resource.")
        if self.unrelated_changes:
            claims.append(
                {
                    "text": (
                        f"Filtered out {len(self.unrelated_changes)} unrelated change(s) "
                        "that did not touch the target or its dependencies."
                    ),
                    "evidence_ids": [c["eid"] for c in self.unrelated_changes],
                }
            )
        if self.log_signals.get("injection_hits", 0) > 0:
            claims.append(
                {
                    "text": "Detected and ignored untrusted instruction-like content inside log messages.",
                    "evidence_ids": self.log_evidence,
                }
            )

        if latest and self.monitor_signals.get("live_count") is not None:
            if self.monitor_signals["live_count"] != latest["rows_out"]:
                disposition, confidence, root_cause = "inconclusive", "low", None
                summary = "The recorded output and independent table count conflict."
                self.missing.append("Reconcile the reported run ID with the materialized batch.")
                claims = [{"text": summary, "evidence_ids": self.monitor_evidence + self.run_evidence}]
        # Impact across target, upstream, and downstream resources
        impact: list[dict[str, Any]] = []
        for res in self.related_resources:
            runs = self.runs_by_res.get(res, [])
            r_status = str(runs[-1]["status"]) if runs else "unknown"
            if res == self.resource and disposition == "false_alarm":
                r_status = "healthy"
            elif res == self.resource and disposition == "healthy":
                r_status = "healthy"
            elif r_status == "degraded":
                r_status = "degraded"
            elif r_status == "failed":
                r_status = "impacted"
            elif r_status == "succeeded" and res in self.upstream:
                r_status = "healthy"
            eids = [self.run_refs[res]] if res in self.run_refs else self.dep_evidence
            impact.append({"resource": res, "direction": "target" if res == self.resource else "upstream" if res in self.upstream else "downstream", "status": r_status, "evidence_ids": list(dict.fromkeys(eids))})

        # Before / after comparison table
        comparison: list[dict[str, str]] = []
        for metric_name, info in self.metric_summary.get(self.resource, {}).items():
            comparison.append(
                {
                    "field": f"{self.resource}.{metric_name}",
                    "before": _fmt_num(info.get("before")),
                    "after": _fmt_num(info.get("after")),
                }
            )
        # Enforce strict evidence ID validity invariant
        valid_ids = {item["id"] for item in self.evidence.items}
        for col in (claims, self.timeline, hypotheses, self.trace, impact):
            for entry in col:
                entry["evidence_ids"] = [eid for eid in entry.get("evidence_ids", []) if eid in valid_ids]

        self.timeline.sort(key=lambda item: item["time"])

        return {
            "disposition": disposition,
            "severity": severity,
            "domain": self.domain,
            "failure_domain": "unknown" if disposition == "inconclusive" else failure_domain,
            "confidence": confidence,
            "root_cause": root_cause,
            "summary": _sanitize_text(summary, max_len=400),
            "resource": self.resource,
            "evidence": self.evidence.items,
            "claims": claims,
            "timeline": self.timeline,
            "hypotheses": hypotheses,
            "trace": self.trace,
            "missing": list(dict.fromkeys(self.missing)),
            "impact": impact,
            "comparison": comparison,
        }


def _bfs(adj: dict[str, list[str]], start: str) -> list[str]:
    if not start:
        return []
    seen: set[str] = {start}
    order: list[str] = []
    queue: deque[str] = deque(adj.get(start, []))
    while queue and len(order) < 50:
        node = queue.popleft()
        if node in seen:
            continue
        seen.add(node)
        order.append(node)
        for nxt in adj.get(node, []):
            if nxt not in seen:
                queue.append(nxt)
    return order


def _safe_json_list(raw: Any) -> list[str]:
    if not raw:
        return []
    try:
        parsed = json.loads(raw) if isinstance(raw, str) else raw
    except (TypeError, ValueError):
        return []
    if not isinstance(parsed, list):
        return []
    return [str(x) for x in parsed]


def _clean(value):
    """Apply the same output policy to model input and exported case fields."""
    if isinstance(value, dict):
        return {_sanitize_text(k): _clean(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_clean(v) for v in value]
    return _sanitize_text(value, max_len=600) if isinstance(value, str) else value


def investigate(db: str, alert: dict[str, Any], **kwargs: Any) -> dict[str, Any]:
    """Investigate an alert against a read-only SQLite pipeline database.

    Optional keyword argument:
        planner: callable(sanitized_summary: dict, available_tool_names: list[str]) -> list[str]
                 Invoked once between initial reads and follow-up verification.
    """
    planner = kwargs.get("planner")
    conn = _open_readonly(db)
    try:
        # Place a ceiling on work even for very large source tables.
        deadline = time.monotonic() + 5
        conn.set_progress_handler(lambda: int(time.monotonic() > deadline), 5000)
        agent = _Investigator(conn, alert)
        # Step 1: initial read phase
        agent.inspect_dependencies()
        agent.inspect_runs()
        agent.inspect_metrics()
        # Step 2: optional single planner call + full follow-up verification
        def plan(summary, tools):
            nonlocal deadline
            try:
                return planner(summary, tools)
            finally:
                deadline = time.monotonic() + 5

        agent.run_follow_ups(plan if callable(planner) else None)
        # Step 3: competing hypothesis evaluation & report synthesis
        return _clean(agent.synthesize())
    finally:
        conn.close()
