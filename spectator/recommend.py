"""Evidence-driven advisory proposals. Recommendations never execute changes."""

from __future__ import annotations

import ast
import re
from typing import Any

from spectator.contracts import Proposal

_HTTP_CODE_RE = re.compile(r"\bHTTP\s+(\d{3})\b", re.I)
_RETRY_AFTER_RE = re.compile(r"(?i)retry-after\s*[:=]\s*(\d+)")
_RUN_RE = re.compile(
    r"resource=(?P<resource>\S+)\s+run=(?P<run>\S+)\s+status=(?P<status>\S+)\s+"
    r"rows_in=(?P<rows_in>\S+)\s+rows_out=(?P<rows_out>\S+)\s+rejected=(?P<rejected>\S+)\s+"
    r"baseline_avg_out=(?P<baseline>\S+)\s+http=(?P<http>\S+)\s+error_type=(?P<error_type>\S+)\s+"
    r"error=(?P<error>.*)$"
)
_METRIC_RE = re.compile(
    r"resource=(?P<resource>\S+)\s+metric=(?P<metric>\S+)\s+"
    r"baseline_avg=(?P<before>\S+)\s+latest=(?P<after>\S+)"
)
_SCHEMA_RE = re.compile(
    r"table=(?P<table>\S+)\s+missing=(?P<missing>\[[^\]]*\])\s+added=(?P<added>\[[^\]]*\])\s+"
    r"query_missing=(?P<query_missing>\[[^\]]*\])\s+actual=(?P<actual>\[[^\]]*\])"
)
_QUALITY_RE = re.compile(
    r"table=(?P<table>\S+)\s+scope=(?P<scope>\S+)\s+total_rows=(?P<total>\S+)\s+"
    r"null_or_empty=(?P<nulls>\{.*?\}|\S+)\s+non_positive=(?P<neg>\{.*?\}|\S+)\s+"
    r"duplicates=(?P<dups>\{.*?\}|\S+)"
)
_MONITOR_RE = re.compile(
    r"check=(?P<check>\S+)\s+metric=(?P<metric>\S+)\s+reported=(?P<reported>\S+)\s+"
    r"threshold=(?P<threshold>\S+)\s+window=(?P<window>.*?)\s+offset_min=(?P<offset>-?\d+)\s+"
    r"live_table_count=(?P<live>\S+)\s+mismatch=(?P<mismatch>\S+)"
)
_CHANGE_RE = re.compile(
    r"change=(?P<change>\S+)\s+resource=(?P<resource>\S+)\s+type=(?P<type>\S+)\s+"
    r"related=(?P<related>\S+)\s+summary=(?P<summary>.*?)\s+detail=(?P<detail>.*)$"
)
_DEP_RE = re.compile(
    r"resource=(?P<resource>\S+)\s+domain=(?P<domain>\S+)\s+"
    r"upstream=(?P<upstream>\[[^\]]*\])\s+downstream=(?P<downstream>\[[^\]]*\])"
)
_LOG_RE = re.compile(
    r"level=(?P<level>\S+)\s+resource=(?P<resource>\S+)\s+component=(?P<component>\S+)\s+msg=(?P<msg>.*)$"
)

_CAUSE_SCHEMA = "schema"
_CAUSE_QUALITY = "quality"
_CAUSE_THROTTLE = "throttle"
_CAUSE_MONITOR = "monitor"
_CAUSE_UPSTREAM_HTTP = "upstream_http"


