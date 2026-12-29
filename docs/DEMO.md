# Spectator walkthrough

## Dashboard demonstration

Use only synthetic notes in the [shared dashboard](https://spectator-ops.vercel.app). Anyone can read the cases and switch roles. For a quick single-browser test use **Shifted monitor window**. That proposal needs one approval. For the [recorded investigation](../examples/shared-revision.json), follow these steps with separate browser profiles.

| Video | Action | What to verify |
| --- | --- | --- |
| 0:00 | Choose **Engineer**, then **Run investigation** → **Column rename** → **Run now**. Note the new INV number. | The hosted lab creates a fresh synthetic SQL batch. Check which planner actually ran. The video shows Gemini. |
| 0:12 | Open **Review** and inspect the schema evidence. | The job received 40 inputs but wrote zero. The query still expects `weight_kg`. The renamed field could have different units. |
| 0:23 | Save a handoff asking about units. Assign **Demo reviewer** and escalate with a reason. | The case moves to **Review lead** with its original deadline. |
| 0:35 | Open a second browser as **Reviewer**. Select **Review lead**, inspect the handoff and send it back asking how to check units and row count. | The first revision ends. Use **Refresh cases** to pull changes immediately. |
| 0:46 | As **Engineer**, add a plan to confirm kilograms and validate 40 rows in isolation. Resubmit. | The same case opens at revision 2 with the evidence intact and a fresh deadline. |
| 0:57 | Approve as **Review lead**. In a different browser profile, choose **Reviewer** and approve as **Demo reviewer**. Give reasons for both votes. | The first approval leaves the proposal open. Only the second closes it. No change is executed. Two tabs sharing cookies count as one session. |
| 1:16 | Inspect the audit timeline and download the JSON. Switch to **Admin**, filter for approvals and export matching events. | Both votes and the earlier send-back appear in the event trail. Admin has read-only access. |
| 1:31 | Compare INV-002 with INV-005. | The monitor missed 40 valid rows in one case. Missing logs prevent a confident diagnosis in the other. |

For a local dashboard use `python3 -m spectator.dashboard`. Fresh runs try Ollama. Local browser storage simulates the two reviewer names without checking different browsers. For an independent database use the separate viewer below.

## Local viewer rehearsal • three minutes

Before starting, run `python3 -m unittest discover -s tests -v` and check that Ollama lists the documented model. Rehearse with a fresh server. Keep the [saved packages](../examples/approval/) available as labeled replays.

| Time | Show | Point to make |
|---|---|---|
| 0:00 | Start `python3 -m spectator`. Open the printed URL. | Real SQL executes against disposable synthetic shipments. Read the planner status aloud. If disabled or unavailable, identify the rules-only fallback. |
| 0:25 | Case 01, failed query, missing column and migration evidence | An absent field explains the zero. A new column name alone cannot prove equivalent units. |
| 0:55 | Show prerequisites, risks and rollback. Send back with the note “Confirm units with the producer”. Download both packages. | The review closes. The decision is recorded and no changes run. |
| 1:25 | Case 02, successful job and 40 measured rows | The second zero is a window error. Review only the monitor. Approve the advice and reload. |
| 1:55 | Case 05 and healthy control | The lack of logs blocks a repair even when the drop is real. A healthy case needs no action. |
| 2:20 | Open trace, impact and token counts. Show the external database command in the README. | Separate observations from predicted exposure. State that decisions expire at shutdown and show the export. |
| 2:50 | Close on the human decision | No deploy or rollback endpoint exists. A returned case needs a new investigation. |

For a surprise input, start a separate process with `python3 -m spectator --db source.sqlite --alert alert.json --port 8051` using the documented input contract. Inspect gaps rather than guessing if fields are absent. Do not run the lab generator against supplied files.
