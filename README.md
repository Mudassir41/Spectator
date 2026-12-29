# Spectator

**Read-only incident investigation for shipment data pipelines**
IITM FedEx SMART Center Hackathon · Levels 1 and 2

A monitor reports zero rows against a minimum of 20. Did the shipment transform fail, or did the monitor look in the wrong time window? Spectator checks the rows actually written, traces the job's dependencies and tests competing explanations. Every finding links to a record collected during that investigation.

## [Open the incident dashboard](https://spectator-ops.vercel.app)

Choose a demo role to enter. There are no usernames or passwords. Use **Switch role** to follow the same investigation through the workflow in one browser.

| Role | Start here | What you can do |
| --- | --- | --- |
| Engineer | Investigations | Search cases, inspect evidence, run the shipment lab and leave a handoff note. |
| Reviewer | Review queue | Inspect eligible proposals, approve, reject or send back with a reason, then export the decision. |
| Admin | Overview | Check workload, outcomes and model usage. Inspect investigations and decision history in read-only mode. |

Try **Engineer** → **Run investigation** → **Shifted monitor window**. Leave a note asking the reviewer to compare the batch timestamp and monitor window. Switch to **Reviewer** and open that case. After recording a decision, switch to **Admin** to verify the result. Approval never applies a change.

![Spectator investigation inbox with six lab cases](docs/dashboard.png)

| Mode | How to open | Investigation mode |
|---|---|---|
| [Hosted dashboard](https://spectator-ops.vercel.app) | Open the link | Six new MiniLM investigations per initial workspace. Choose **Run investigation** and **Run now** to request Gemini 3.5 Flash-Lite. MiniLM takes over if Gemini is unavailable. |
| Local dashboard | `python3 -m spectator.dashboard` | Recorded Qwen examples. New cases try local Ollama, with an explicit rules fallback. Use `--offline` to skip inference. |
| Local investigation viewer | `python3 -m spectator` | Six new runs with the optional model and server-side review checks. Also accepts an independent database and alert. |

The dashboard uses synthetic data. See the [live Gemini example](examples/gemini-live.json), [MiniLM inbox trace](examples/hosted-inbox.json), [provider setup](docs/HOSTING.md) and [usage declaration](docs/USAGE.md). By default, decisions and fresh cases persist in browser storage on the current device and origin. Roles are self-selected and can change at any time. The picker demonstrates permissions without verifying anyone’s identity. The active role belongs to the tab. Demo records are shared between roles in the same browser profile. Use only synthetic notes. Export before clearing site data. The separate local viewer keeps review decisions in memory for one server session. Neither interface applies changes.

## Level 2 submission

| Deliverable | Open |
|---|---|
| Presentation and walkthrough | [Google Slides](https://docs.google.com/presentation/d/1wZNOmufVYl-KEohdRPgAKXXwOi-CriTcRO8PJj081gk/edit?usp=sharing) · [Slides PDF](docs/Level2-Slides.pdf) · [66-second captioned demo](https://drive.google.com/file/d/1OXyrJLdCfHt3RGm58lRACHVkD4P5pxat/view) · [Live demo guide](docs/DEMO.md) |
| System design | [Two-page PDF](docs/Level2-Design.pdf) · [Review API](docs/LEVEL2.md) · [Input format](docs/INPUT.md) |
| Approval packages | [Case 01 in JSON](examples/approval/spectator-approval-01.json) · [Case 01 in text](examples/approval/spectator-approval-01.txt) · [All six pairs](examples/approval/) |
| Investigation traces | [Level 2 run](examples/level2-live.json) · [Original run used for sample packages](examples/investigations.json) |
| Model and tool use | [Versions, prompts, settings, counts and services](docs/USAGE.md) |

The captioned walkthrough shows a local offline session with demonstration decisions. The model-guided traces come from a separate run. In both modes the investigator only reads the target. The review service records a decision in memory and never applies the suggested change.

## Try the local investigation viewer

From a checkout with Python 3.10+ and SQLite, run **`python3 -m spectator --offline`**. No packages, API keys or model download are required for this path. Use the printed URL. For local model selection, follow the setup below.

1. Compare the first two cases. Inspect the cited records before deciding whether to change the query or the monitor.
2. Review scope, impact, risks, validation and rollback. Enter an alias and reason, then approve, reject or send back. This ends the review without applying any changes.
3. Download the approval package as JSON and readable text before closing the server. Decisions survive a page reload but expire on process exit. A standalone HTML export is for reading only.
4. Try the missing-logs case. The system should explain why it cannot recommend a repair.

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

The optional [browser test](tests/roles.cjs) checks the three roles, a handoff, a blocked case link and both export formats. With Playwright and Chromium installed, start `python3 -m spectator.dashboard --offline` in a separate terminal and run `node tests/roles.cjs`. It uses a fresh browser profile.

The suite exercises fresh pipelines and a separately constructed commerce dataset with different resource names. Other checks cover an unfamiliar HTTP 503 response, missing metadata, contradictory counts, future events, invalid model selections, log injection, redaction, immutable source files and failed write attempts.

## Scope

This submission investigates the latest row-count signal on a local SQLite pipeline. Generic lineage and record checks can localize additional failures that meet the input contract. A new backend needs an adapter. A novel mechanism may remain unresolved. Confidence is an evidence grade, not a calibrated probability. The local report is a snapshot. Approval is advisory. There is no execution endpoint or automated remediation.
