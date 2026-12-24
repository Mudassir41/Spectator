"""Command line and local report viewer. Only the lab creates target databases."""
from __future__ import annotations

import argparse
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import sqlite3
import sys
from tempfile import TemporaryDirectory
from time import perf_counter

from .engine import investigate
from .planner import Planner


def run_case(db, signal, enabled=True):
    started = perf_counter()
    planner = Planner(enabled)
    report = investigate(str(db), signal, planner=planner)
    report["usage"] = dict(planner.usage, tool_calls=len(report["trace"]),
                           elapsed_ms=round((perf_counter() - started) * 1000))
    # Do not echo the original signal, which may contain free text or secrets.
    report["signal"] = {key: signal.get(key) for key in ("observed_value", "threshold")
                        if type(signal.get(key)) in (float, int)}
    return report


def demo(enabled=True):
    from .lab import build_lab
    reports = []
    with TemporaryDirectory() as folder:
        for i, fault in enumerate(("schema", "monitor", "throttle", "quality", "unknown", "healthy")):
            db = Path(folder) / f"source-{i}.sqlite"
            signal = build_lab(str(db), fault)
            case = run_case(db, signal, enabled)
            reports.append(case)
            print(f"Case {i+1}  {case['disposition']}  {case['usage']['status']}", file=sys.stderr)
            if enabled and case["usage"]["status"] != "local model":
                enabled = False
    return reports


def render(reports):
    data = json.dumps(reports, ensure_ascii=True, allow_nan=False).replace("<", r"\u003c")
    return Path(__file__).with_name("report.html").read_text(encoding="utf-8").replace(
        "/*CASE_DATA*/[]", data
    )


def serve(page, port):
    # Serve one immutable page from memory. There is no file browser or command endpoint.
    payload = page.encode()

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            if self.path != "/":
                self.send_error(404)
                return
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

    with ThreadingHTTPServer(("127.0.0.1", port), Handler) as server:
        print(f"Spectator is ready at http://127.0.0.1:{server.server_port}/", flush=True)
        server.serve_forever()


def main():
    parser = argparse.ArgumentParser(description="Investigate a local data pipeline.")
    parser.add_argument("--db", type=Path, help="Existing SQLite telemetry database")
    parser.add_argument("--alert", type=Path, help="Signal JSON for --db")
    parser.add_argument("--offline", action="store_true", help="Use deterministic policies only")
    parser.add_argument("--port", type=int, default=8050)
    parser.add_argument("--json", action="store_true", help="Emit JSON and exit")
    parser.add_argument("--html", type=Path, help="Save a self-contained report and exit")
    args = parser.parse_args()
    if bool(args.db) != bool(args.alert):
        parser.error("Supply --db and --alert together, or omit both to run the lab.")
    if args.html and (args.html.suffix.lower() != ".html" or args.html.exists()):
        parser.error("Choose a new .html path.")
    if args.db:
        signal = json.loads(args.alert.read_text(encoding="utf-8"))
        if not isinstance(signal, dict) or not signal.get("resource"):
            parser.error("The signal must identify a resource.")
        cases = [run_case(args.db, signal, not args.offline)]
    else:
        cases = demo(not args.offline)
    if args.json:
        print(json.dumps(cases, indent=2, allow_nan=False))
    if args.html:
        with args.html.open("x", encoding="utf-8") as stream:
            stream.write(render(cases))
    if not args.html and not args.json:
        serve(render(cases), args.port)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        pass
    except (sqlite3.Error, ValueError, OSError) as error:
        sys.exit(f"Investigation stopped ({type(error).__name__}). Check the input contract and permissions.")
