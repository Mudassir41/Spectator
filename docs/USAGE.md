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
