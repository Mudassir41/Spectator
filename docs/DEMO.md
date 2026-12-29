# Live demonstration • three minutes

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

## Dashboard demonstration

Use synthetic notes only. The hosted demo shares cases, handoffs and decisions with all visitors. For a single-device walkthrough use **Switch role** between steps.

1. Visit [Spectator](https://spectator-ops.vercel.app) and choose **Engineer**. Search for INV-001, open the dependency path and click an evidence ID. Contrast the observed output with INV-002.
2. Select **Run investigation**, choose **API rate limit**, then **Run now**. The hosted function runs a fresh SQL lab. Open AI tool selection to see the model and first read. The initial workspace uses MiniLM. A new run may use Gemini if configured. Report the actual model shown. Use **Tool calls** to inspect its checks.
3. Open **Review** and add a handoff note asking the reviewer to check the upstream responses. All eligible proposals already appear in the review queue. A note adds context.
4. Note the new case number. In a second browser open the dashboard as **Reviewer**. Use **Refresh cases** if the queue was open already. Open the same case, compare the handoff with the cited evidence and read validation and rollback. Enter a reason and approve, reject or send back. Export JSON or text. No operation runs after approval.
5. Open a third session as **Admin**. Show the outcome and model usage, then find the case in **Decision history**. Open the investigations list and compare the two withheld cases. Explain why the admin cannot vote.
6. To demonstrate fresh local inference in this dashboard, run `python3 -m spectator.dashboard` with Ollama and the documented model installed. Inspect the planner field on the new case before describing the result. Use the separate original viewer for independent database input.