def recommend(report: dict) -> Proposal:
    """Return an advisory proposal grounded in the investigation report."""
    if not isinstance(report, dict):
        return _withhold(
            "The investigation report is missing or malformed.",
            ["A complete investigation report is required before any change can be proposed."],
        )

    evidence = _index_evidence(report)
    citation_gaps = _citation_gaps(report, evidence)
    if citation_gaps:
        return _withhold(
            "The report cites records that are missing or do not resolve to collected evidence.",
            citation_gaps,
            evidence_ids=_existing_ids(report, evidence),
        )

    parsed = _parse_report(report, evidence)
    contradictions = _contradictions(report, parsed)
    if contradictions:
        return _withhold(
            "Observed records conflict, so no change is proposed until the counts and cause agree.",
            contradictions,
            evidence_ids=parsed["cited"],
        )

    disposition = str(report.get("disposition") or "").strip().lower()
    confidence = str(report.get("confidence") or "").strip().lower()
    root_cause = report.get("root_cause")
    supported = [
        hyp for hyp in report.get("hypotheses") or []
        if isinstance(hyp, dict) and str(hyp.get("status") or "") == "supported"
    ]

    if disposition == "healthy":
        return _withhold(
            "The latest run and monitor agree with the baseline, so no corrective change is proposed.",
            ["A verified incident or monitor defect is required before recommending a change."],
            evidence_ids=parsed["cited"],
        )
    if disposition == "inconclusive" or not root_cause:
        missing = _missing_proof(report, parsed, extra=[
            "A corroborated root cause with matching evidence is required."
        ])
        return _withhold(
            "The investigation is inconclusive, so a change would rest on incomplete proof.",
            missing,
            evidence_ids=parsed["cited"],
        )
    if confidence not in {"high", "medium"}:
        return _withhold(
            "Confidence is too weak to recommend a specific change.",
            ["High or medium evidence grade with matching citations is required."],
            evidence_ids=parsed["cited"],
        )
    if disposition not in {"incident", "false_alarm"}:
        return _withhold(
            "The report disposition does not support an advisory change.",
            ["Disposition must be incident or false_alarm with a verified cause."],
            evidence_ids=parsed["cited"],
        )
    if not supported:
        return _withhold(
            "No hypothesis is marked supported with cited evidence.",
            ["A supported hypothesis and its evidence references are required."],
            evidence_ids=parsed["cited"],
        )
    if any(not hyp.get("evidence_ids") for hyp in supported):
        return _withhold(
            "A supported hypothesis is missing evidence citations.",
            ["Each supported hypothesis must cite collected evidence records."],
            evidence_ids=parsed["cited"],
        )

    matches = _matching_causes(parsed)
    if not matches:
        return _withhold(
            "The published cause is not backed by matching schema, quality, HTTP, or monitor evidence.",
            _missing_proof(report, parsed, extra=[
                "Collect matching records that independently confirm the published cause."
            ]),
            evidence_ids=parsed["cited"],
        )
    if len(matches) > 1:
        labels = ", ".join(item["kind"] for item in matches)
        return _withhold(
            "More than one cause is independently supported, so the recommendation is withheld.",
            [f"Reconcile competing supported causes: {labels}."],
            evidence_ids=parsed["cited"],
        )

    cause = matches[0]
    if disposition == "false_alarm" and cause["kind"] != _CAUSE_MONITOR:
        return _withhold(
            "A false alarm was reported, but monitor-only evidence does not match that conclusion.",
            ["A monitor mismatch with healthy pipeline output is required for a monitor-only change."],
            evidence_ids=parsed["cited"],
        )
    if disposition == "incident" and cause["kind"] == _CAUSE_MONITOR:
        return _withhold(
            "Monitor evidence indicates a false alarm, which conflicts with an incident disposition.",
            ["Reconcile the disposition with monitor and pipeline records."],
            evidence_ids=parsed["cited"],
        )
    if not _cause_is_cited(cause, supported, evidence):
        return _withhold(
            "The matching cause is not referenced by a supported hypothesis.",
            ["Cite the schema, quality, HTTP, or monitor records that prove the cause."],
            evidence_ids=parsed["cited"],
        )

    return _proposal_for(cause, parsed, report)


def _withhold(reason: str, missing: list[str], evidence_ids: list[str] | None = None) -> Proposal:
    return {
        "eligible": False,
        "reason": reason,
        "change": "",
        "scope": [],
        "impact": "",
        "risks": [],
        "prerequisites": [],
        "validation": [],
        "rollback_trigger": "",
        "rollback_steps": [],
        "evidence_ids": list(evidence_ids or []),
        "missing": _unique(missing),
    }


def _index_evidence(report: dict) -> dict[str, dict[str, str]]:
    indexed: dict[str, dict[str, str]] = {}
    for item in report.get("evidence") or []:
        if not isinstance(item, dict):
            continue
        eid = str(item.get("id") or "").strip()
        if not eid:
            continue
        indexed[eid] = {
            "id": eid,
            "source": str(item.get("source") or ""),
            "time": str(item.get("time") or ""),
            "excerpt": str(item.get("excerpt") or ""),
        }
    return indexed


def _citation_gaps(report: dict, evidence: dict[str, dict[str, str]]) -> list[str]:
    gaps: list[str] = []
    if not evidence:
        gaps.append("The report contains no evidence records to cite.")
        return gaps

    collections = (
        ("claims", report.get("claims")),
        ("hypotheses", report.get("hypotheses")),
        ("timeline", report.get("timeline")),
        ("trace", report.get("trace")),
        ("impact", report.get("impact")),
    )
    for name, rows in collections:
        if rows is None:
            continue
        if not isinstance(rows, list):
            gaps.append(f"{name} is not a list of cited records.")
            continue
        for row in rows:
            if not isinstance(row, dict):
                gaps.append(f"A {name} entry is malformed.")
                continue
            ids = row.get("evidence_ids")
            if ids is None:
                continue
            if not isinstance(ids, list):
                gaps.append(f"A {name} entry has non-list evidence references.")
                continue
            for eid in ids:
                if str(eid) not in evidence:
                    gaps.append(f"{name} cites missing evidence id {eid}.")
    claims = report.get("claims") or []
    if report.get("root_cause") and isinstance(claims, list):
        cited_claims = [
            claim for claim in claims
            if isinstance(claim, dict) and claim.get("evidence_ids")
        ]
        if not cited_claims:
            gaps.append("The published cause has no claim that cites evidence.")
    return _unique(gaps)


def _existing_ids(report: dict, evidence: dict[str, dict[str, str]]) -> list[str]:
    ids: list[str] = []
    for claim in report.get("claims") or []:
        if isinstance(claim, dict):
            ids.extend(str(eid) for eid in claim.get("evidence_ids") or [] if str(eid) in evidence)
    return _unique(ids) or list(evidence)


