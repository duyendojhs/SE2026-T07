from datetime import UTC, datetime, timedelta

from app.models import PullRequest, Repository, Review, Tenant
from app.simulator.extraction import extract_repository_records


def test_extraction_is_scoped_and_truncates_post_cutoff_events(session) -> None:
    tenant = Tenant(slug="extract-a", name="A")
    other = Tenant(slug="extract-b", name="B")
    session.add(tenant)
    session.add(other)
    session.commit()
    session.refresh(tenant)
    session.refresh(other)
    repo = Repository(tenant_id=tenant.id, github_id=301, full_name="a/repo")
    other_repo = Repository(tenant_id=other.id, github_id=302, full_name="b/repo")
    session.add(repo)
    session.add(other_repo)
    session.commit()
    session.refresh(repo)
    session.refresh(other_repo)
    cutoff = datetime(2025, 2, 1, tzinfo=UTC)
    created = cutoff - timedelta(days=10)
    pr = PullRequest(
        tenant_id=tenant.id,
        repo_id=repo.id,
        github_id=401,
        number=1,
        title="synthetic",
        state="open",
        created_at=created,
        updated_at=created,
        merged_at=cutoff + timedelta(days=1),
    )
    hidden = PullRequest(
        tenant_id=other.id,
        repo_id=other_repo.id,
        github_id=402,
        number=1,
        title="other",
        state="open",
        created_at=created,
        updated_at=created,
    )
    session.add(pr)
    session.add(hidden)
    session.commit()
    session.refresh(pr)
    bot_review = Review(
        tenant_id=tenant.id,
        pr_id=pr.id,
        github_id=501,
        reviewer_login="automation[bot]",
        state="APPROVED",
        submitted_at=cutoff - timedelta(days=3),
    )
    human_review = Review(
        tenant_id=tenant.id,
        pr_id=pr.id,
        github_id=502,
        reviewer_login="person",
        state="COMMENTED",
        submitted_at=cutoff - timedelta(days=2),
    )
    later_review = Review(
        tenant_id=tenant.id,
        pr_id=pr.id,
        github_id=503,
        reviewer_login="person",
        state="APPROVED",
        submitted_at=cutoff + timedelta(days=2),
    )
    session.add(bot_review)
    session.add(human_review)
    session.add(later_review)
    session.commit()
    summary = extract_repository_records(
        session, tenant_id=tenant.id, repository_id=repo.id, cutoff=cutoff
    )
    assert summary.pr_count == 1
    assert summary.human_review_count == 1
    assert summary.records[0].merged_at is None
    assert summary.records[0].first_review_at == cutoff - timedelta(days=2)
    assert summary.post_cutoff_events_removed == 1


def test_extraction_rejects_naive_cutoff(session) -> None:
    import uuid

    import pytest

    with pytest.raises(ValueError, match="timezone-aware"):
        extract_repository_records(
            session, tenant_id=uuid.uuid4(), repository_id=uuid.uuid4(), cutoff=datetime(2025, 1, 1)
        )
