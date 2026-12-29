# Runtime usage declaration

The submitted [six-case run](../examples/investigations.json) used Python 3.14.4, SQLite via the Python standard library and a local Ollama 0.19.0 service. The local model is Qwen2.5-VL 3B, Ollama tag `qwen2.5vl:3b`, digest `fb90415cde1ef08aa669ae74b082d49b158729b6db1ab183c941417d507e71a1`. No cloud inference, external API, paid service or vector database was used during the recorded investigations. The lab simulates upstream HTTP outcomes. The model weights are not redistributed.

| Case | First model-selected check | Input tokens | Output tokens | Diagnostic calls | Elapsed ms |
| --- | --- | ---: | ---: | ---: | ---: |
| 01 | Schema and query | 144 | 3 | 8 | 1,562 |
| 02 | Monitor check | 149 | 3 | 6 | 1,609 |
| 03 | Logs | 146 | 3 | 7 | 1,458 |
| 04 | Data quality | 147 | 3 | 8 | 1,475 |
| 05 | Logs | 145 | 3 | 8 | 1,398 |
| 06 | Monitor check | 149 | 3 | 5 | 1,545 |
| **Total** | **6 inference requests** | **880** | **18** | **42** | **9,047** |

Counts cover the recorded run only. A diagnostic call is one named tool invocation in the trace and may involve multiple SQL statements. Each inference request also used a local model availability lookup. The inference server supplied token counts. Median investigation time was 1.51 s on the test laptop with the model warm. Timing excludes fixture creation and HTML rendering. These six synthetic cases are functional demonstrations, not estimates of real-world accuracy.

## Configuration

The [planner module](../spectator/planner.py) contains the complete system prompt, observation transformation, action mapping and constrained JSON response schema. Inputs include aggregate counts, job state and upstream status. Only one allowlisted action code can be accepted. The controller owns verification and report synthesis.

- Seed 41, temperature 0, context 2,048, batch 64, maximum generated tokens 140, CPU inference.
- The environment variable `SPECTATOR_MODEL` can point to a different installed local tag. Each run records the resolved digest when available.
- Lab inputs use a fixed UTC clock and deterministic row generation. No random fault selection.
- Offline execution uses zero model requests. A failed inference may have unknown token counts, represented by null.

## Attribution

[Python](https://www.python.org/) and [SQLite](https://sqlite.org/) provide the runtime. [Ollama](https://github.com/ollama/ollama) serves the optional local model. [Qwen2.5-VL](https://github.com/QwenLM/Qwen2.5-VL) is from the Qwen team. The respective licenses, including the [model license](https://huggingface.co/Qwen/Qwen2.5-VL-3B-Instruct/blob/main/LICENSE), govern those separate components.

## Level 2 package provenance

The [sample approval packages](../examples/approval/) replay the six investigations above through the local recommendation policy. The replay made zero additional model requests and zero additional diagnostic reads. The usage values inside each report describe the original investigation. Package IDs are generated for the session. No human votes were fabricated. The first four proposals await review and the final two are withheld. Exporting and recording a review require no external service. Live runs report their own counts.

A [fresh Level 2 verification run](../examples/level2-live.json) on 29 December also used the local model for all six cases. It recorded 6 requests, 880 input tokens, 18 output tokens and 42 diagnostic checks. Treat these as a separate run. The review stage yielded four pending proposals and two withheld cases.

## Hosted and local dashboard

[Vercel](https://spectator-ops.vercel.app) initializes a shared Supabase inbox with six synthetic SQL investigations on first use. The same six cases are reused across browsers. The [hosted verification response](../examples/hosted-inbox.json) recorded six live MiniLM tool selections, 32 query tokens, zero generated tokens and 42 diagnostic reads. At cold start five tool descriptions are also embedded once per encoder instance. The query token total excludes that setup. The hosted dashboard retains the resulting cases across reloads.

The [hosted planner](../spectator/hosted.py) uses [all-MiniLM-L6-v2](https://huggingface.co/sentence-transformers/all-MiniLM-L6-v2/tree/1110a243fdf4706b3f48f1d95db1a4f5529b4d41) under Apache 2.0. The quantized ONNX model and tokenizer are included with attribution. Tool descriptions and a normalized symptom phrase are embedded using mean pooling and unit normalization. Cosine similarity chooses an allowed diagnostic tool. Scores rank tool suitability, not causal confidence. No generation or sampling seed applies. See [dependencies](../requirements.txt) for pinned versions.

When configured, one manual lab run first requests gemini-3.5-flash-lite from Google with the system prompt in planner.py, synthetic numbers and fixed telemetry phrases. No raw logs, credentials or reviewer notes go to Gemini. Output is constrained to one tool code with a 128-token limit and minimal thinking. No seed is set. Invalid or unavailable responses use MiniLM. The UI identifies which model actually selected the tool. No Gemini requests are included in the verified MiniLM batch. If both providers fail, diagnostic rules remain available. [Provider configuration](HOSTING.md) describes Supabase storage for cases, handoffs and decisions. Browser refreshes query stored results without invoking inference.

On 29 December 2026, a [manual schema investigation](../examples/gemini-live.json) on the public deployment used one Gemini 3.5 Flash-Lite request with 128 input tokens, 11 output tokens and zero thinking tokens. Gemini selected `inspect_schema_query`. Spectator ran eight diagnostic checks in total and verified that the query referenced a missing `weight_kg` column. The proposal awaited human review. The reported investigation time was 657 ms. This separate run is excluded from the six-case totals above.

The local dashboard can use Ollama for new runs. A fresh run labeled rules only had no successful model selection. The recorded totals above apply only to the linked investigations. The UI uses [Lucide 1.8.0 icons](../public/lucide-LICENSE.txt) and [Inter from Fontsource 6.0.1](../public/inter-LICENSE.txt), served locally.

### Cross-browser verification

The [stored example](../examples/shared-review.json) comes from a separate three-browser test of the public dashboard on 29 December 2026. The engineer ran a new monitor case. Gemini 3.5 Flash-Lite selected `inspect_monitor_check` in one request with 129 input tokens and 6 output tokens. Spectator ran 6 diagnostic checks. The example records a synthetic handoff and a demonstration approval. A second browser saved the approval and a third reloaded and exported it. The engineer saw the update automatically. No change was executed. This run is separate from the earlier token and timing totals.

### Final walkthrough

The [recorded case INV-008](../examples/shared-revision.json) is a separate live run on 29 December 2026. A single Gemini 3.5 Flash-Lite request used 128 input tokens, 11 output tokens and zero thinking tokens. Gemini chose `inspect_schema_query`. Eight checks ran in a 432 ms investigation, excluding browser navigation and review time. The exported `report.usage` records these counts and `trace` links each check to its evidence.

The captioned recording follows scripted browser interactions with the deployed dashboard and synthetic data. The demonstration roles returned revision 1 and approved revision 2 in two separate browser sessions. See the eight entries in `flow.events`. The revision changed only the handoff. No second inference ran and no pipeline change was applied. The presentation shows a separate test workspace, so its case number and timestamps differ.