def _parse_report(report: dict, evidence: dict[str, dict[str, str]]) -> dict[str, Any]:
    by_source: dict[str, list[dict[str, str]]] = {}
    for item in evidence.values():
        by_source.setdefault(item["source"], []).append(item)

    runs = [_parse_run(item) for item in by_source.get("pipeline_runs", [])]
    runs = [item for item in runs if item]
    metrics = [_parse_metric(item) for item in by_source.get("metrics", [])]
    metrics = [item for item in metrics if item]
    schemas = [_parse_schema(item) for item in by_source.get("schema_snapshots", [])]
    schemas = [item for item in schemas if item]
    quality = [_parse_quality(item) for item in by_source.get("data_quality_sql", [])]
    quality = [item for item in quality if item]
    monitors = [_parse_monitor(item) for item in by_source.get("monitor_checks", [])]
    monitors = [item for item in monitors if item]
    changes = [_parse_change(item) for item in by_source.get("changes", [])]
    changes = [item for item in changes if item]
    logs = [_parse_log(item) for item in by_source.get("logs", [])]
    logs = [item for item in logs if item]
    deps = [_parse_dep(item) for item in by_source.get("dependencies", [])]
    deps = [item for item in deps if item]

    resource = str(report.get("resource") or (deps[0]["resource"] if deps else "")).strip()
    target_runs = [row for row in runs if row["resource"] == resource]
    latest = target_runs[-1] if target_runs else (runs[-1] if runs else None)
    cited = _unique(
        [eid for hyp in report.get("hypotheses") or [] if isinstance(hyp, dict)
         for eid in hyp.get("evidence_ids") or [] if str(eid) in evidence]
        + [eid for claim in report.get("claims") or [] if isinstance(claim, dict)
           for eid in claim.get("evidence_ids") or [] if str(eid) in evidence]
    )
    return {
        "resource": resource,
        "runs": runs,
        "latest": latest,
        "metrics": metrics,
        "schemas": schemas,
        "quality": quality,
        "monitors": monitors,
        "changes": changes,
        "logs": logs,
        "deps": deps[0] if deps else {},
        "cited": cited,
        "evidence": evidence,
        "by_source": by_source,
    }


def _contradictions(report: dict, parsed: dict[str, Any]) -> list[str]:
    gaps: list[str] = []
    latest = parsed.get("latest")
    monitor = parsed["monitors"][-1] if parsed["monitors"] else None
    if latest and monitor and monitor.get("live") is not None and latest.get("rows_out") is not None:
        if abs(float(monitor["live"]) - float(latest["rows_out"])) > 0.001:
            gaps.append("The recorded run output and independent live table count disagree.")
    comparison = report.get("comparison") or []
    if latest and isinstance(comparison, list):
        for row in comparison:
            if not isinstance(row, dict):
                continue
            field = str(row.get("field") or "")
            if field.endswith(".row_count") and parsed["resource"] and parsed["resource"] in field:
                after = _to_float(row.get("after"))
                if after is not None and latest.get("rows_out") is not None:
                    if abs(after - float(latest["rows_out"])) > 0.001:
                        gaps.append("The comparison row count conflicts with the latest run output.")
    return gaps


def _matching_causes(parsed: dict[str, Any]) -> list[dict[str, Any]]:
    found: list[dict[str, Any]] = []
    schema = _match_schema(parsed)
    quality = _match_quality(parsed)
    throttle = _match_throttle(parsed)
    monitor = _match_monitor(parsed)
    upstream = _match_upstream_http(parsed)
    for item in (schema, quality, throttle, monitor, upstream):
        if item:
            found.append(item)
    # A monitor-only false alarm is exclusive of pipeline failure causes.
    if monitor and any(item["kind"] != _CAUSE_MONITOR for item in found):
        found = [item for item in found if item["kind"] != _CAUSE_MONITOR]
    # Throttle is a specific HTTP 429 case of upstream HTTP failure.
    if throttle and upstream:
        found = [item for item in found if item["kind"] != _CAUSE_UPSTREAM_HTTP]
    return found


def _match_schema(parsed: dict[str, Any]) -> dict[str, Any] | None:
    latest = parsed.get("latest")
    schema = parsed["schemas"][-1] if parsed["schemas"] else None
    if not latest or not schema:
        return None
    missing = list(schema.get("query_missing") or schema.get("missing") or [])
    if not missing:
        return None
    error_text = str(latest.get("error") or "").lower()
    failed = str(latest.get("status") or "") == "failed"
    mentioned = any(col.lower() in error_text for col in missing)
    log_hit = any(
        log["resource"] == latest["resource"]
        and any(col.lower() in str(log.get("msg") or "").lower() for col in missing)
        for log in parsed["logs"]
    )
    if not (failed and (mentioned or log_hit or latest.get("error_type"))):
        return None
    related_changes = [
        change for change in parsed["changes"]
        if change.get("related") and change.get("type") == "ddl_migration"
        and schema.get("table") in str(change.get("detail") or "")
        and any(col in str(change.get("detail") or "") for col in missing)
    ]
    ids = _unique(
        [schema["id"], latest["id"]]
        + [log["id"] for log in parsed["logs"] if log["resource"] == latest["resource"]]
        + [change["id"] for change in related_changes]
    )
    return {
        "kind": _CAUSE_SCHEMA,
        "missing": missing,
        "added": list(schema.get("added") or []),
        "table": schema.get("table") or "",
        "actual": list(schema.get("actual") or []),
        "changes": related_changes,
        "ids": ids,
        "latest": latest,
    }


