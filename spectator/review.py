"""One local review session. No database handle or external actions."""
from copy import deepcopy
from datetime import datetime, timezone
from threading import Lock
from uuid import uuid4

from .contracts import Decision, Package
from .engine import _sanitize_text
from .recommend import recommend


class Conflict(Exception):
    """A review is unavailable or already closed."""


class Reviews:
    def __init__(self, reports):
        self._lock = Lock()
        self._items: dict[str, Package] = {}
        for report in deepcopy(reports):
            proposal = recommend(report)
            ids = {e["id"] for e in report["evidence"]}
            allowed = (proposal["eligible"] and proposal["evidence_ids"]
                       and ids.issuperset(proposal["evidence_ids"]))
            key = uuid4().hex
            self._items[key] = Package(case_id=key, revision=1, report=report,
                                       proposal=proposal, history=[],
                                       status="pending" if allowed else "withheld")

    def snapshot(self):
        with self._lock:
            return deepcopy(list(self._items.values()))

    def get(self, key):
        with self._lock:
            return deepcopy(self._items[key])

    def decide(self, key: str, data: Decision) -> Package:
        actions = {"approve": "approved", "reject": "rejected", "send_back": "sent_back"}
        if (not isinstance(data, dict) or set(data) != {"action", "revision", "reviewer", "note"}
                or type(data["revision"]) is not int or not isinstance(data["action"], str)
                or data["action"] not in actions):
            raise ValueError
        event = dict(data)
        for field, limit in (("reviewer", 64), ("note", 500)):
            val = data[field]
            if not isinstance(val, str) or len(val) > limit or not val.strip():
                raise ValueError
            event[field] = _sanitize_text(val, max_len=limit)
            if not event[field]:
                raise ValueError
        with self._lock:
            item = self._items[key]
            if item["status"] != "pending" or item["revision"] != data["revision"]:
                raise Conflict
            event["time"] = datetime.now(timezone.utc).isoformat()
            item["history"].append(event)
            item["status"] = actions[data["action"]]
            return deepcopy(item)
