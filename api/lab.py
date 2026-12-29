"""Hosted read-only investigation with optional Supabase review persistence."""
from hashlib import sha256
from http.cookies import SimpleCookie
import json
import os
import re
import secrets

from spectator.dashboard import LabHandler, investigate_lab, request_role
from spectator.hosted import HostedPlanner
from spectator.persistence import Store
from spectator.review import Conflict


def new_inbox():
    return [
        investigate_lab({"scenario": name}, planner=HostedPlanner(use_gemini=False))
        for name in ("schema", "monitor", "throttle", "quality", "unknown", "healthy")
    ]


class handler(LabHandler):
    cookie = None

    def end_headers(self):
        if self.cookie:
            self.send_header("Set-Cookie", "__Host-spectator=" + self.cookie +
                             "; Path=/; Secure; HttpOnly; SameSite=Strict; Max-Age=2592000")
        super().end_headers()

    def store(self):
        if os.getenv("SPECTATOR_SUPABASE") != "enabled":
            return None
        cookies = SimpleCookie(self.headers.get("Cookie", ""))
        raw = cookies.get("__Host-spectator")
        if not raw or not re.fullmatch("[0-9a-f]{64}", raw.value):
            self.cookie = secrets.token_hex(32)
        token = self.cookie or raw.value
        return Store(sha256(token.encode()).hexdigest())

    def process(self, payload):
        store = self.store()
        if payload == {"inbox": "new"}:
            if not store:
                return new_inbox()
            cases = store.listing()
            if not cases:
                store.add(new_inbox())
                cases = store.listing()
            return {"storage": "supabase", "cases": cases}
        if isinstance(payload, dict) and set(payload) == {"case_id", "decision"}:
            if not store or not isinstance(payload["case_id"], str):
                raise ValueError
            decision = payload["decision"]
            if not isinstance(decision, dict) or decision.get("reviewer") != "Demo reviewer":
                raise ValueError
            return store.decide(payload["case_id"], decision)
        case = investigate_lab(payload, planner=HostedPlanner())
        if store:
            if len(store.listing()) >= 66:
                raise OverflowError
            store.add([case])
        return case

    def do_GET(self):
        self.reply(200, {"supabase": os.getenv("SPECTATOR_SUPABASE") == "enabled",
                         "gemini": bool(os.getenv("GEMINI_API_KEY"))})

    def do_POST(self):
        origin = self.headers.get("Origin")
        if origin and origin != "https://" + self.headers.get("Host", ""):
            return self.reply(403, {"error": "Origin mismatch"})
        if self.headers.get_content_type() != "application/json":
            return self.reply(415, {"error": "JSON required"})
        # Role is demo context for this public synthetic workspace, not authentication.
        role = request_role(self.headers)
        if not role:
            return self.reply(403, {"error": "Role required"})
        try:
            size = int(self.headers.get("Content-Length", 0))
            if not 0 < size <= 4096:
                return self.reply(413, {"error": "Invalid size"})
            payload = json.loads(self.rfile.read(size))
            if payload == {"inbox": "new"}:
                pass
            elif isinstance(payload, dict) and set(payload) == {"scenario"}:
                if role != "engineer":
                    return self.reply(403, {"error": "Role cannot perform this action"})
            elif isinstance(payload, dict) and set(payload) == {"case_id", "decision"}:
                if role != "reviewer":
                    return self.reply(403, {"error": "Role cannot perform this action"})
            else:
                raise ValueError
            record = self.process(payload)
        except Conflict:
            return self.reply(409, {"error": "Already reviewed or expired"})
        except OverflowError:
            return self.reply(409, {"error": "Workspace is full"})
        except (ValueError, RecursionError):
            return self.reply(400, {"error": "Invalid request"})
        except Exception:
            return self.reply(503, {"error": "Lab temporarily unavailable"})
        self.reply(200, record)
