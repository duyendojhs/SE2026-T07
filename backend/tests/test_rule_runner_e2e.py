"""Rule runner end-to-end lifecycle (#142): upsert, ack, resolve, reopen, AI flag."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from sqlmodel import Session, select

from app.audit.service import AuditService
from app.models import (
    AuditLog,
    Consent,
    Finding,
    Installation,
    Issue,
    Member,
    PrFile,
    PullRequest,
    Repository,
    Review,
    Tenant,
)
from app.rules.runner import run_rules_for_tenant

AS_OF = datetime(2026, 12, 10, 12, 0, tzinfo=UTC)


def _seed(session: Session) -> tuple[Tenant, Repository]:
    tenant = Tenant(slug="rules-e2e", name="Rules E2E")
    session.add(tenant)
    session.commit()
    session.add_all(
        [
            Member(tenant_id=tenant.id, github_id=7001, login="alice", role="owner"),
            Member(tenant_id=tenant.id, github_id=7002, login="bob", role="member"),
        ]
    )
    installation = Installation(
        tenant_id=tenant.id, installation_id=9601, account_login="acme"
    )
    session.add(installation)
    session.commit()
    repo = Repository(
        tenant_id=tenant.id,
        installation_id=installation.id,
        github_id=9602,
        full_name="acme/rules",
    )
    session.add(repo)
    session.commit()

    # Stale open PR and issue (no activity for 40 days).
    stale_created = AS_OF - timedelta(days=40)
    session.add(
        PullRequest(
            tenant_id=tenant.id,
            repo_id=repo.id,
            github_id=81001,
            number=10,
            title="Old PR",
            state="open",
            author_login="alice",
            created_at=stale_created,
            updated_at=stale_created,
        )
    )
    session.add(
        Issue(
            tenant_id=tenant.id,
            repo_id=repo.id,
            github_id=81002,
            number=11,
            title="Old issue",
            state="open",
            author_login="alice",
            created_at=stale_created,
            updated_at=stale_created,
        )
    )
    # Large PR approved in 2 minutes with no comments.
    fast_created = AS_OF - timedelta(days=3)
    fast_pr = PullRequest(
        tenant_id=tenant.id,
        repo_id=repo.id,
        github_id=81003,
        number=12,
        title="Big change",
        state="open",
        author_login="alice",
        created_at=fast_created,
        updated_at=fast_created,
        additions=300,
        deletions=150,
    )
    session.add(fast_pr)
    session.commit()
    session.add(
        Review(
            tenant_id=tenant.id,
            pr_id=fast_pr.id,
            github_id=81004,
            reviewer_login="bob",
            state="APPROVED",
            submitted_at=fast_created + timedelta(minutes=2),
        )
    )
    # Unreviewed single-author PR touching docs/ -> module_coverage_risk.
    doc_created = AS_OF - timedelta(days=2)
    doc_pr = PullRequest(
        tenant_id=tenant.id,
        repo_id=repo.id,
        github_id=81005,
        number=13,
        title="Docs tweak",
        state="open",
        author_login="alice",
        created_at=doc_created,
        updated_at=doc_created,
    )
    session.add(doc_pr)
    session.commit()
    session.add(
        PrFile(
            tenant_id=tenant.id,
            repo_id=repo.id,
            pr_id=doc_pr.id,
            path="docs/guide.md",
            additions=5,
            deletions=1,
        )
    )
    session.commit()
    return tenant, repo


def _by_rule(session: Session, tenant: Tenant) -> dict[str, Finding]:
    rows = session.exec(select(Finding).where(Finding.tenant_id == tenant.id)).all()
    return {row.rule_id: row for row in rows}


def test_rule_runner_lifecycle_ack_resolve_and_reopen(session: Session) -> None:
    tenant, repo = _seed(session)

    first = run_rules_for_tenant(session, tenant.id, as_of=AS_OF)
    session.commit()
    findings = _by_rule(session, tenant)
    assert {"stale_pr", "stale_issue", "review_too_fast", "module_coverage_risk"} <= set(findings)
    assert first.created == first.triggered == 4
    assert first.resolved == 0

    stale_pr = findings["stale_pr"]
    assert stale_pr.status == "open"
    assert stale_pr.repo_id is None  # tenant-level finding
    assert stale_pr.metrics_json["n"] >= 1
    assert "weak_signal" in stale_pr.metrics_json

    fast = findings["review_too_fast"]
    assert fast.repo_id == repo.id
    assert fast.dedupe_key == "review_too_fast@v1:team:pr-12"
    assert fast.evidence_json.get("ai_annotation") is None

    coverage = findings["module_coverage_risk"]
    assert coverage.repo_id is None
    assert coverage.dedupe_key == "module_coverage_risk@v1:module:docs"
    assert coverage.evidence_json["module"] == "docs"

    # Rerun is idempotent: no duplicates, no resolves, numbers refreshed.
    second = run_rules_for_tenant(session, tenant.id, as_of=AS_OF)
    session.commit()
    assert second.created == 0
    assert second.resolved == 0
    assert second.updated == second.triggered == 4
    assert len(session.exec(select(Finding).where(Finding.tenant_id == tenant.id)).all()) == 4

    # Acknowledged stays acknowledged across reruns.
    stale_pr.status = "acknowledged"
    session.add(stale_pr)
    session.commit()
    run_rules_for_tenant(session, tenant.id, as_of=AS_OF)
    session.commit()
    session.refresh(stale_pr)
    assert stale_pr.status == "acknowledged"

    # Fix the data: stale PR and issue close -> resolved with resolved_at.
    pr_row = session.exec(select(PullRequest).where(PullRequest.number == 10)).one()
    issue_row = session.exec(select(Issue).where(Issue.number == 11)).one()
    pr_row.state = "closed"
    pr_row.closed_at = AS_OF
    issue_row.state = "closed"
    issue_row.closed_at = AS_OF
    session.add_all([pr_row, issue_row])
    session.commit()

    fourth = run_rules_for_tenant(session, tenant.id, as_of=AS_OF)
    session.commit()
    session.refresh(stale_pr)
    issue_finding = _by_rule(session, tenant)["stale_issue"]
    assert fourth.resolved == 2
    assert stale_pr.status == "resolved" and stale_pr.resolved_at is not None
    assert issue_finding.status == "resolved" and issue_finding.resolved_at is not None

    # Reopen the stale PR -> finding reopens (resolved_at cleared).
    pr_row.state = "open"
    pr_row.closed_at = None
    session.add(pr_row)
    session.commit()
    fifth = run_rules_for_tenant(session, tenant.id, as_of=AS_OF)
    session.commit()
    session.refresh(stale_pr)
    assert fifth.reopened == 1
    assert stale_pr.status == "open"
    assert stale_pr.resolved_at is None

    # Findings never contain logins; the audit chain stays valid.
    for row in _by_rule(session, tenant).values():
        blob = repr([row.title, row.description, row.evidence_json, row.metrics_json])
        assert "alice" not in blob and "bob" not in blob
    audit_rows = session.exec(
        select(AuditLog).where(
            AuditLog.tenant_id == tenant.id, AuditLog.action == "rules.evaluated"
        )
    ).all()
    assert len(audit_rows) == 5
    assert AuditService().verify(session, tenant_id=tenant.id)["valid"] is True


def test_review_too_fast_ai_annotation_follows_workspace_flag(session: Session) -> None:
    tenant, _repo = _seed(session)
    pr_row = session.exec(select(PullRequest).where(PullRequest.number == 12)).one()
    pr_row.ai_signal = True
    pr_row.ai_signal_reason = "branch_prefix"
    session.add(pr_row)
    session.commit()

    # No consent -> AI flag off: rule still fires, without annotation.
    run_rules_for_tenant(session, tenant.id, as_of=AS_OF)
    session.commit()
    finding = _by_rule(session, tenant)["review_too_fast"]
    assert "ai_annotation" not in finding.evidence_json

    # With consent from every active member -> AI flag on, annotation present.
    for member in session.exec(select(Member).where(Member.tenant_id == tenant.id)).all():
        session.add(
            Consent(
                tenant_id=tenant.id,
                member_id=member.id,
                scope_item="ai_signal",
                consent_version=1,
            )
        )
    session.commit()
    run_rules_for_tenant(session, tenant.id, as_of=AS_OF)
    session.commit()
    session.refresh(finding)
    assert finding.evidence_json.get("ai_annotation") == "branch_prefix"
    assert len(session.exec(select(Finding).where(Finding.tenant_id == tenant.id)).all()) == 4
