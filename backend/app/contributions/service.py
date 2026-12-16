"""Contribution map builder (FR-16, ADR-009, ADR-013 item b, issue #43).

Raw symmetric counts only: no total, no score, no rank, no composite.
Rows are sorted by login, never by activity. Bot logins never appear.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from app.metrics.service import is_bot

MAP_CONSENT_SCOPE = "contribution_map"
CONSENT_VERSION = 1

ACTIVITY_KEYS = ("prs_opened", "reviews", "issues_closed", "commits")


@dataclass(frozen=True)
class MemberActivity:
    login: str
    prs_opened: int = 0
    reviews: int = 0
    issues_closed: int = 0
    commits: int = 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "login": self.login,
            "prs_opened": self.prs_opened,
            "reviews": self.reviews,
            "issues_closed": self.issues_closed,
            "commits": self.commits,
        }


def build_contribution_map(
    activities: Sequence[MemberActivity],
    commits_reliable: bool,
    commits_unreliable_reasons: Sequence[str],
) -> dict[str, Any]:
    """Build the symmetric payload. Duplicate or bot logins are dropped."""
    seen: set[str] = set()
    rows: list[dict[str, Any]] = []
    for activity in sorted(activities, key=lambda item: item.login):
        if is_bot(activity.login) or activity.login in seen:
            continue
        seen.add(activity.login)
        rows.append(activity.to_dict())
    return {
        "members": rows,
        "commits_reliable": commits_reliable,
        "commits_unreliable_reasons": list(dict.fromkeys(commits_unreliable_reasons)),
    }


def count_by_login(logins: Sequence[str | None]) -> dict[str, int]:
    counts: dict[str, int] = {}
    for login in logins:
        if login is None or login == "" or is_bot(login):
            continue
        counts[login] = counts.get(login, 0) + 1
    return counts


def assigned_closed_counts(closed_issue_assignees: Sequence[Sequence[str]]) -> dict[str, int]:
    """Count closed issues per current assignee login. Bots excluded."""
    counts: dict[str, int] = {}
    for assignees in closed_issue_assignees:
        for login in assignees:
            if login == "" or is_bot(login):
                continue
            counts[login] = counts.get(login, 0) + 1
    return counts


def attributed_closed_counts(
    closed_issues: Sequence[tuple[str | None, Sequence[str]]],
) -> dict[str, int]:
    """Count closed issues by closer login, falling back to current assignees.

    Each item is ``(closed_by_login, assignee_logins)``. Bots excluded.
    """
    counts: dict[str, int] = {}
    for closer, assignees in closed_issues:
        logins: Sequence[str | None] = [closer] if closer else assignees
        for login in logins:
            if login is None or login == "" or is_bot(login):
                continue
            counts[login] = counts.get(login, 0) + 1
    return counts


def activities_for_members(
    logins: Sequence[str],
    prs_opened: Mapping[str, int],
    reviews: Mapping[str, int],
    issues_closed: Mapping[str, int],
    commits: Mapping[str, int],
) -> list[MemberActivity]:
    return [
        MemberActivity(
            login=login,
            prs_opened=prs_opened.get(login, 0),
            reviews=reviews.get(login, 0),
            issues_closed=issues_closed.get(login, 0),
            commits=commits.get(login, 0),
        )
        for login in logins
    ]
