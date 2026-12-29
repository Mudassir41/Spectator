"""Optional server-only Supabase storage for isolated synthetic workspaces."""
import json
import os
import re
from urllib.parse import urlencode
from urllib.request import Request, urlopen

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
        if not self.secret.startswith("sb_secret_"):
            headers["Authorization"] = "Bearer " + self.secret
        if method != "POST":
            query = dict(query or {}, workspace="eq." + self.workspace)
        req = Request(self.url + "?" + urlencode(query or {}), method=method, headers=headers,
                      data=json.dumps(data).encode() if data is not None else None)
        with urlopen(req, timeout=6) as response:
            return json.loads(response.read() or b"[]")

    def add(self, cases):
        self.call("POST", data=[{
            "workspace": self.workspace, "case_id": c["case_id"], "package": c,
            "revision": c["revision"], "status": c["status"]
        } for c in cases])

    def listing(self):
        rows = self.call("GET", {"select": "package,status,decision,created_at",
                                 "order": "ordinal.asc", "limit": "66"})
        return [dict(row["package"], status=row["status"], created=row["created_at"],
                     history=[row["decision"]] if row["decision"] else []) for row in rows]

    def decide(self, case_id, decision):
        if not re.fullmatch("[0-9a-f]{32}", case_id):
            raise ValueError
        selector = {"case_id": "eq." + case_id, "status": "eq.pending", "revision": "eq.1"}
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