def _match_quality(parsed: dict[str, Any]) -> dict[str, Any] | None:
    latest = parsed.get("latest")
    profile = parsed["quality"][-1] if parsed["quality"] else None
    if not latest or not profile:
        return None
    rejected = int(latest.get("rejected") or 0)
    defects = bool(profile.get("nulls") or profile.get("neg") or profile.get("dups"))
    if not defects or rejected <= 0:
        return None
    ids = _unique(
        [profile["id"], latest["id"]]
        + [log["id"] for log in parsed["logs"] if log["resource"] == latest["resource"]]
    )
    return {
        "kind": _CAUSE_QUALITY,
        "profile": profile,
        "rejected": rejected,
        "ids": ids,
        "latest": latest,
    }


def _match_throttle(parsed: dict[str, Any]) -> dict[str, Any] | None:
    latest = parsed.get("latest")
    if not latest:
        return None
    upstream_names = set(_as_list(parsed.get("deps", {}).get("upstream")))
    up_runs = [
        row for row in parsed["runs"]
        if row["resource"] != parsed["resource"]
        and (not upstream_names or row["resource"] in upstream_names)
        and row.get("http") == 429
    ]
    if not up_runs:
        up_runs = [row for row in parsed["runs"] if row.get("http") == 429]
    if not up_runs:
        return None
    drop = _volume_drop(latest)
    metric_hit = any(
        row["metric"] == "http_429_count" and (_to_float(row.get("after")) or 0) > 0
        for row in parsed["metrics"]
    )
    log_hit = any(_http_codes(log.get("msg")).intersection({429}) for log in parsed["logs"])
    latency_hit = any(
        row["metric"] == "latency_ms"
        and (_to_float(row.get("before")) or 0) > 0
        and (_to_float(row.get("after")) or 0) >= 3.0 * float(row["before"])
        for row in parsed["metrics"]
    )
    signals = sum([True, metric_hit, log_hit, latency_hit])
    if signals < 2 or drop <= 0:
        return None
    source = up_runs[-1]
    ids = _unique(
        [source["id"], latest["id"]]
        + [row["id"] for row in parsed["metrics"] if row["resource"] in {source["resource"], parsed["resource"]}]
        + [log["id"] for log in parsed["logs"] if log["resource"] == source["resource"]]
    )
    retry_after = _retry_after(source.get("error")) or next(
        (_retry_after(log.get("msg")) for log in parsed["logs"] if _retry_after(log.get("msg"))),
        None,
    )
    return {
        "kind": _CAUSE_THROTTLE,
        "upstream": source,
        "retry_after": retry_after,
        "ids": ids,
        "latest": latest,
    }


def _match_monitor(parsed: dict[str, Any]) -> dict[str, Any] | None:
    latest = parsed.get("latest")
    monitor = parsed["monitors"][-1] if parsed["monitors"] else None
    if not latest or not monitor:
        return None
    if str(latest.get("status") or "") != "succeeded":
        return None
    if _volume_drop(latest) >= 0.4 or int(latest.get("rejected") or 0) > 0:
        return None
    live = monitor.get("live")
    reported = monitor.get("reported")
    threshold = monitor.get("threshold")
    if live is None or reported is None:
        return None
    mismatch = abs(float(reported) - float(live)) > 0.001
    healthy_live = threshold is None or float(live) >= float(threshold)
    offset = int(monitor.get("offset") or 0)
    if not (mismatch and (offset != 0 or healthy_live)):
        return None
    related = [
        change for change in parsed["changes"]
        if change.get("related") and change.get("type") == "monitor_config"
    ]
    ids = _unique(
        [monitor["id"], latest["id"]]
        + [change["id"] for change in related]
    )
    return {
        "kind": _CAUSE_MONITOR,
        "monitor": monitor,
        "changes": related,
        "ids": ids,
        "latest": latest,
    }


def _match_upstream_http(parsed: dict[str, Any]) -> dict[str, Any] | None:
    latest = parsed.get("latest")
    if not latest:
        return None
    upstream_names = set(_as_list(parsed.get("deps", {}).get("upstream")))
    candidates = []
    for row in parsed["runs"]:
        code = row.get("http")
        if row["resource"] == parsed["resource"]:
            continue
        if upstream_names and row["resource"] not in upstream_names:
            continue
        if not isinstance(code, int) or code < 400:
            continue
        if str(row.get("status") or "") == "succeeded":
            continue
        matching_logs = [
            log for log in parsed["logs"]
            if log["resource"] == row["resource"] and code in _http_codes(log.get("msg"))
        ]
        if not matching_logs:
            continue
        if row.get("rows_out") is None or row.get("rows_in") is None:
            continue
        if float(row["rows_out"]) >= float(row["rows_in"]):
            continue
        if latest.get("rows_in") is None or float(row["rows_out"]) != float(latest["rows_in"]):
            continue
        candidates.append((row, matching_logs, code))
    if not candidates or _volume_drop(latest) <= 0:
        return None
    source, matching_logs, code = candidates[-1]
    ids = _unique(
        [source["id"], latest["id"]]
        + [log["id"] for log in matching_logs]
        + [dep_id for dep_id in _dep_ids(parsed)]
    )
    return {
        "kind": _CAUSE_UPSTREAM_HTTP,
        "upstream": source,
        "code": code,
        "ids": ids,
        "latest": latest,
    }


