"""Loopback-only HTTP interface to session-local approval packages."""
import json
import re
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from .review import Conflict


def server(reviews, port, render_page):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass  # URLs may contain user input.

        def reply(self, status, data, html=False):
            payload = (data if html else json.dumps(data, allow_nan=False)).encode()
            self.send_response(status)
            self.send_header("Content-Type", ("text/html" if html else "application/json") + "; charset=utf-8")
            self.send_header("Content-Length", str(len(payload)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("X-Frame-Options", "DENY")
            self.end_headers()
            self.wfile.write(payload)

        def do_GET(self):
            self.route(False)

        def do_POST(self):
            self.route(True)

        def route(self, post):
            host = f"127.0.0.1:{self.server.server_port}"
            if self.headers.get("Host") != host:
                return self.reply(403, {"error": "Use the printed local URL."})
            if self.path == "/" and not post:
                return self.reply(200, render_page(reviews.snapshot()), True)
            match = re.fullmatch(r"/api/reviews/([0-9a-f]{32})", self.path)
            if not match:
                return self.reply(404, {"error": "Unknown route."})
            key = match[1]
            try:
                if not post:
                    return self.reply(200, reviews.get(key))
                if (self.headers.get("Origin") != "http://" + host
                        or self.headers.get("X-Spectator") != "review"
                        or self.headers.get_content_type() != "application/json"):
                    return self.reply(403, {"error": "Use the local review form."})
                size = int(self.headers.get("Content-Length", "0"))
                if not 0 < size <= 8192 or "Transfer-Encoding" in self.headers:
                    return self.reply(413, {"error": "Invalid request size."})
                data = json.loads(self.rfile.read(size).decode())
                self.reply(200, reviews.decide(key, data))
            except KeyError:
                self.reply(404, {"error": "Unknown session or case. Reload the page."})
            except Conflict:
                self.reply(409, {"error": "Review unavailable or outdated. Refresh the case."})
            except (ValueError, RecursionError):
                self.reply(400, {"error": "Check the decision, reviewer alias and note."})

    return ThreadingHTTPServer(("127.0.0.1", port), Handler)
