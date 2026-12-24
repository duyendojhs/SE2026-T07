"""Strict pre-cutoff projection used by Method C calibration."""

from __future__ import annotations

from datetime import datetime

from .models import PRRecord


def truncate_to_observation(row: PRRecord, *, cutoff: datetime) -> PRRecord:
    """Remove lifecycle facts not observable strictly before the fit cutoff."""
    first_review_observed = row.first_review_at is not None and row.first_review_at < cutoff
    return PRRecord(
        tenant_id=row.tenant_id,
        repo_id=row.repo_id,
        pr_number=row.pr_number,
        created_at=row.created_at,
        is_draft=row.is_draft,
        first_review_at=row.first_review_at if first_review_observed else None,
        first_review_is_bot=row.first_review_is_bot if first_review_observed else False,
        merged_at=row.merged_at if row.merged_at is not None and row.merged_at < cutoff else None,
        closed_at=row.closed_at if row.closed_at is not None and row.closed_at < cutoff else None,
    )