def _cause_is_cited(
    cause: dict[str, Any],
    supported: list[dict[str, Any]],
    evidence: dict[str, dict[str, str]],
) -> bool:
    needed = set(cause.get("ids") or [])
    if not needed:
        return False
    cited: set[str] = set()
    for hyp in supported:
        cited.update(str(eid) for eid in hyp.get("evidence_ids") or [] if str(eid) in evidence)
    # Require overlap with the records that actually prove the cause.
    return bool(needed & cited)


def _proposal_for(cause: dict[str, Any], parsed: dict[str, Any], report: dict) -> Proposal:
    builders = {
        _CAUSE_SCHEMA: _schema_proposal,
        _CAUSE_QUALITY: _quality_proposal,
        _CAUSE_THROTTLE: _throttle_proposal,
        _CAUSE_MONITOR: _monitor_proposal,
        _CAUSE_UPSTREAM_HTTP: _upstream_http_proposal,
    }
    proposal = builders[cause["kind"]](cause, parsed, report)
    proposal["evidence_ids"] = [eid for eid in proposal["evidence_ids"] if eid in parsed["evidence"]]
    proposal["missing"] = _unique(list(proposal.get("missing") or []) + list(report.get("missing") or []))
    return proposal


def _schema_proposal(cause: dict[str, Any], parsed: dict[str, Any], report: dict) -> Proposal:
    resource = parsed["resource"] or "the target job"
    table = cause["table"] or "the input table"
    missing = ", ".join(cause["missing"])
    added = ", ".join(cause["added"])
    latest = cause["latest"]
    rename = bool(cause["added"]) and bool(cause["changes"])
    if rename and len(cause["added"]) == len(cause["missing"]) == 1:
        change = (
            f"If the producer confirms equivalent meaning and units, update {resource} to read {added} from {table} "
            f"in place of the absent field(s) {missing}, then redeploy only that query."
        )
    else:
        change = (
            f"Align the deployed query on {resource} with the live {table} schema by removing "
            f"or replacing references to absent field(s) {missing}."
        )
    scope = _unique([resource, table] + _as_list(parsed.get("deps", {}).get("upstream")))
    impact = (
        f"{resource} wrote {_fmt(latest.get('rows_out'))} rows after the query failed on {missing}. "
        f"Downstream consumers in {_fmt_list(parsed.get('deps', {}).get('downstream'))} may have stale data. Verify their freshness separately."
    )
    missing_proof = []
    if not cause["changes"]:
        missing_proof.append("No matching applied migration. Confirm whether the query or the table should change.")
    return {
        "eligible": True,
        "reason": (
            f"Schema evidence shows {table} lacks {missing}, and the latest {resource} run failed "
            "on that mismatch."
        ),
        "change": change,
        "scope": scope,
        "impact": impact,
        "risks": [
            "Updating the query to a renamed field can hide an unintended producer change.",
            "A partial query edit can leave downstream consumers reading empty or stale output.",
        ],
        "prerequisites": [
            "Human approval of this advisory proposal before any query or schema edit.",
            f"Confirm the live columns on {table} still match the cited schema snapshot.",
            "Verify the last compatible query and schema pair in isolation before rollout.",
        ],
        "validation": [
            f"The next {resource} run status is succeeded.",
            f"The next {resource} rows_out is at least the cited baseline {_fmt(latest.get('baseline'))}.",
            f"A fresh schema check shows query references resolve against live {table} columns.",
        ],
        "rollback_trigger": (
            f"Rollback if the next {resource} run fails, rows_out stays below the cited threshold, "
            "or the query still references an absent column."
        ),
        "rollback_steps": [
            f"Pause publication from {resource} and retain the last verified output.",
            f"Restore a verified compatible query and {table} contract together. If unavailable, escalate and keep publication paused.",
        ],
        "evidence_ids": cause["ids"],
        "missing": missing_proof,
    }


