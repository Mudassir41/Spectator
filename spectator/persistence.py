"""Optional server-only Supabase storage for the shared synthetic demo."""
from datetime import datetime, timezone
import json
import os
import re
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from uuid import NAMESPACE_URL, uuid5

from .engine import _sanitize_text
from .review import Conflict, Reviews


class Store:
    def __init__(self, workspace):
        self.workspace = workspace
        url = os.environ.get("SUPABASE_URL", "").rstrip("/")
        if not re.fullmatch(r"https://[a-z0-9-]+\.supabase\.co", url):
            raise ValueError("Missing Supabase URL")
        self.url = url + "/rest/v1/spectator_lab"
        self.secret = os.getenv("SUPABASE_SECRET_KEY") or os.environ["SUPABASE_SERVICE_ROLE_KEY"]

    def call(self, method, query=None, data=None):
        headers = {"apikey": self.secret, "Content-Type": "application/json",
                   "Prefer": "return=representation" if method == "PATCH" else "return=minimal"}
        if method == "POST":
            headers["Prefer"] += ",resolution=ignore-duplicates"
        if not self.secret.startswith("sb_secret_"):
            headers["Authorization"] = "Bearer " + self.secret
        if method != "POST":
            query = dict(query or {}, workspace="eq." + self.workspace)
        req = Request(self.url + "?" + urlencode(query or {}), method=method, headers=headers,
                      data=json.dumps(data).encode() if data is not None else None)
        with urlopen(req, timeout=6) as response:
            return json.loads(response.read() or b"[]")

    def seed(self, cases):
        # Concurrent first visitors must create only one set of six cases.
        self.add([dict(case, case_id=uuid5(NAMESPACE_URL, f"spectator/{self.workspace}/{i}").hex)
                  for i, case in enumerate(cases)])

    def add(self, cases):
        self.call("POST", data=[{
            "workspace": self.workspace, "case_id": c["case_id"], "package": c,
            "revision": c["revision"], "status": c["status"]
        } for c in cases])

    def latest(self):
        rows = self.call("GET", {"select": "change_id", "order": "change_id.desc", "limit": "1"})
        return rows[0]["change_id"] if rows else 0

    def listing(self):
        rows = self.call("GET", {"select": "package,status,decision,created_at,handoff,note_version,change_id",
                                 "order": "ordinal.asc", "limit": "66"})
        return [dict(row["package"], status=row["status"], created=row["created_at"],
                     handoff=row["handoff"], note_version=row["note_version"], change_id=row["change_id"],
                     history=[row["decision"]] if row["decision"] else []) for row in rows]

    @staticmethod
    def pending(case_id, version):
        if (not isinstance(case_id, str) or not re.fullmatch("[0-9a-f]{32}", case_id)
                or type(version) is not int or not 0 <= version < 2**31 - 1):
            raise ValueError
        return {"case_id": "eq." + case_id, "status": "eq.pending", "revision": "eq.1",
                "note_version": f"eq.{version}"}

    def handoff(self, case_id, text, version):
        selector = self.pending(case_id, version)
        if not isinstance(text, str) or not text.strip() or len(text) > 280:
            raise ValueError
        note = {"text": _sanitize_text(text), "time": datetime.now(timezone.utc).isoformat()}
        if not note["text"]:
            raise ValueError
        changed = self.call("PATCH", dict(selector, select="case_id"),
                            {"handoff": note, "note_version": version + 1})
        if len(changed) != 1:
            raise Conflict
        return note

    def decide(self, case_id, decision, version=0):
        selector = self.pending(case_id, version)
        rows = self.call("GET", dict(selector, select="package"))
        if not rows:
            raise Conflict
        # Revalidate the stored report. Never accept a proposal from the browser.
        reviews = Reviews([rows[0]["package"]["report"]])
        voted = reviews.decide(reviews.snapshot()[0]["case_id"], decision)
        event = dict(voted["history"][0], status=voted["status"])
        changed = self.call("PATCH", dict(selector, select="case_id"),
                            {"status": voted["status"], "decision": event})
        if len(changed) != 1:
            raise Conflict
        return event
