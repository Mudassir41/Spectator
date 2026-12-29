# Spectator • Level 2 design

## 1. Investigation boundary

The lab writes disposable SQLite fixtures. A caller can instead supply an existing [telemetry database and alert](INPUT.md). Both paths enter the same run_case function. Only the lab knows which fault was injected. The investigator opens the target read-only, collects redacted evidence and builds claims, competing hypotheses, dependency impact and a timeline. A local planner can select a named diagnostic read from a bounded summary. Python validates its choice and performs independent checks. The offline path skips inference. Each report carries its own trace and usage. No model receives authority to write or approve.

## 2. Code and ownership

| File | Responsibility | Dependency boundary |
|---|---|---|
| spectator/lab.py | Generate prior batches, current run and signal | Disposable database only |
| spectator/engine.py | Resolve lineage, test hypotheses, assign confidence and evidence IDs | Read-only SQLite |
| spectator/planner.py | Select an allowed check | Optional local Ollama |
| spectator/contracts.py | Proposal, Decision and Package types | Python standard library |
| spectator/recommend.py | Convert supported findings to conditional advice | Report only |
| spectator/review.py | Own immutable inputs and serialize decisions | Process memory, UTC clock |
| spectator/api.py | Enforce local origin, input limits, shape and route | Loopback only |
| spectator/__main__.py | Run cases, render snapshots, start viewer | Composition root |
| spectator/report.html | Inspect evidence, review, download | Local browser |

A proposal must identify a change, its scope, expected impact and risks, prerequisites, validation, rollback trigger and steps. Evidence IDs resolve inside the same report. A weak or unknown mechanism should lead to a request for more information. A monitoring false alarm may justify a monitor correction even when the underlying batch succeeded. Observed failures and potential effects on dependent systems are distinct. The recommendation layer does not consume lab fault labels or perform remediation.

## 3. Review API v1

Start with `python3 -m spectator --offline`. Use the printed 127.0.0.1 address. GET / embeds current snapshots. The random case_id identifies exactly one investigation in this server process. GET /api/reviews/{case_id} returns the current Package. POST to that same URL with application/json, same Origin and X-Spectator header set to review. The browser sets Origin. Maximum body 8192 bytes.

```json
{"revision":1,"action":"send_back","reviewer":"ops-7","note":"Confirm the renamed field uses the same unit."}
```

Action accepts approve, reject or send_back. Provide a nonblank alias up to 64 characters and a nonblank explanation up to 500. Extra fields are invalid. No client-supplied evidence, proposal, time or status is accepted. The server checks pending state and revision inside one lock. It appends the masked decision with UTC time and returns the full updated Package. The revision identifies the proposal, so recording a vote does not increment it.

| HTTP | Meaning | Client behavior |
|---|---|---|
| 200 | Snapshot or recorded review | Replace the displayed package |
| 400 / 413 | Invalid payload / size | Correct the form |
| 403 | Host, Origin, media type or header invalid | Reopen the printed local address |
| 404 | Unknown route or expired case | Reload current session |
| 409 | Withheld, stale or already reviewed | Fetch latest state, never retry automatically |

## 4. State, verification and limits

Eligible packages begin pending. Approve, reject and send back end in approved, rejected and sent_back respectively. Withheld cases have no transition. There is no execution state. The returned package carries case_id, revision, status, report, proposal and history. All snapshots start at revision 1. Sending back ends review of this snapshot. Export the decision and investigate again with the missing evidence for a fresh case ID. Linked multi-revision tracking is future work.

A local reviewer alias is self-declared. Loopback and browser origin checks limit browser access but do not authenticate local processes. Use a trusted workstation. Export before shutdown. Never paste credentials into notes. Standalone HTML is a snapshot. This design deliberately excludes shared hosting, persistent identity and automatic repair.

Test decisions against stale inputs, competing reviewers, mismatched origins and fabricated extra fields. Verify both package exports against the displayed case and check the original database remains unchanged. For a new backend implement the [input contract](INPUT.md) on a separate sanitized snapshot. Extend evidence collection and negative controls before making a new failure class eligible. Usage, model settings and attribution are in [USAGE.md](USAGE.md).

## Dashboard deployment

The public dashboard is a separate synthetic demonstration surface. Vercel serves only the public assets and the bounded POST /api/lab function in api/lab.py. The API accepts an inbox initialization or a single allowed scenario. Optional Supabase mode also accepts a bounded decision for a case in that session. Only the lab receives the scenario. It creates, closes and removes a disposable SQLite database per request. The investigator receives a path and alert. The response is a review package. Hosted runs select a diagnostic tool with MiniLM or, for individual requests when configured, Gemini. The controller validates the tool and checks the evidence independently. Running python3 -m spectator.dashboard locally offers the same UI with optional Ollama inference.

The local dashboard uses six original packages compacted into public/cases.json and checked against the submission in tests/test_dashboard.py. By default, browser storage isolates new runs and votes by browser profile and origin. Dashboard review is an interactive simulation, separate from the local review API above. Decisions have no authenticated identity, cannot be shared across devices and can be cleared. For shared production use, require authenticated roles and server-side authorization with durable revision checks.
