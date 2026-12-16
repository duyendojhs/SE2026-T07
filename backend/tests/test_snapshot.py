"""Tenant fact snapshot: cross-repo keying and milestone passthrough."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from sqlmodel import Session

from app.metrics.service import prs_awaiting_review, review_latency_hours, team_snapshot
from app.metrics.snapshot import build_tenant_facts
from app.models import Installation, Issue, PullRequest, Repository, Review, Tenant

AS_OF = datetime(2026, 12, 10, 12, 0, tzinfo=UTC)


def _seed(session: Session) -> tuple[Tenant, Repository, Repository]:
    tenant = Tenant(slug="snapshot-test", name="Snapshot")
    session.add(tenant)
    session.commit()
    installation = Installation(
        tenant_id=tenant.id, installation_id=9701, account_login="acme"
    )
    session.add(installation)
    session.commit()
    repo_a = Repository(
        tenant_id=tenant.id,
        installation_id=installation.id,
        github_id=9702,
        full_name="acme/alpha",
    )
    repo_b = Repository(
        tenant_id=tenant.id,
        installation_id=installation.id,
        github_id=9703,
        full_name="acme/beta",
    )
    session.add_all([repo_a, repo_b])
    session.commit()
    return tenant, repo_a, repo_b


def test_pr_number_one_in_two_repos_does_not_collide(session: Session) -> None:
    tenant, repo_a, repo_b = _seed(session)
    created = AS_OF - timedelta(days=3)
    pr_a = PullRequest(
        tenant_id=tenant.id,
        repo_id=repo_a.id,
        github_id=88001,
        number=1,
        title="Alpha PR",
        state="open",
        created_at=created,
        updated_at=created,
    )
    pr_b = PullRequest(
        tenant_id=tenant.id,
        repo_id=repo_b.id,
        github_id=88002,
        number=1,
        title="Beta PR",
        state="open",
        created_at=created,
        updated_at=created,
    )
    session.add_all([pr_a, pr_b])
    session.commit()
    # Only repo A's PR #1 has a human review, 6 hours after creation.
    session.add(
        Review(
            tenant_id=tenant.id,
            pr_id=pr_a.id,
            github_id=88003,
            reviewer_login="synthetic-reviewer",
            state="APPROVED",
            submitted_at=created + timedelta(hours=6),
        )
    )
    session.commit()

    facts = build_tenant_facts(session, tenant.id, AS_OF)
    latency = review_latency_hours(facts.pr_facts, facts.review_facts, AS_OF)

    assert latency.value == 6.0
    assert latency.n == 1
    assert len(facts.pr_facts) == 2
    assert len({pr.repo_id for pr in facts.pr_facts}) == 2
    snapshot = {r.key: r for r in team_snapshot(
        facts.pr_facts, facts.issue_facts, facts.review_facts, AS_OF
    )}
    assert snapshot["review_latency_hours"].value == 6.0
    # Repo B's PR #1 has no review of its own, even though repo A's PR #1 does.
    awaiting = prs_awaiting_review(facts.pr_facts, facts.review_facts, AS_OF)
    assert awaiting.value == 1.0


def test_issue_facts_include_milestone_fields(session: Session) -> None:
    tenant, repo_a, _ = _seed(session)
    assigned = AS_OF - timedelta(days=2)
    session.add(
        Issue(
            tenant_id=tenant.id,
            repo_id=repo_a.id,
            github_id=88010,
            number=5,
            title="Milestoned",
            state="open",
            created_at=AS_OF - timedelta(days=5),
            updated_at=AS_OF - timedelta(days=2),
            milestone_number=4,
            milestone_title="Sprint 4",
            milestone_assigned_at=assigned,
        )
    )
    session.commit()

    facts = build_tenant_facts(session, tenant.id, AS_OF)

    assert len(facts.issue_facts) == 1
    assert facts.issue_facts[0].milestone_title == "Sprint 4"
    assigned_fact = facts.issue_facts[0].milestone_assigned_at
    assert assigned_fact is not None
    assert assigned_fact.replace(tzinfo=UTC) == assigned
