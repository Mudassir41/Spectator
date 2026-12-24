# Spectator

**Read-only incident investigation for shipment data pipelines**
IITM FedEx SMART Center Hackathon · Level 1

A monitor reports zero rows against a minimum of 20. Did the shipment transform fail, or did the monitor look in the wrong time window? Spectator checks the rows actually written, traces the job's dependencies and tests competing explanations. Every finding links to a record collected during that investigation.

[Presentation](docs/Spectator.pdf) · [Technical design](docs/Design.pdf) · [Six recorded investigations](examples/investigations.json) · [Usage declaration](docs/USAGE.md)

## Run it

From the repository root with Python 3.10+ and its standard SQLite module, run

```bash
python3 -m spectator
```

Open [the local viewer](http://127.0.0.1:8050/) after the six cases finish. Pick **Case 01** and click the schema reference, then select **Case 02**. Both alerts report zero. Only the first pipeline failed. The timeline, alternative hypotheses, tool calls and redacted records are available for each case. **Export JSON** downloads the selected case. Stop the viewer with Ctrl+C.

**For model-guided investigations**, start [Ollama](https://ollama.com/) locally and install the [Qwen2.5-VL 3B model](https://ollama.com/library/qwen2.5vl:3b) with `ollama pull qwen2.5vl:3b` before running the command. Spectator checks the local model registry at 127.0.0.1:11434. It never downloads a model automatically. If unavailable, the first case records the failure and remaining lab cases use the deterministic policy. To skip inference explicitly use `python3 -m spectator --offline`.

For a portable single-file viewer or machine-readable report, use

```bash
python3 -m spectator --html cases.html --json > cases.json
```

Choose a new HTML path each time. The page is self-contained and runs entirely in the browser. No API key or Python package installation is needed.

## Separate the operator from the investigator

The lab creates a **new disposable SQLite database** in the current directory or system temporary directory. It executes three successful batches and a fourth batch under the selected condition. SQL operations are real. Shipment rows, event times, API responses and service telemetry are synthetic. The lab is the only writer. The investigator receives the database path and a signal, with no scenario argument.

```bash
python3 -m spectator.lab --db source.sqlite --fault schema > alert.json
python3 -m spectator --db source.sqlite --alert alert.json --json
```

Omit `--json` to open the local viewer for that single investigation. Supply your own database conforming to the [input contract](docs/INPUT.md) to test a new variation. The tool refuses to overwrite an existing lab database.

| Lab input | Reported rows | Observed rows | What Spectator finds |
| --- | ---: | ---: | --- |
| schema | 0 | 0 | A deployed query references the missing weight_kg column. |
| monitor | 0 | 40 | The monitor checked a window 330 minutes ahead. |
| throttle | 4 | 4 | HTTP 429 responses limited ingestion. |
| quality | 19 | 19 | The transform rejected 21 invalid or duplicate records. |
| unknown | 3 | 3 | The drop is measurable. Missing logs leave its cause unresolved. |
| healthy | 40 | 40 | Job and monitor agree with the baseline. |

## Investigation flow

1. Resolve upstream producers and downstream consumers from the dependency graph. Compare job outcomes and time series with previous observations.
2. Send a compact summary to the local model. It selects one named follow-up read from five options. The controller validates the selection and adds independent checks according to the findings.
3. Compare expected columns, actual SQL errors, request outcomes, data quality aggregates, change scope and monitor counts. Reconcile the measured count with the job record. Preserve unresolved alternatives when evidence is absent.
4. Attach source records to claims and expose the result through JSON and a local, read-only HTML viewer. No code, infrastructure or target data changes occur.

## Verify

```bash
python3 -m unittest discover -s tests -v
```

The suite exercises fresh pipelines and a separately constructed commerce dataset with different resource names. Other checks cover an unfamiliar HTTP 503 response, missing metadata, contradictory counts, future events, invalid model selections, log injection, redaction, immutable source files and failed write attempts.

## Scope

This submission investigates the latest row-count signal on a local SQLite pipeline. Generic lineage and record checks can localize additional failures that meet the input contract. A new backend needs an adapter. A novel mechanism may remain unresolved. Confidence is an evidence grade, not a calibrated probability. The local report is a snapshot. Level 2 approval and remediation are outside this implementation.
