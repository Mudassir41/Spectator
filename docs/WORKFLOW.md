# Shared review protocol

All requests use the existing JSON POST `/api/lab` with `X-Spectator-Role` set to engineer, reviewer or admin. A new capability `workflow: 2` in the shared inbox response enables these features. The server is authoritative for time, stage, eligibility, reviewer assignment and case content. No request can apply a fix.

## Case fields

Keep existing fields, including `history` containing only the current closed decision or an empty list. `status` is pending, sent_back, approved, rejected or withheld. `note_version` now increments on every mutation. Each case includes a `flow` object with these keys.

| Field | Meaning |
| --- | --- |
| assignee | "Demo reviewer", "Review lead" or null. A reviewer can decide if unassigned or assigned to that reviewer. |
| escalated | Boolean for a manual escalation in this revision |
| due_at | ISO UTC deadline for pending cases, otherwise null |
| approvals | Array of reviewer names who approved the current revision |
| required | 2 for high or critical severity, 1 otherwise |
| needs_other_browser | True when this browser already gave the first approval on an open high severity revision |
| events | Ordered array of {action,actor,revision,time,note,status}. Time is UTC ISO. Actions are created, handoff, assign, escalate, approve, send_back, reject, resubmit. First approval has status pending. |

Deadlines are demo targets measured from creation or resubmission. High and critical have 30 minutes, medium 120 minutes and others 240 minutes. Only open cases can be overdue. Escalation is manual. It prioritizes the case and assigns Review lead unless that reviewer has already approved, in which case the other reviewer is assigned. Escalation does not change the deadline.

## Mutations

| Role | Payload |
| --- | --- |
| Engineer | Existing handoff body. Handoff edits stop after the first approval. |
| Engineer | `{"case_id":"…","note_version":0,"action":"assign","assignee":"Demo reviewer"}` or "Review lead" or null to unassign. Only pending, before first approval. |
| Engineer or reviewer | `{"case_id":"…","note_version":0,"action":"escalate","note":"reason"}` once per pending revision. |
| Engineer | `{"case_id":"…","note_version":0,"action":"resubmit","note":"updated handoff"}` only from sent_back. |
| Reviewer | Existing decision body with current revision and reviewer selected from "Demo reviewer" or "Review lead". |

Use nonblank synthetic notes up to 280 characters for handoff, escalation and resubmission, 500 for decisions. On success reload the inbox. A stale version, closed case, duplicate action or assignment conflict returns 409. Refresh on conflict. Invalid values return 400. Role violations return 403. Admin only reads and exports.

High severity requires two distinct demo reviewer names and two different browser sessions on the shared deployment. First approval leaves the case pending and assigns the other reviewer. A rejection or send back closes that revision immediately. Resubmission increments the revision on the same case, records the updated handoff, restarts the clock, clears assignment, prior approvals and escalation for the new revision, and preserves all events. The diagnostic report and proposed repair stay immutable. This workflow revises review context, never evidence or the pipeline. A new investigation is required for changed source data.

Demo roles are self-selected. A browser cookie distinguishes sessions, not real people. The audit trail is a history of recorded demo actions, not verified identities.