def _quality_proposal(cause: dict[str, Any], parsed: dict[str, Any], report: dict) -> Proposal:
    resource = parsed["resource"] or "the target job"
    profile = cause["profile"]
    table = profile.get("table") or "the source table"
    latest = cause["latest"]
    defect_bits = []
    if profile.get("nulls"):
        defect_bits.append(f"null or empty values {_fmt_map(profile['nulls'])}")
    if profile.get("neg"):
        defect_bits.append(f"non-positive values {_fmt_map(profile['neg'])}")
    if profile.get("dups"):
        defect_bits.append(f"duplicate keys {_fmt_map(profile['dups'])}")
    defects = "; ".join(defect_bits) or "invalid source records"
    change = (
        f"Repair or quarantine the defective records in {table} ({defects}) at the producer, "
        f"keep the existing quality gate on {resource}, and reprocess only the affected batch."
    )
    scope = _unique([resource, table] + _as_list(parsed.get("deps", {}).get("upstream")))
    return {
        "eligible": True,
        "reason": (
            f"Live quality profiling of {table} found defects and {resource} rejected "
            f"{cause['rejected']} rows."
        ),
        "change": change,
        "scope": scope,
        "impact": (
            f"{resource} accepted {_fmt(latest.get('rows_out'))} of {_fmt(latest.get('rows_in'))} inputs "
            f"after rejecting {cause['rejected']} records. Dependent reports may be incomplete."
        ),
        "risks": [
            "Relaxing the quality gate would admit invalid or duplicate records into curated output.",
            "Reprocessing without producer repair can repeat the same rejections.",
        ],
        "prerequisites": [
            "Human approval of this advisory proposal before producer or batch changes.",
            f"Preserve the current quality rules on {resource}.",
            f"Identify the producer of {table} and isolate the defective batch.",
        ],
        "validation": [
            f"The next profile of {table} reports zero null, non-positive, and duplicate defects.",
            f"{resource} rows_rejected equals 0 on the reprocessed batch.",
            f"{resource} rows_out meets or exceeds the cited baseline {_fmt(latest.get('baseline'))}.",
        ],
        "rollback_trigger": (
            f"Rollback if reprocessing increases rejected rows, curated output stays below baseline, "
            f"or {table} still contains the cited defects."
        ),
        "rollback_steps": [
            f"Stop reprocessing and restore the previous {table} batch if a replacement was loaded.",
            f"Keep the quality gate on {resource} unchanged and return consumers to the last accepted batch.",
        ],
        "evidence_ids": cause["ids"],
        "missing": [],
    }


def _throttle_proposal(cause: dict[str, Any], parsed: dict[str, Any], report: dict) -> Proposal:
    resource = parsed["resource"] or "the target job"
    upstream = cause["upstream"]
    source = upstream["resource"]
    latest = cause["latest"]
    wait = (
        f" Honor Retry-After {cause['retry_after']} seconds before the next fetch."
        if cause.get("retry_after") else
        " Wait for the upstream rate-limit window to clear before the next fetch."
    )
    change = (
        f"Reduce the request rate of {source} and retry the incomplete fetch with bounded backoff."
        f"{wait} Then rerun {resource} on the completed input batch."
    )
    scope = _unique([source, resource] + _as_list(parsed.get("deps", {}).get("downstream")))
    return {
        "eligible": True,
        "reason": (
            f"{source} recorded HTTP 429 and delivered {_fmt(upstream.get('rows_out'))} of "
            f"{_fmt(upstream.get('rows_in'))} inputs, which reduced {resource} output."
        ),
        "change": change,
        "scope": scope,
        "impact": (
            f"{resource} output fell from baseline {_fmt(latest.get('baseline'))} to "
            f"{_fmt(latest.get('rows_out'))} rows because ingestion was throttled."
        ),
        "risks": [
            "Retrying immediately can extend the upstream rate limit and drop more records.",
            "Raising concurrency to catch up can repeat HTTP 429 responses.",
        ],
        "prerequisites": [
            "Human approval of this advisory proposal before changing fetch rate or retries.",
            f"Confirm {source} still reports HTTP 429 or an exhausted retry budget.",
            "Verify checkpoint and deduplication keys before replay. Preserve schema and quality checks.",
        ],
        "validation": [
            f"{source} latest http_status is 200 and http_429_count returns to 0.",
            f"{source} rows_out recovers toward the cited input volume {_fmt(upstream.get('rows_in'))}.",
            f"{resource} rows_out meets or exceeds the cited baseline {_fmt(latest.get('baseline'))}.",
        ],
        "rollback_trigger": (
            f"Rollback if HTTP 429 responses continue, {source} rows_out stays reduced, "
            f"or {resource} output remains below baseline after the paced retry."
        ),
        "rollback_steps": [
            f"Stop the replay and restore the previous request-rate settings on {source}.",
            f"Leave {resource} on the last complete batch until upstream volume recovers.",
        ],
        "evidence_ids": cause["ids"],
        "missing": [],
    }


