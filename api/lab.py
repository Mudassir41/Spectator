"""Hosted read-only investigation with optional Supabase review persistence."""
import json
import os
import re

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
    def store(self):
        if os.getenv("SPECTATOR_SUPABASE") != "enabled":
            return None
        # Only new demo data is shared. Never expose older per-browser sessions.
        return Store("spectator-public-v1")

    def process(self, payload):
        store = self.store()
        if payload == {"inbox": "version"}:
            if not store:
                raise ValueError
            return {"version": store.latest()}
        if payload == {"inbox": "new"}:
            if not store:
                return new_inbox()
            cases = store.listing()
            if not cases:
                store.seed(new_inbox())
                cases = store.listing()
            return {"storage": "supabase", "cases": cases}
        if "case_id" in payload:
            if not store or not isinstance(payload["case_id"], str):
                raise ValueError
            version = payload["note_version"]
            if "handoff" in payload:
                return store.handoff(payload["case_id"], payload["handoff"], version)
            decision = payload["decision"]
            if not isinstance(decision, dict) or decision.get("reviewer") != "Demo reviewer":
                raise ValueError
            return store.decide(payload["case_id"], decision, version)
        if store:
            current = store.listing()
            if not current:
                store.seed(new_inbox())
            elif len(current) >= 66:
                raise OverflowError
        case = investigate_lab(payload, planner=HostedPlanner())
        if store:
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
            if payload in ({"inbox": "new"}, {"inbox": "version"}):
                pass
            elif isinstance(payload, dict) and set(payload) == {"scenario"}:
                if role != "engineer":
                    return self.reply(403, {"error": "Role cannot perform this action"})
            elif isinstance(payload, dict) and set(payload) == {"case_id", "handoff", "note_version"}:
                if role != "engineer":
                    return self.reply(403, {"error": "Role cannot perform this action"})
            elif isinstance(payload, dict) and set(payload) == {"case_id", "decision", "note_version"}:
                if role != "reviewer":
                    return self.reply(403, {"error": "Role cannot perform this action"})
            else:
                raise ValueError
            record = self.process(payload)
        except Conflict:
            return self.reply(409, {"error": "Case changed or already reviewed"})
        except OverflowError:
            return self.reply(409, {"error": "Workspace is full"})
        except (ValueError, RecursionError):
            return self.reply(400, {"error": "Invalid request"})
        except Exception:
            return self.reply(503, {"error": "Lab temporarily unavailable"})
        self.reply(200, record)
