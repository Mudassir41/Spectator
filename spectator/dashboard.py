"""Public lab: a bounded selection of synthetic inputs, never user files or SQL."""
import argparse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from spectator.__main__ import run_case
from spectator.lab import build_lab, FAULTS
from spectator.review import Reviews

# Demo role is a self-selected request context, not authentication.
DEMO_ROLES = frozenset({"engineer", "reviewer", "admin"})


def request_role(headers):
    value = headers.get("X-Spectator-Role")
    return value if value in DEMO_ROLES else None


def investigate_lab(payload, *, model=False, planner=None):
    if (not isinstance(payload, dict) or set(payload) != {"scenario"}
            or payload["scenario"] not in FAULTS):
        raise ValueError("Unknown scenario")
    with TemporaryDirectory() as temp:
        db = Path(temp) / "lab.sqlite"
        alert = build_lab(str(db), payload["scenario"])
        report = run_case(db, alert, enabled=model, planner=planner)
        return Reviews([report]).snapshot()[0]


class LabHandler(BaseHTTPRequestHandler):
    model = False

    def reply(self, status, payload):
        data = json.dumps(payload, allow_nan=False).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def process(self, payload):
        return investigate_lab(payload, model=self.model)

    def do_POST(self):
        if self.headers.get_content_type() != "application/json":
            return self.reply(415, {"error": "JSON required"})
        role = request_role(self.headers)
        if not role:
            return self.reply(403, {"error": "Role required"})
        if role != "engineer":
            return self.reply(403, {"error": "Role cannot perform this action"})
        try:
            size = int(self.headers.get("Content-Length", 0))
            if not 0 < size <= 128:
                return self.reply(413, {"error": "Invalid size"})
            record = self.process(json.loads(self.rfile.read(size)))
        except ValueError:
            return self.reply(400, {"error": "Select a supported scenario"})
        except Exception:
            return self.reply(500, {"error": "Lab unavailable"})
        self.reply(200, record)


def local_server(port, enabled):
    root = Path(__file__).resolve().parents[1] / "public"
    files = {
        "/": ("index.html", "text/html"),
        "/app.css": ("app.css", "text/css"),
        "/app.js": ("app.js", "text/javascript"),
        "/icons.svg": ("icons.svg", "image/svg+xml"),
        "/cases.json": ("cases.json", "application/json"),
        "/inter.woff2": ("inter.woff2", "font/woff2"),
    }

    class Local(LabHandler):
        model = enabled

        def allowed(self, post=False):
            host = f"127.0.0.1:{self.server.server_port}"
            return self.headers.get("Host") == host and (
                not post or self.headers.get("Origin") == "http://" + host
            )

        def do_GET(self):
            if not self.allowed():
                return self.reply(403, {"error": "Use the printed local address"})
            if self.path not in files:
                return self.reply(404, {"error": "Not found"})
            name, mime = files[self.path]
            body = (root / name).read_bytes()
            if name == "index.html":
                mode = b"local" if enabled else b"offline"
                body = body.replace(b'data-mode="hosted"', b'data-mode="' + mode + b'"')
            self.send_response(200)
            self.send_header("Content-Type", mime)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Frame-Options", "DENY")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            self.wfile.write(body)

        def do_POST(self):
            if self.path != "/api/lab":
                return self.reply(404, {"error": "Not found"})
            if not self.allowed(post=True):
                return self.reply(403, {"error": "Use the local form"})
            return super().do_POST()

    return ThreadingHTTPServer(("127.0.0.1", port), Local)


def main():
    parser = argparse.ArgumentParser(description="Run the local Spectator lab dashboard")
    parser.add_argument("--offline", action="store_true", help="Disable Ollama")
    parser.add_argument("--port", type=int, default=8051)
    args = parser.parse_args()
    with local_server(args.port, not args.offline) as http:
        print(f"Open http://127.0.0.1:{http.server_port}/", flush=True)
        try:
            http.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
