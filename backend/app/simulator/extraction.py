"""Allowlisted, tenant/repository-scoped lifecycle metadata extraction.

This adapter intentionally does not fetch or expose source, paths, commits,
comments, review text, member IDs, or reviewer names. Historical API execution
remains disabled pending governance decisions about draft and review semantics.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, cast

from sqlalchemy import select
from sqlmodel import Session

from app.models import PullRequest, Review
from app.simulator.models import PRRecord
from app.simulator.observation import truncate_to_observation

QUALIFYING_REVIEW_STATES = frozenset({"APPROVED", "CHANGES_REQUESTED", "COMMENTED"})


def _utc(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    if value.tzinfo is None or value.utcoffset() is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


@dataclass(frozen=True)
class ExtractionSummary:
    records: tuple[PRRecord, ...]
    pr_count: int
    human_review_count: int
    bot_only_or_ambiguous_review_count: int
    post_cutoff_events_removed: int


def extract_repository_records(
    session: Session,
    *,
    tenant_id: uuid.UUID,
    repository_id: uuid.UUID,
    cutoff: datetime,
) -> ExtractionSummary:
    """Return immutable facts strictly before cutoff for exactly one tenant/repo."""
    if cutoff.tzinfo is None or cutoff.utcoffset() is None:
        raise ValueError("cutoff must be timezone-aware")
    limit = cutoff.astimezone(UTC)
    pr_table = cast(Any, PullRequest).__table__
    rows = cast(
        list[tuple[uuid.UUID, int, datetime, bool, datetime | None, datetime | None]],
        session.execute(
            select(
                pr_table.c.id,
                pr_table.c.number,
                pr_table.c.created_at,
                pr_table.c.is_draft,
                pr_table.c.merged_at,
                pr_table.c.closed_at,
            )
            .where(
                pr_table.c.tenant_id == tenant_id,
                pr_table.c.repo_id == repository_id,
                pr_table.c.created_at < limit,
            )
            .order_by(pr_table.c.created_at, pr_table.c.number)
        ).all(),
    )
    if not rows:
        return ExtractionSummary((), 0, 0, 0, 0)
    pr_ids = [row[0] for row in rows]
    review_table = cast(Any, Review).__table__
    review_rows = cast(
        list[tuple[uuid.UUID, str | None, str, datetime | None]],
        session.execute(
            select(
                review_table.c.pr_id,
                review_table.c.reviewer_login,
                review_table.c.state,
                review_table.c.submitted_at,
            )
            .where(
                review_table.c.tenant_id == tenant_id,
                review_table.c.pr_id.in_(pr_ids),
                review_table.c.submitted_at.is_not(None),
                review_table.c.submitted_at < limit,
            )
            .order_by(review_table.c.submitted_at)
        ).all(),
    )
    reviews_by_pr: dict[uuid.UUID, list[tuple[str | None, str, datetime]]] = {}
    for pr_id, reviewer_login, state, submitted_at in review_rows:
        normalized_state = str(state).upper()
        if normalized_state in QUALIFYING_REVIEW_STATES and submitted_at is not None:
            reviews_by_pr.setdefault(pr_id, []).append(
                (reviewer_login, normalized_state, submitted_at)
            )
    records: list[PRRecord] = []
    human_n = bot_n = post_cutoff_removed = 0
    for pr_id, number, created, is_draft, merged, closed in rows:
        created_utc = _utc(created)
        assert created_utc is not None
        matching = reviews_by_pr.get(pr_id, [])
        first_human: datetime | None = None
        for login, _, submitted_at in matching:
            if login and not login.casefold().endswith("[bot]"):
                first_human = _utc(submitted_at)
                human_n += 1
                break
        if matching and first_human is None:
            bot_n += 1
        raw = PRRecord(
            tenant_id=str(tenant_id),
            repo_id=str(repository_id),
            pr_number=int(number),
            created_at=created_utc,
            is_draft=bool(is_draft),
            first_review_at=first_human,
            merged_at=_utc(merged),
            closed_at=_utc(closed),
        )
        if (merged is not None and (_utc(merged) or limit) >= limit) or (
            closed is not None and (_utc(closed) or limit) >= limit
        ):
            post_cutoff_removed += 1
        records.append(truncate_to_observation(raw, cutoff=limit))
    return ExtractionSummary(tuple(records), len(records), human_n, bot_n, post_cutoff_removed)