def _monitor_proposal(cause: dict[str, Any], parsed: dict[str, Any], report: dict) -> Proposal:
    resource = parsed["resource"] or "the target job"
    monitor = cause["monitor"]
    latest = cause["latest"]
    offset = monitor.get("offset")
    change = (
        f"Restore the {resource} monitor window to the current run with offset 0 minutes, "
        f"replacing the cited offset of {offset} minutes that reported {_fmt(monitor.get('reported'))} "
        f"while the live table held {_fmt(monitor.get('live'))} rows."
    )
    return {
        "eligible": True,
        "reason": (
            f"The pipeline run succeeded with {_fmt(latest.get('rows_out'))} rows, but the monitor "
            f"reported {_fmt(monitor.get('reported'))} from a mismatched window."
        ),
        "change": change,
        "scope": [resource],
        "impact": (
            f"The false alarm did not reduce {resource} output. Only the monitor configuration "
            "is in scope. Verify dependent reports independently."
        ),
        "risks": [
            "Changing the monitor without confirming live counts could hide a later real drop.",
            "Leaving the shifted window in place will keep firing false alarms.",
        ],
        "prerequisites": [
            "Human approval of this advisory proposal before editing monitor configuration.",
            f"Reconfirm that {resource} live row count still matches the successful run.",
            "Keep a copy of the current monitor window and offset for rollback.",
        ],
        "validation": [
            f"The monitor reported_value equals the live table count for {resource}.",
            "The monitor window_offset_min equals 0 and a simulated missing batch still fires an alert.",
            f"{resource} rows_out remains at the successful baseline {_fmt(latest.get('baseline'))}.",
        ],
        "rollback_trigger": (
            "Rollback if the corrected monitor disagrees with a fresh live count, or if "
            "a controlled missing batch no longer raises an alert."
        ),
        "rollback_steps": [
            f"Restore the previous monitor window and offset on {resource}.",
            "Recompare the monitor reading with an independent live table count.",
        ],
        "evidence_ids": cause["ids"],
        "missing": [],
    }


def _upstream_http_proposal(cause: dict[str, Any], parsed: dict[str, Any], report: dict) -> Proposal:
    resource = parsed["resource"] or "the target job"
    upstream = cause["upstream"]
    source = upstream["resource"]
    code = cause["code"]
    latest = cause["latest"]
    change = (
        f"Restore availability of the upstream service used by {source} after HTTP {code}, "
        f"then replay the incomplete fetch and rerun {resource} on the recovered batch."
    )
    scope = _unique([source, resource] + _as_list(parsed.get("deps", {}).get("downstream")))
    return {
        "eligible": True,
        "reason": (
            f"{source} recorded HTTP {code} and delivered {_fmt(upstream.get('rows_out'))} of "
            f"{_fmt(upstream.get('rows_in'))} inputs, matching the reduced {resource} batch."
        ),
        "change": change,
        "scope": scope,
        "impact": (
            f"{resource} processed only {_fmt(latest.get('rows_in'))} inputs and wrote "
            f"{_fmt(latest.get('rows_out'))} rows after the upstream HTTP {code} failure."
        ),
        "risks": [
            "Replaying while the upstream service is still failing can repeat the short batch.",
            "Provider-side cause may remain unknown even after a successful retry.",
        ],
        "prerequisites": [
            "Human approval of this advisory proposal before replaying the fetch.",
            f"Confirm {source} now returns a success status instead of HTTP {code}.",
            "Collect provider-side traces if the HTTP error repeats.",
        ],
        "validation": [
            f"{source} latest http_status is below 400.",
            f"{source} rows_out recovers toward {_fmt(upstream.get('rows_in'))} inputs.",
            f"{resource} rows_out meets or exceeds the cited baseline {_fmt(latest.get('baseline'))}.",
        ],
        "rollback_trigger": (
            f"Rollback if {source} again returns HTTP {code} or {resource} output stays below baseline."
        ),
        "rollback_steps": [
            f"Stop the replay and keep {resource} on the last complete batch.",
            f"Restore the previous fetch schedule on {source} until the upstream service is healthy.",
        ],
        "evidence_ids": cause["ids"],
        "missing": ["Provider-side traces are needed to explain the HTTP response."],
    }


def _missing_proof(report: dict, parsed: dict[str, Any], extra: list[str] | None = None) -> list[str]:
    missing = [str(item) for item in (report.get("missing") or []) if str(item).strip()]
    if not parsed.get("logs"):
        missing.append("Latest-run logs are absent, so the cause cannot be corroborated.")
    if not parsed.get("latest"):
        missing.append("The target run record is missing.")
    if extra:
        missing.extend(extra)
    return _unique(missing)


def _parse_run(item: dict[str, str]) -> dict[str, Any] | None:
    match = _RUN_RE.search(item["excerpt"])
    if not match:
        return None
    http_raw = match.group("http")
    return {
        "id": item["id"],
        "resource": match.group("resource"),
        "run": match.group("run"),
        "status": match.group("status"),
        "rows_in": _to_float(match.group("rows_in")),
        "rows_out": _to_float(match.group("rows_out")),
        "rejected": _to_float(match.group("rejected")) or 0,
        "baseline": _to_float(match.group("baseline")),
        "http": int(http_raw) if str(http_raw).isdigit() else None,
        "error_type": None if match.group("error_type") in {"None", "none"} else match.group("error_type"),
        "error": "" if match.group("error") in {"None", "none"} else match.group("error"),
    }


def _parse_metric(item: dict[str, str]) -> dict[str, Any] | None:
    match = _METRIC_RE.search(item["excerpt"])
    if not match:
        return None
    return {
        "id": item["id"],
        "resource": match.group("resource"),
        "metric": match.group("metric"),
        "before": match.group("before"),
        "after": match.group("after"),
    }


def _parse_schema(item: dict[str, str]) -> dict[str, Any] | None:
    match = _SCHEMA_RE.search(item["excerpt"])
    if not match:
        return None
    return {
        "id": item["id"],
        "table": match.group("table"),
        "missing": _literal_list(match.group("missing")),
        "added": _literal_list(match.group("added")),
        "query_missing": _literal_list(match.group("query_missing")),
        "actual": _literal_list(match.group("actual")),
    }


