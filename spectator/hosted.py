"""Select one read for synthetic lab data, with live on-server inference as backup."""
from functools import lru_cache
import json
import os
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from .planner import ACTIONS, SYSTEM

GEMINI = "gemini-3.5-flash-lite"
ENCODER = "sentence-transformers/all-MiniLM-L6-v2"
REVISION = "1110a243fdf4706b3f48f1d95db1a4f5529b4d41"
DESCRIPTIONS = {
    "A": "SQL query failure. Inspect the database schema, table columns and deployed query.",
    "B": "Missing records from upstream or HTTP errors. Read API request logs and source delivery errors.",
    "C": "Recent release, deployment or configuration change. Inspect change history.",
    "D": "Rejected rows and invalid records. Check duplicates, missing fields and data quality.",
    "E": "Successful execution and healthy output. Check the monitor reading, time window and alert.",
}
OPTIONS = {
    "maxOutputTokens": 128,
    "thinkingConfig": {"thinkingLevel": "MINIMAL"},
    "responseMimeType": "application/json",
    "responseSchema": {
        "type": "OBJECT",
        "properties": {"action": {"type": "STRING", "enum": list(ACTIONS)}},
        "required": ["action"],
    },
}


def telemetry(summary):
    """Only send fixed phrases and numeric observations. No raw strings, logs or user input."""
    signals = []
    if summary.get("error_type"):
        signals.append("SQL execution failed")
    for upstream in summary.get("upstream", []):
        status = upstream.get("http_status")
        if type(status) is int and status >= 400:
            signals.append(f"Upstream HTTP error {status}")
    rejected = summary.get("rows_rejected")
    if type(rejected) is int and rejected > 0:
        signals.append(f"{rejected} rejected rows")
    if not signals:
        if summary.get("latest_run_status") == "succeeded":
            signals.append("Successful job output")
        else:
            signals.append("Missing upstream input")
    for field in ("rows_in", "rows_out"):
        if type(summary.get(field)) is int:
            signals.append(f"{field}: {summary[field]}")
    baseline = summary.get("metric_deltas", {}).get("row_count", {}).get("before")
    if type(baseline) in (int, float):
        signals.append(f"prior average: {baseline}")
    return ". ".join(signals)


def gemini(signal, key):
    body = {
        "systemInstruction": {"parts": [{"text": SYSTEM}]},
        "contents": [{"role": "user", "parts": [{"text": signal}]}],
        "generationConfig": OPTIONS,
    }
    req = Request(
        f"https://generativelanguage.googleapis.com/v1beta/models/{GEMINI}:generateContent",
        data=json.dumps(body).encode(),
        headers={"Content-Type": "application/json", "x-goog-api-key": key},
    )
    with urlopen(req, timeout=8) as stream:
        result = json.loads(stream.read(65536))
    meta = result.get("usageMetadata", {})
    candidate = result["candidates"][0]
    if candidate.get("finishReason") != "STOP":
        raise ValueError("Incomplete response")
    answer = json.loads(candidate["content"]["parts"][-1]["text"])
    if set(answer) != {"action"} or answer["action"] not in ACTIONS:
        raise ValueError("Invalid tool")
    return answer["action"], {
        "model": GEMINI, "version": result.get("modelVersion", GEMINI),
        "input_tokens": meta.get("promptTokenCount"),
        "output_tokens": meta.get("candidatesTokenCount"),
        "thinking_tokens": meta.get("thoughtsTokenCount", 0),
        "total_tokens": meta.get("totalTokenCount"), "max_output": OPTIONS["maxOutputTokens"],
    }


@lru_cache(maxsize=1)
def load_encoder():
    import numpy as np
    import onnxruntime as ort
    from tokenizers import Tokenizer

    folder = Path(__file__).with_name("encoder")
    tokenizer = Tokenizer.from_file(str(folder / "tokenizer.json"))
    tokenizer.no_padding()
    tokenizer.enable_truncation(max_length=128)
    opts = ort.SessionOptions()
    opts.intra_op_num_threads = 1
    opts.inter_op_num_threads = 1
    model = ort.InferenceSession(str(folder / "encoder.onnx"), opts, providers=["CPUExecutionProvider"])

    def embed(text):
        ids = np.array([tokenizer.encode(text).ids], dtype=np.int64)
        data = {"input_ids": ids, "attention_mask": np.ones_like(ids), "token_type_ids": np.zeros_like(ids)}
        vector = model.run(None, data)[0][0].mean(axis=0)
        return vector / np.linalg.norm(vector), ids.size

    return embed, {k: embed(text)[0] for k, text in DESCRIPTIONS.items()}


def semantic_choice(signal):
    embed, prototypes = load_encoder()
    query, tokens = embed(signal.split(". rows_in:", 1)[0])
    scores = {k: round(float(vector @ query), 5) for k, vector in prototypes.items()}
    code = max(scores, key=scores.get)
    return code, {
        "model": ENCODER, "version": REVISION, "input_tokens": tokens, "output_tokens": 0,
        "similarities": {ACTIONS[k]: v for k, v in scores.items()},
    }


class HostedPlanner:
    def __init__(self, *, use_gemini=True):
        self.use_gemini = use_gemini
        self.usage = dict(status="rules only", requests=0, model=None,
                          input_tokens=0, output_tokens=0, tools=[])

    def __call__(self, summary, tools):
        signal = telemetry(summary)
        key = os.environ.get("GEMINI_API_KEY") if self.use_gemini else None
        self.usage["observation"] = signal
        status = "Gemini"
        code = None
        if key:
            self.usage.update(requests=1, gemini_attempted=True)
            try:
                code, metadata = gemini(signal, key)
            except HTTPError as err:
                self.usage["fallback"] = f"Gemini HTTP {err.code}"
            except (OSError, ValueError, TypeError, IndexError, KeyError, AttributeError):
                self.usage["fallback"] = "Gemini unavailable or invalid"
        elif self.use_gemini:
            self.usage["fallback"] = "Gemini key not configured"
        if code is None:
            status = "MiniLM"
            self.usage["requests"] += 1
            try:
                code, metadata = semantic_choice(signal)
            except Exception:
                self.usage["encoder_unavailable"] = True
                return []
        if ACTIONS.get(code) not in tools:
            return []
        self.usage.update(metadata, status=status, tools=[ACTIONS[code]])
        return self.usage["tools"]
