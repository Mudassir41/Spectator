"""Shared demo review policy. No method executes an operational change."""
from datetime import datetime, timedelta, timezone
from typing import TypedDict

from .engine import _sanitize_text
from .review import Conflict, Reviews

SEATS = ("Demo reviewer", "Review lead")
TARGET_MINUTES = {"critical": 30, "high": 30, "medium": 120}


class Event(TypedDict):
    action: str
    actor: str
    revision: int
    time: str
    note: str
    status: str


class Flow(TypedDict):
    assignee: str | None
    escalated: bool
    due_at: str | None
    approvals: list[str]
    required: int
    needs_other_browser: bool
    events: list[Event]


def _events(row) -> list[Event]:
    if row["review_events"]:
        return list(row["review_events"])
    # Reconstruct only the observations available in legacy records.
    events = [Event(action="created", actor="Pipeline lab", revision=1, time=row["created_at"],
                    note="", status=row["package"]["status"])]
    if row["handoff"]:
        events.append(Event(action="handoff", actor="Engineer", revision=1, status="pending",
                           note=row["handoff"]["text"], time=row["handoff"]["time"]))
    if row["decision"]:
        d = row["decision"]
        events.append(Event(action=d["action"], actor=d["reviewer"], revision=d["revision"],
                            status=d["status"], note=d["note"], time=d["time"]))
    return events


def describe(row, browser) -> Flow:
    events = _events(row)
    current = [e for e in events if e["revision"] == row["revision"]]
    severity = row["package"]["report"]["severity"]
    approvals = [e["actor"] for e in current if e["action"] == "approve"]
    due = None
    if row["status"] == "pending":
        start = datetime.fromisoformat(current[0]["time"].replace("Z", "+00:00"))
        due = (start + timedelta(minutes=TARGET_MINUTES.get(severity, 240))).isoformat()
    return Flow(assignee=row["assignee"], escalated=row["escalated"], due_at=due,
                approvals=approvals, required=2 if severity in ("high", "critical") else 1,
                needs_other_browser=bool(due and browser and row["first_browser"] == browser),
                events=events)


def _text(value, limit=280):
    if not isinstance(value, str) or len(value) > limit:
        raise ValueError
    text = _sanitize_text(value, max_len=limit)
    if not text:
        raise ValueError
    return text


def transition(row, action, data, browser=None, role="engineer"):
    """Return one atomic database patch, with all fields derived from a stored report."""
    expected = "sent_back" if action == "resubmit" else "pending"
    if row["status"] != expected:
        raise Conflict
    flow = describe(row, browser)
    rev = row["revision"]
    now = datetime.now(timezone.utc).isoformat()
    prior = flow["approvals"]
    patch = {"note_version": row["note_version"] + 1}
    actor = "Engineer" if role == "engineer" else "Reviewer"
    status = "pending"
    if action == "decision":
        if not isinstance(data, dict) or data.get("reviewer") not in SEATS:
            raise ValueError
        if type(data.get("revision")) is not int or data["revision"] != rev:
            raise Conflict
        actor = data["reviewer"]
        if flow["required"] == 2 and not browser:
            raise Conflict
        if (flow["assignee"] not in (None, actor) or actor in prior or flow["needs_other_browser"]):
            raise Conflict
        # Reuse the same eligibility and decision validation as the local reviewer.
        # The report snapshot never changes. Public revisions track handoff updates.
        reviews = Reviews([row["package"]["report"]])
        snapshot = reviews.snapshot()[0]
        voted = reviews.decide(snapshot["case_id"], dict(data, revision=1))
        decision = dict(voted["history"][0], revision=rev, status=voted["status"], time=now)
        action, note = decision["action"], decision["note"]
        if action == "approve" and len(prior) + 1 < flow["required"]:
            patch.update(first_browser=browser, assignee=next(s for s in SEATS if s != actor))
        else:
            status = decision["status"]
            patch.update(decision=decision, status=status, first_browser=None)
    elif action == "assign":
        if data is not None and data not in SEATS:
            raise ValueError
        if prior or data == flow["assignee"]:
            raise Conflict
        patch["assignee"] = data
        note = data or "Unassigned"
    elif action == "escalate":
        if flow["escalated"]:
            raise Conflict
        note = _text(data)
        patch.update(escalated=True, assignee=next(s for s in reversed(SEATS) if s not in prior))
    elif action in ("handoff", "resubmit"):
        note = _text(data)
        if action == "resubmit":
            if row["handoff"] and row["handoff"]["text"] == note:
                raise Conflict
            rev += 1
            patch.update(revision=rev, status="pending", decision=None,
                         assignee=None, first_browser=None, escalated=False)
        elif prior:
            raise Conflict
        patch["handoff"] = {"text": note, "time": now}
    else:
        raise ValueError
    event = Event(action=action, actor=actor, revision=rev, time=now, note=note, status=status)
    patch["review_events"] = flow["events"] + [event]
    return patch