def _parse_quality(item: dict[str, str]) -> dict[str, Any] | None:
    match = _QUALITY_RE.search(item["excerpt"])
    if not match:
        excerpt = item["excerpt"]
        table = _field(excerpt, "table")
        if not table:
            return None
        return {
            "id": item["id"],
            "table": table,
            "nulls": _maybe_map(_field(excerpt, "null_or_empty")),
            "neg": _maybe_map(_field(excerpt, "non_positive")),
            "dups": _maybe_map(_field(excerpt, "duplicates")),
        }
    return {
        "id": item["id"],
        "table": match.group("table"),
        "nulls": _maybe_map(match.group("nulls")),
        "neg": _maybe_map(match.group("neg")),
        "dups": _maybe_map(match.group("dups")),
    }


def _parse_monitor(item: dict[str, str]) -> dict[str, Any] | None:
    match = _MONITOR_RE.search(item["excerpt"])
    if not match:
        return None
    live_raw = match.group("live")
    return {
        "id": item["id"],
        "reported": _to_float(match.group("reported")),
        "threshold": _to_float(match.group("threshold")),
        "window": match.group("window"),
        "offset": int(match.group("offset")),
        "live": None if live_raw in {"n/a", "None"} else _to_float(live_raw),
        "mismatch": match.group("mismatch") == "True",
    }


def _parse_change(item: dict[str, str]) -> dict[str, Any] | None:
    match = _CHANGE_RE.search(item["excerpt"])
    if not match:
        return None
    return {
        "id": item["id"],
        "change": match.group("change"),
        "resource": match.group("resource"),
        "type": match.group("type"),
        "related": match.group("related") == "True",
        "summary": match.group("summary"),
        "detail": match.group("detail"),
    }


def _parse_log(item: dict[str, str]) -> dict[str, Any] | None:
    match = _LOG_RE.search(item["excerpt"])
    if not match:
        return None
    return {
        "id": item["id"],
        "level": match.group("level"),
        "resource": match.group("resource"),
        "component": match.group("component"),
        "msg": match.group("msg"),
    }


def _parse_dep(item: dict[str, str]) -> dict[str, Any] | None:
    match = _DEP_RE.search(item["excerpt"])
    if not match:
        return None
    return {
        "id": item["id"],
        "resource": match.group("resource"),
        "upstream": _literal_list(match.group("upstream")),
        "downstream": _literal_list(match.group("downstream")),
    }


def _dep_ids(parsed: dict[str, Any]) -> list[str]:
    return [item["id"] for item in parsed["by_source"].get("dependencies", [])]


def _volume_drop(latest: dict[str, Any]) -> float:
    baseline = latest.get("baseline")
    current = latest.get("rows_out")
    if baseline is None or current is None or float(baseline) <= 0:
        return 0.0
    return (float(baseline) - float(current)) / float(baseline)


def _http_codes(text: Any) -> set[int]:
    return {int(code) for code in _HTTP_CODE_RE.findall(str(text or ""))}


def _retry_after(text: Any) -> str | None:
    match = _RETRY_AFTER_RE.search(str(text or ""))
    return match.group(1) if match else None


def _literal_list(raw: str) -> list[str]:
    try:
        value = ast.literal_eval(raw)
    except (SyntaxError, ValueError):
        return []
    if not isinstance(value, list):
        return []
    return [str(item) for item in value]


def _maybe_map(raw: Any) -> dict[str, int] | str:
    text = "" if raw is None else str(raw)
    if text in {"", "none", "None"}:
        return {}
    try:
        value = ast.literal_eval(text)
    except (SyntaxError, ValueError):
        return text
    if isinstance(value, dict):
        return {str(k): int(v) for k, v in value.items()}
    return {}


def _field(excerpt: str, name: str) -> str:
    match = re.search(rf"{name}=(\{{.*?\}}|\S+)", excerpt)
    return match.group(1) if match else ""


def _as_list(value: Any) -> list[str]:
    if isinstance(value, list):
        return [str(item) for item in value if str(item) and str(item) != "none"]
    return []


def _to_float(value: Any) -> float | None:
    if value is None:
        return None
    text = str(value).strip()
    if text in {"", "n/a", "None", "none"}:
        return None
    try:
        return float(text)
    except ValueError:
        return None


def _fmt(value: Any) -> str:
    number = _to_float(value)
    if number is None:
        return "n/a"
    if float(number).is_integer():
        return str(int(number))
    return str(number)


def _fmt_list(value: Any) -> str:
    items = _as_list(value)
    return ", ".join(items) if items else "none recorded"


def _fmt_map(value: Any) -> str:
    if isinstance(value, dict):
        return ", ".join(f"{key}={count}" for key, count in value.items()) or "none"
    return str(value)


def _unique(values: list[Any]) -> list[str]:
    seen: set[str] = set()
    ordered: list[str] = []
    for value in values:
        text = str(value)
        if not text or text in seen:
            continue
        seen.add(text)
        ordered.append(text)
    return ordered
