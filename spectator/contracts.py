"""Public shapes for local advisory review. There is no execution interface."""
from typing import Literal, TypedDict

class Proposal(TypedDict):
    eligible: bool
    reason: str
    change: str
    scope: list[str]
    impact: str
    risks: list[str]
    prerequisites: list[str]
    validation: list[str]
    rollback_trigger: str
    rollback_steps: list[str]
    evidence_ids: list[str]
    missing: list[str]

class Decision(TypedDict):
    revision: int
    action: Literal["approve", "reject", "send_back"]
    reviewer: str
    note: str

class Package(TypedDict):
    case_id: str
    revision: int
    status: Literal["pending", "withheld", "approved", "rejected", "sent_back"]
    report: dict
    proposal: Proposal
    history: list[dict]
