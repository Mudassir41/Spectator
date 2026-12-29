# Hosting Spectator

Vercel serves public/ and api/lab.py on Python 3.12. The function bundles the MiniLM encoder and runs SQLite entirely in temporary storage. No third-party inference credential is needed for the default deployment. The shared workspace generates six investigations once. The local dashboard and archived reports remain available separately.

## Demo roles

The role picker models an engineer, a reviewer and an oversight admin in one synthetic workspace. It uses session storage for the current tab. Switching roles preserves cases and decisions. On the hosted site, saved handoffs and votes are visible across browsers. An exported package may include both the note and decision. Use synthetic information only.

Dashboard POST requests declare `X-Spectator-Role` as `engineer`, `reviewer` or `admin`. The server checks the requested action against the declared role. Every visitor can choose a different role. This provides no identity verification or confidentiality. All roles share the underlying synthetic data. Before using real data, implement authenticated membership and enforce permissions and data access on the server.

## Gemini

Set GEMINI_API_KEY in Vercel production using a Google AI Studio project on the free tier. Restrict the key to the Gemini API. Keep it out of source, logs and browser code. Redeploy after changing variables. A paid project can incur costs. [Pricing](https://ai.google.dev/gemini-api/docs/pricing) and [active limits](https://aistudio.google.com/rate-limit) depend on the project. Only synthetic lab observations are sent. Free tier data may be used for product improvement.

Run a new case and check report.usage.status, model, version, tools and token counts. A configured variable alone does not prove a successful request. The six-case initialization always uses the server encoder to conserve quota.

## Supabase

1. Use a dedicated Supabase project. Apply [the base table](../supabase/migrations/202612290001_spectator.sql), [handoff and refresh migration](../supabase/migrations/202612290002_shared.sql) and [review event migration](../supabase/migrations/202612290003_review_events.sql) in that order.
2. Connect `SUPABASE_URL` and `SUPABASE_SECRET_KEY` or `SUPABASE_SERVICE_ROLE_KEY` to the Vercel production function. Keep credentials out of public assets and source control. Browser roles have no direct table access.
3. Set `SPECTATOR_SUPABASE=enabled` and redeploy. Check [the runtime flags](https://spectator-ops.vercel.app/api/lab) and verify a real handoff. Without the flag, this dashboard uses browser storage. The CLI viewer remains separate.
4. Use separate projects for staging and production. Deployments targeting the same database share the same public workspace.

The [API](../api/lab.py) selects a fixed workspace on the server. Only synthetic data belongs here. All demo visitors can read shared records. Anyone can select Reviewer and record a decision on a pending case. Roles do not identify a person. No older private sessions or local records are imported. Clearing a browser does not erase shared records.

The [adapter](../spectator/persistence.py) uses deterministic seed IDs with duplicate inserts ignored. The demo currently checks a 66-case limit before starting another investigation. Stored cases remain until an operator removes them. Handoffs can be edited while pending until the first approval. Every mutation advances the note version. Each review requires the version displayed to the reviewer. A stale write returns HTTP 409. Refresh and inspect the latest version before deciding again.

The [shared review protocol](WORKFLOW.md) uses a Secure, HttpOnly, SameSite=Strict cookie with a 24-hour lifetime. The first approval on a high or critical case stores a hash of that session. A different browser session and reviewer label must provide the second approval. A fresh profile can be opened by the same person, so this is only a demonstration. The service requires HTTPS for the cookie.

Visible tabs check the change cursor every 20 seconds and on returning to the tab. A changed cursor triggers a full inbox read. Drafts, open dialogs and active inputs defer automatic refresh. **Refresh cases** in the navigation checks on demand.

## Verify cross-browser behavior

For the manual path follow the [dashboard demonstration](DEMO.md#dashboard-demonstration). For an automated test install Playwright with Chromium and run the following against a dedicated test deployment. The test intentionally creates a public synthetic investigation, saves a handoff and records one approval. Replace the URL with your own deployment.

```bash
node tests/shared.cjs https://your-test-deployment.example/ --write-demo
```

Three independent Chromium processes act as engineer, reviewer and admin. The test compares the case ID, exported handoff, decision and history count after reload. It also verifies that the original engineer receives the decision automatically.

The second test exercises assignment, escalation, a returned proposal, linked resubmission, both approvals, same-session refusal and audit export. It writes another synthetic case. Use separate browser contexts with cookies enabled.

```bash
node tests/workflow.cjs https://your-test-deployment.example/ --write-demo
```
