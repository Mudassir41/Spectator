# Spectator

**Read-only incident investigation for shipment data pipelines**
IITM FedEx SMART Center Hackathon · Levels 1 and 2

A monitor reports zero rows against a minimum of 20. Did the shipment transform fail, or did the monitor look in the wrong time window? Spectator checks the rows actually written, traces the job's dependencies and tests competing explanations. Every finding links to a record collected during that investigation.

## [Open the incident dashboard](https://spectator-ops.vercel.app)

The live dashboard uses **one public Supabase workspace**. Choose a role without a password. An engineer, reviewer and admin can open the link on different devices and see the same synthetic case, handoff and decision. Use **Switch role** to follow the workflow yourself.

**Use synthetic details only.** Anyone can select any role and read the shared records. The demo does not verify identity. Approval records advice and never changes a pipeline.

| Role | Start here | What you can do |
| --- | --- | --- |
| Engineer | Investigations | Run the lab, inspect evidence, assign or escalate a case and revise a returned handoff. |
| Reviewer | Review queue | Review by deadline and assignment. Approve, reject or send back with a reason. |
| Admin | Overview | Inspect workload, overdue cases and model usage. Filter and export audit events in read-only mode. |

### Try a handoff across browsers

1. As **Engineer**, choose **Run investigation** → **Shifted monitor window** → **Run now**. Save a handoff asking the reviewer to check the batch timestamp. Note the new INV number.
2. Open the dashboard in another browser as **Reviewer**. Find the same number in **Review queue**, inspect the evidence and record a decision with a reason. The queue and history are shared.
3. As **Admin**, open **Decision history** to inspect the same case, handoff and outcome. Open tabs check for changes every 20 seconds while visible. Choose **Refresh cases** for an immediate check. Finish any draft first.

For **two approvals**, run **Column rename** instead. Assign a reviewer, escalate to **Review lead** and send the case back for clarification. As Engineer, revise the handoff and resubmit. The case keeps its ID and evidence. Approve revision 2 as **Review lead** and **Demo reviewer** in separate browser profiles. High and critical cases require both names and both sessions. Switching roles in one browser cannot supply the second vote.

[Recorded case and eight audit events](examples/shared-revision.json) · [Single approval](examples/shared-review.json) · [Review queue](docs/queue.png) · [Admin preview](docs/admin.png) · [Review walkthrough](docs/DEMO.md) · [Shared workspace setup](docs/HOSTING.md) · [API and design](docs/LEVEL2.md)

![Spectator investigation inbox with shared lab cases](docs/dashboard.png)

| Mode | How to open | Investigation mode |
|---|---|---|
| [Hosted dashboard](https://spectator-ops.vercel.app) | Open the link | Six shared MiniLM examples are generated on first use. Choose **Run investigation** and **Run now** to request Gemini 3.5 Flash-Lite. MiniLM takes over if Gemini is unavailable. |
| Local dashboard | `python3 -m spectator.dashboard` | Recorded Qwen examples. New cases try local Ollama, with an explicit rules fallback. Use `--offline` to skip inference. |
| Local investigation viewer | `python3 -m spectator` | Six new runs with the optional model and server-side review checks. Also accepts an independent database and alert. |

The dashboard uses synthetic data. See the [live Gemini example](examples/gemini-live.json), [MiniLM inbox trace](examples/hosted-inbox.json), [provider setup](docs/HOSTING.md) and [usage declaration](docs/USAGE.md). Supabase persists the hosted workspace. The active role stays in the current tab. Prior browser-only records stay on the original device and are never uploaded. The local dashboard saves its own runs and decisions in browser storage. The separate local viewer keeps reviews in memory for one server session.

## Level 2 submission

| Deliverable | Open |
|---|---|
| Presentation and walkthrough | [Google Slides](https://docs.google.com/presentation/d/1BDJ1Xp99cTagXWlrURuOoHglY7tNs1abpWOVg18YOm0/edit?usp=sharing) · [Slides PDF](docs/Level2-Slides.pdf) · [1m 47s captioned demo](https://drive.google.com/file/d/1ChsHKNOwsWeyUCm2XfOUHypMKyF3eMSC/view) · [Live demo guide](docs/DEMO.md) |
| System design | [Three-page PDF](docs/Level2-Design.pdf) · [System design](docs/LEVEL2.md) · [Shared review API](docs/WORKFLOW.md) · [Input format](docs/INPUT.md) |
| Approval packages | [Case 01 in JSON](examples/approval/spectator-approval-01.json) · [Case 01 in text](examples/approval/spectator-approval-01.txt) · [All six pairs](examples/approval/) |
| Reasoning and investigation traces | [Recorded Gemini case](examples/shared-revision.json) · [Level 2 run](examples/level2-live.json) · [Original run used for sample packages](examples/investigations.json) |
| Usage declaration | [Versions, prompts, settings, counts and services](docs/USAGE.md) |

The video follows a fresh hosted Gemini investigation through a send-back, revision 2, two approvals and an admin export. The [downloaded package](examples/shared-revision.json) includes the evidence, competing hypotheses, diagnostic calls, proposal and review history. The six original local packages are available separately. Every review is advisory.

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
2. Send a compact summary to the configured planner. It selects one named follow-up read from five options. The controller validates the selection and adds independent checks according to the findings.
3. Compare expected columns, actual SQL errors, request outcomes, data quality aggregates, change scope and monitor counts. Reconcile the measured count with the job record. Preserve unresolved alternatives when evidence is absent.
4. Attach source records to claims and expose the result through JSON and a local, read-only HTML viewer. No code, infrastructure or target data changes occur.

## Verify

```bash
python3 -m unittest discover -s tests -v
```

The Python suite contains 58 tests. The optional [browser test](tests/roles.cjs) checks the three roles, a handoff, a blocked case link and both export formats. With Playwright and Chromium installed, start `python3 -m spectator.dashboard --offline` in a separate terminal and run `node tests/roles.cjs`. It uses a fresh browser profile. For a shared test deployment, see the [three-browser test](tests/shared.cjs) and [instructions](docs/HOSTING.md). The [extended workflow test](tests/workflow.cjs) exercises escalation, linked revisions, separate approvals and audit filtering. Both shared tests write synthetic cases and decisions.

The suite exercises fresh pipelines and a separately constructed commerce dataset with different resource names. Other checks cover an unfamiliar HTTP 503 response, missing metadata, contradictory counts, future events, invalid model selections, log injection, redaction, immutable source files and failed write attempts.

## Scope

This submission investigates the latest row-count signal on a local SQLite pipeline. Generic lineage and record checks can localize additional failures that meet the input contract. A new backend needs an adapter. A novel mechanism may remain unresolved. Confidence is an evidence grade, not a calibrated probability. The local report is a snapshot. Approval is advisory. There is no execution endpoint or automated remediation.
