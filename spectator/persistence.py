"""Optional server-only Supabase storage for the shared synthetic demo."""
import json
import os
import re
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from uuid import NAMESPACE_URL, uuid5

from .review import Conflict
from .workflow import describe, transition


class Store:
    browser = None
    columns = ("package,status,revision,decision,created_at,handoff,note_version,change_id,"
               "review_events,assignee,first_browser,escalated")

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
        rows = self.call("GET", {"select": self.columns, "order": "ordinal.asc", "limit": "66"})
        return [dict(row["package"], status=row["status"], revision=row["revision"],
                     created=row["created_at"], handoff=row["handoff"],
                     note_version=row["note_version"], change_id=row["change_id"],
                     flow=describe(row, self.browser),
                     history=[row["decision"]] if row["decision"] else []) for row in rows]

    def mutate(self, case_id, version, action, value, role):
        if (not isinstance(case_id, str) or not re.fullmatch("[0-9a-f]{32}", case_id)
                or type(version) is not int or not 0 <= version < 2**31 - 1):
            raise ValueError
        status = "sent_back" if action == "resubmit" else "pending"
        selector = {"case_id": "eq." + case_id, "status": "eq." + status,
                    "note_version": f"eq.{version}"}
        rows = self.call("GET", dict(selector, select=self.columns))
        if len(rows) != 1:
            raise Conflict
        row = rows[0]
        patch = transition(row, action, value, self.browser, role)
        selector["revision"] = f"eq.{row['revision']}"
        changed = self.call("PATCH", dict(selector, select="case_id"), patch)
        if len(changed) != 1:
            raise Conflict
        return patch["review_events"][-1]

    def handoff(self, case_id, text, version):
        return self.mutate(case_id, version, "handoff", text, "engineer")

    def decide(self, case_id, decision, version=0):
        return self.mutate(case_id, version, "decision", decision, "reviewer")
