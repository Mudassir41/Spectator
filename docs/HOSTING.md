# Hosting Spectator

Vercel serves public/ and api/lab.py on Python 3.12. The function bundles the MiniLM encoder and runs SQLite entirely in temporary storage. No third-party inference credential is needed for the default deployment. Each new browser workspace generates six fresh investigations. The local dashboard and archived reports remain available separately.

## Gemini

Set GEMINI_API_KEY in Vercel production using a Google AI Studio project on the free tier. Restrict the key to the Gemini API. Keep it out of source, logs and browser code. Redeploy after changing variables. A paid project can incur costs. [Pricing](https://ai.google.dev/gemini-api/docs/pricing) and [active limits](https://aistudio.google.com/rate-limit) depend on the project. Only synthetic lab observations are sent. Free tier data may be used for product improvement.

Run a new case and check report.usage.status, model, version, tools and token counts. A configured variable alone does not prove a successful request. The six-case initialization always uses the server encoder to conserve quota.

## Supabase

Apply [the migration](../supabase/migrations/202612290001_spectator.sql) to a dedicated Supabase project. Connect SUPABASE_URL and SUPABASE_SECRET_KEY or SUPABASE_SERVICE_ROLE_KEY to the production function only. Never expose a privileged key in public assets. After migration, set SPECTATOR_SUPABASE to enabled and redeploy. Without the flag the demo uses browser storage.

The service stores synthetic packages and masked decisions. A secure, HTTP-only, same-site cookie identifies an isolated workspace for 30 days. Only the server accesses the table. Browser roles have no table access. Each decision revalidates the stored report and updates a pending revision conditionally. A second decision returns a conflict. A cookie provides session isolation, not verified human identity or cross-device login. Clearing it loses access. Database rows persist independently until the operator removes them. Old browser-only votes are not uploaded.

Verify that a new session creates six cases, a vote survives reload and a separate browser cannot see that vote. Check the public configuration flags at /api/lab and test actual requests before declaring an integration live.
