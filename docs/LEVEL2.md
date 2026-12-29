# Spectator • Level 2 design

## 1. Investigation boundary

The lab writes disposable SQLite fixtures. A caller can instead supply an existing [telemetry database and alert](INPUT.md). Both paths enter the same run_case function. Only the lab knows which fault was injected. The investigator opens the target read-only, collects redacted evidence and builds claims, competing hypotheses, dependency impact and a timeline. A local planner can select a named diagnostic read from a bounded summary. Python validates its choice and performs independent checks. The offline path skips inference. Each report carries its own trace and usage. No model receives authority to write or approve.

## 2. Local components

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

## 3. Local viewer API v1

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

## 4. Local state, verification and limits

Eligible packages begin pending. Approve, reject and send back end in approved, rejected and sent_back respectively. Withheld cases have no transition. There is no execution state. The returned package carries case_id, revision, status, report, proposal and history. All snapshots start at revision 1. Sending back ends review of this snapshot. Export the decision and investigate again with the missing evidence for a fresh case ID. The shared dashboard supports linked revisions for handoff updates.

A local reviewer alias is self-declared. Loopback and browser origin checks limit browser access but do not authenticate local processes. Use a trusted workstation. Export before shutdown. Never paste credentials into notes. Standalone HTML is a snapshot. The local viewer stores no persistent identity and provides no repair endpoint.

Test decisions against stale inputs, competing reviewers, mismatched origins and fabricated extra fields. Verify both package exports against the displayed case and check the original database remains unchanged. For a new backend implement the [input contract](INPUT.md) on a separate sanitized snapshot. Extend evidence collection and negative controls before making a new failure class eligible. Usage, model settings and attribution are in [USAGE.md](USAGE.md).

## 5. Shared dashboard and review API v2

Vercel serves the dashboard and `api/lab.py`. GET /api/lab reports capability flags. POST accepts up to 4096 bytes of JSON and a declared role in `X-Spectator-Role`. An inbox response with `workflow: 2` enables the [shared review protocol](WORKFLOW.md).

| Operation | Role | Request fields |
| --- | --- | --- |
| Read cases or check version | Any | inbox set to new or version |
| Run lab | Engineer | scenario, one of six synthetic conditions |
| Save handoff | Engineer | handoff, up to 280 characters |
| Assign or release | Engineer | action assign, assignee or null |
| Escalate once per revision | Engineer or reviewer | action escalate, note |
| Reopen returned case | Engineer | action resubmit, updated note |
| Vote | Reviewer | decision containing revision, reviewer, action and note |

Every change to an existing case includes case_id and note_version. The Supabase adapter checks the workspace, case, status, revision and version in a conditional update. A competing write returns HTTP 409. Refresh before acting again. The database trigger guards review history. The audit export filters recorded events by action, actor and date.

**Lifecycle.** High and critical cases have a 30-minute target, medium cases two hours and others four hours. Escalation prioritizes a pending case without extending its deadline. High and critical proposals need two approvals from different reviewer labels and browser sessions. The first locks the handoff. A rejection closes review. A send-back allows the engineer to revise the handoff on the same case. Resubmission resets the deadline, assignment, escalation and approvals. All earlier events remain. Changed evidence requires a new investigation.

**Boundaries.** The lab alone receives the scenario. MiniLM selects the initial checks for six seeded cases. A new investigation tries Gemini, then MiniLM, then rules. Python verifies SQLite evidence independently. Supabase stores review data separately. The demo checks for 66 cases before starting a new one. Admin can inspect and export but cannot vote. Anyone can switch roles. A cookie distinguishes sessions without verifying people. Real deployments need authenticated membership, authorization and retention controls.

**Local dashboard.** Six packaged examples and optional Ollama runs use browser storage. Two names simulate dual review locally. Only the shared service checks separate sessions.
