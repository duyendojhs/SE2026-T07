"""Typed, privacy-minimal simulator inputs and event outputs."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any


class EventType(StrEnum):
    PR_ARRIVAL = "PR_ARRIVAL"
    REVIEW_READY = "REVIEW_READY"
    FIRST_REVIEW_SUBMITTED = "FIRST_REVIEW_SUBMITTED"
    PR_MERGED = "PR_MERGED"
    PR_CLOSED_UNMERGED = "PR_CLOSED_UNMERGED"
    WINDOW_END = "WINDOW_END"


EVENT_PRECEDENCE = {
    EventType.PR_ARRIVAL: 10,
    EventType.REVIEW_READY: 20,
    EventType.FIRST_REVIEW_SUBMITTED: 30,
    EventType.PR_MERGED: 40,
    EventType.PR_CLOSED_UNMERGED: 40,
    EventType.WINDOW_END: 90,
}


def require_utc(value: datetime, field: str) -> datetime:
    """Reject naive timestamps; normalize aware instants to UTC."""
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{field} must be timezone-aware UTC")
    return value.astimezone(UTC)


@dataclass(frozen=True)
class ObservationWindow:
    start: datetime
    end: datetime

    def __post_init__(self) -> None:
        start = require_utc(self.start, "window.start")
        end = require_utc(self.end, "window.end")
        if start >= end:
            raise ValueError("observation window must have start < end")
        object.__setattr__(self, "start", start)
        object.__setattr__(self, "end", end)


@dataclass(frozen=True)
class PRRecord:
    """Allowlisted PR lifecycle metadata; no names, bodies, or content fields."""

    tenant_id: str
    repo_id: str
    pr_number: int
    created_at: datetime
    is_draft: bool = False
    first_review_at: datetime | None = None
    first_review_is_bot: bool = False
    merged_at: datetime | None = None
    closed_at: datetime | None = None

    def __post_init__(self) -> None:
        if (
            not isinstance(self.tenant_id, str)
            or not self.tenant_id.strip()
            or not isinstance(self.repo_id, str)
            or not self.repo_id.strip()
        ):
            raise ValueError("tenant_id and repo_id are required")
        if self.pr_number < 1:
            raise ValueError("pr_number must be positive")
        for name in ("created_at", "first_review_at", "merged_at", "closed_at"):
            value = getattr(self, name)
            if value is not None:
                object.__setattr__(self, name, require_utc(value, name))
        if self.merged_at is not None and self.closed_at is not None:
            raise ValueError("merged PR cannot also have closed_at")
        if self.first_review_at and self.first_review_at < self.created_at:
            raise ValueError("review cannot precede PR arrival")
        for terminal in (self.merged_at, self.closed_at):
            if terminal and terminal < self.created_at:
                raise ValueError("terminal event cannot precede PR arrival")
        if self.first_review_at and self.merged_at and self.first_review_at > self.merged_at:
            raise ValueError("review cannot follow merge")
        if self.first_review_at and self.closed_at and self.first_review_at > self.closed_at:
            raise ValueError("review cannot follow close")

    @property
    def key(self) -> tuple[str, int]:
        return (self.repo_id, self.pr_number)

    @classmethod
    def from_mapping(cls, row: dict[str, Any]) -> PRRecord:
        allowed = {
            "tenant_id",
            "repo_id",
            "pr_number",
            "created_at",
            "is_draft",
            "first_review_at",
            "first_review_is_bot",
            "merged_at",
            "closed_at",
        }
        extra = set(row) - allowed
        missing = {"tenant_id", "repo_id", "pr_number", "created_at"} - set(row)
        if extra:
            raise ValueError(f"forbidden or unknown input fields: {sorted(extra)}")
        if missing:
            raise ValueError(f"missing required input fields: {sorted(missing)}")
        parsed = dict(row)
        for name in ("created_at", "first_review_at", "merged_at", "closed_at"):
            if isinstance(parsed.get(name), str):
                parsed[name] = datetime.fromisoformat(parsed[name])
        return cls(**parsed)


@dataclass(frozen=True)
class Event:
    timestamp: datetime
    event_type: EventType
    sequence: int
    repo_id: str | None = None
    pr_number: int | None = None

    @property
    def heap_key(self) -> tuple[datetime, int, int]:
        return (self.timestamp, EVENT_PRECEDENCE[self.event_type], self.sequence)
