# Integrating a pipeline

Give Spectator a current SQLite snapshot of a row-count pipeline and its latest signal. One database represents one environment. Use registered resource names, unique run IDs and sortable UTC timestamps in `YYYY-MM-DDTHH:MM:SSZ`. The database itself is the read-only adapter. For another source, project telemetry into these views of the data as ordinary SQLite tables before invoking Spectator.

## Signal

```json
{
  "alert_id": "volume-004",
  "ts": "2026-12-24T22:00:28Z",
  "resource": "curated_shipments_pipe",
  "metric": "row_count",
  "observed_value": 0,
  "threshold": 20,
  "status": "firing"
}
```

Resource selects a registered job. The source system defines the threshold. Use `firing` or `ok`. The message is optional. The controller reads job outcomes, measurements and monitor configuration independently.

## Tables

See the [reference DDL](../spectator/lab.py) and [independent commerce fixture](../tests/test_spectator.py) for exact columns. Start with a small snapshot covering the relevant batch and at least one prior successful run.

| Table | Role |
| --- | --- |
| resources | Name, kind, business domain and physical source and target table names |
| dependencies | Directed upstream and downstream edges |
| pipeline_runs | Per-resource run times, status, row counts, errors and HTTP outcome |
| metrics | Timestamped resource series with metric, value, unit and run ID |
| schema_snapshots | Actual and expected column lists as JSON, table name and deployed SQL |
| changes | Timestamped release records with resource, change type, summary and detail |
| logs | Timestamped, run-linked events with level, component and message |
| monitor_checks | Observed row count, threshold, offset, target table and run ID |
| Input and output tables | Aggregate checks on the latest inserted batch and the monitored output run |

The bounded history queries keep up to 256 executions, 1,024 metric samples, 80 schema snapshots, 256 logs and 64 changes up to the signal time. Reachability stops at 50 resources in each direction. Only compare aligned latest batches. The live schema and source profile reflect the current database state. The investigation does not reconstruct a past snapshot from a changing database.

Quality checks assume non-empty text, positive numeric measurements and unique fields ending in `_id` except batch and run IDs. Adapt these constraints for other domains. SQL reference extraction supports simple SELECT projections. Use aggregate, de-identified telemetry. Pattern masking is a secondary safeguard and cannot guarantee detection of arbitrary personal data.

## Run the investigator directly

```python
import json
from pathlib import Path
from spectator import investigate
from spectator.planner import Planner

model = Planner()
report = investigate("source.sqlite", json.loads(Path("alert.json").read_text()), planner=model)
print(report["disposition"], report["root_cause"], model.usage)
```

Every evidence ID is local to one report. Use the evidence list to resolve references from claims, timeline, impact, alternatives and trace entries. A null cause means no supported cause was published. Inspect disposition and missing information before interpreting it.
