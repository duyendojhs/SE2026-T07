"""Rule runner end-to-end lifecycle (#142): upsert, ack, resolve, reopen, AI flag."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from sqlmodel import Session, select

import app.rules.runner as rule_runner
from app.audit.service import AuditService
from app.models import (
    Agreement,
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
from app.rules.runner import execute_rules, run_rules_for_tenant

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
    installation = Installation(tenant_id=tenant.id, installation_id=9601, account_login="acme")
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


def _seed_same_number_prs(
    session: Session, *, lines_a: int = 500, lines_b: int = 500
) -> tuple[Tenant, Repository, Repository, PullRequest, PullRequest]:
    tenant = Tenant(slug="review-depth-repos", name="Review depth repos")
    session.add(tenant)
    session.commit()
    installation = Installation(tenant_id=tenant.id, installation_id=9611, account_login="acme")
    session.add(installation)
    session.commit()
    repo_a = Repository(
        tenant_id=tenant.id,
        installation_id=installation.id,
        github_id=9612,
        full_name="org/a",
    )
    repo_b = Repository(
        tenant_id=tenant.id,
        installation_id=installation.id,
        github_id=9613,
        full_name="org/b",
    )
    session.add_all([repo_a, repo_b])
    session.commit()

    created_at = AS_OF - timedelta(days=3)
    pr_a = PullRequest(
        tenant_id=tenant.id,
        repo_id=repo_a.id,
        github_id=9614,
        number=12,
        title="Synthetic PR A",
        state="open",
        created_at=created_at,
        updated_at=created_at,
        additions=lines_a,
    )
    pr_b = PullRequest(
        tenant_id=tenant.id,
        repo_id=repo_b.id,
        github_id=9615,
        number=12,
        title="Synthetic PR B",
        state="open",
        created_at=created_at,
        updated_at=created_at,
        additions=lines_b,
    )
    session.add_all([pr_a, pr_b])
    session.commit()
    session.add_all(
        [
            Review(
                tenant_id=tenant.id,
                pr_id=pr.id,
                github_id=github_id,
                reviewer_login="reviewer",
                state="APPROVED",
                submitted_at=created_at + timedelta(minutes=3),
            )
            for pr, github_id in ((pr_a, 9616), (pr_b, 9617))
        ]
    )
    session.commit()
    return tenant, repo_a, repo_b, pr_a, pr_b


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
    assert fast.dedupe_key == f"review_too_fast@v1:team:repo-{repo.id}:pr-12"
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


@pytest.mark.parametrize("reverse_input", [False, True])
def test_review_depth_findings_keep_repository_identity_and_lifecycle(
    session: Session, monkeypatch: pytest.MonkeyPatch, reverse_input: bool
) -> None:
    tenant, repo_a, repo_b, pr_a, _pr_b = _seed_same_number_prs(session)
    build_snapshot = rule_runner.build_tenant_facts

    def ordered_snapshot(db: Session, tenant_id: object, as_of: datetime) -> object:
        snapshot = build_snapshot(db, tenant_id, as_of)  # type: ignore[arg-type]
        if reverse_input:
            snapshot.prs.reverse()  # type: ignore[attr-defined]
        return snapshot

    monkeypatch.setattr(rule_runner, "build_tenant_facts", ordered_snapshot)
    first = run_rules_for_tenant(session, tenant.id, as_of=AS_OF)
    session.commit()

    findings = session.exec(
        select(Finding).where(Finding.tenant_id == tenant.id, Finding.rule_id == "review_too_fast")
    ).all()
    by_repo = {row.repo_id: row for row in findings}
    assert first.created == 2
    assert set(by_repo) == {repo_a.id, repo_b.id}
    assert len({row.dedupe_key for row in findings}) == 2
    assert all(row.dedupe_key.endswith(":pr-12") for row in findings)
    assert all(
        f"repo-{repo.id}" in row.dedupe_key
        for repo, row in ((repo_a, by_repo[repo_a.id]), (repo_b, by_repo[repo_b.id]))
    )

    repeated = run_rules_for_tenant(session, tenant.id, as_of=AS_OF)
    session.commit()
    assert repeated.created == 0
    assert repeated.updated == 2
    assert len(by_repo) == 2

    # Acknowledging A never changes B; a later evaluation resolves only A.
    finding_a = by_repo[repo_a.id]
    finding_b = by_repo[repo_b.id]
    finding_a.status = "acknowledged"
    session.add(finding_a)
    pr_a.additions = 20
    session.add(pr_a)
    session.commit()

    second = run_rules_for_tenant(session, tenant.id, as_of=AS_OF + timedelta(minutes=1))
    session.commit()
    session.refresh(finding_a)
    session.refresh(finding_b)
    assert second.created == 0
    assert finding_a.status == "resolved" and finding_a.resolved_at is not None
    assert finding_b.status == "open" and finding_b.resolved_at is None

    # Returning A to the triggering state reopens only its own identity.
    pr_a.additions = 500
    session.add(pr_a)
    session.commit()
    third = run_rules_for_tenant(session, tenant.id, as_of=AS_OF + timedelta(minutes=2))
    session.commit()
    session.refresh(finding_a)
    session.refresh(finding_b)
    assert third.reopened == 1
    assert finding_a.status == "open" and finding_a.resolved_at is None
    assert finding_b.status == "open" and finding_b.resolved_at is None
    assert (
        len(
            session.exec(
                select(Finding).where(
                    Finding.tenant_id == tenant.id, Finding.rule_id == "review_too_fast"
                )
            ).all()
        )
        == 2
    )


@pytest.mark.parametrize("reverse_input", [False, True])
def test_single_matching_pr_uses_its_repository_independent_of_order(
    session: Session, monkeypatch: pytest.MonkeyPatch, reverse_input: bool
) -> None:
    tenant, repo_a, repo_b, _pr_a, _pr_b = _seed_same_number_prs(session, lines_a=20, lines_b=500)
    build_snapshot = rule_runner.build_tenant_facts

    def reversed_snapshot(db: Session, tenant_id: object, as_of: datetime) -> object:
        snapshot = build_snapshot(db, tenant_id, as_of)  # type: ignore[arg-type]
        if reverse_input:
            snapshot.prs.reverse()  # type: ignore[attr-defined]
        return snapshot

    monkeypatch.setattr(rule_runner, "build_tenant_facts", reversed_snapshot)
    result = run_rules_for_tenant(session, tenant.id, as_of=AS_OF)
    session.commit()

    findings = session.exec(
        select(Finding).where(Finding.tenant_id == tenant.id, Finding.rule_id == "review_too_fast")
    ).all()
    assert result.created == 1
    assert len(findings) == 1
    assert findings[0].repo_id == repo_b.id
    assert findings[0].repo_id != repo_a.id


def test_legacy_acknowledgement_rekeys_with_explicit_repository_evidence(
    session: Session,
) -> None:
    tenant, _repo_a, repo_b, _pr_a, _pr_b = _seed_same_number_prs(session)
    legacy = Finding(
        tenant_id=tenant.id,
        repo_id=repo_b.id,
        rule_id="review_too_fast",
        rule_version=1,
        severity="warning",
        confidence="medium",
        priority_score=65,
        status="acknowledged",
        title="Fast approval for a large PR",
        description="Synthetic legacy finding",
        evidence_json={"pr_number": 12, "repo_full_name": "org/b"},
        metrics_json={"n": 1},
        dedupe_key="review_too_fast@v1:team:pr-12",
        detected_at=AS_OF,
    )
    session.add(legacy)
    session.commit()
    legacy_id = legacy.id

    run_rules_for_tenant(session, tenant.id, as_of=AS_OF)
    session.commit()
    rows = session.exec(
        select(Finding).where(Finding.tenant_id == tenant.id, Finding.rule_id == "review_too_fast")
    ).all()

    assert len(rows) == 2
    migrated = next(row for row in rows if row.id == legacy_id)
    assert migrated.repo_id == repo_b.id
    assert migrated.dedupe_key.endswith(f"repo-{repo_b.id}:pr-12")
    assert migrated.status == "acknowledged"


def test_ambiguous_legacy_identity_fails_closed_without_mutating_findings(
    session: Session, caplog: pytest.LogCaptureFixture
) -> None:
    tenant, repo_a, _repo_b, _pr_a, _pr_b = _seed_same_number_prs(session)
    legacy = Finding(
        tenant_id=tenant.id,
        repo_id=repo_a.id,
        rule_id="review_too_fast",
        rule_version=1,
        severity="warning",
        confidence="medium",
        priority_score=65,
        status="acknowledged",
        title="Fast approval for a large PR",
        description="Synthetic ambiguous legacy finding",
        evidence_json={"pr_number": 12},
        metrics_json={"n": 1},
        dedupe_key="review_too_fast@v1:team:pr-12",
        detected_at=AS_OF,
    )
    session.add(legacy)
    session.commit()

    with caplog.at_level("WARNING", logger="app.rules.runner"):
        result = run_rules_for_tenant(session, tenant.id, as_of=AS_OF)
    session.commit()

    session.refresh(legacy)
    assert legacy.dedupe_key == "review_too_fast@v1:team:pr-12"
    assert legacy.status == "acknowledged"
    assert result.created > 0
    assert "review_depth.legacy_identity_ambiguous" in caplog.text
    assert (
        len(
            session.exec(
                select(Finding).where(
                    Finding.tenant_id == tenant.id, Finding.rule_id == "review_too_fast"
                )
            ).all()
        )
        == 3
    )
    assert session.exec(
        select(AuditLog).where(
            AuditLog.tenant_id == tenant.id, AuditLog.action == "rules.evaluated"
        )
    ).all()


@pytest.mark.parametrize("reverse_input", [False, True])
def test_legacy_rekey_updates_repository_fk_when_only_other_repo_triggers(
    session: Session,
    monkeypatch: pytest.MonkeyPatch,
    reverse_input: bool,
) -> None:
    tenant, repo_a, repo_b, _pr_a, _pr_b = _seed_same_number_prs(session, lines_a=500, lines_b=20)
    build_snapshot = rule_runner.build_tenant_facts

    def ordered_snapshot(db: Session, tenant_id: object, as_of: datetime) -> object:
        snapshot = build_snapshot(db, tenant_id, as_of)  # type: ignore[arg-type]
        if reverse_input:
            snapshot.prs.reverse()  # type: ignore[attr-defined]
        return snapshot

    monotonic_tick = 0

    def fixed_audit_utcnow() -> datetime:
        nonlocal monotonic_tick
        value = AS_OF + timedelta(seconds=monotonic_tick)
        monotonic_tick += 1
        return value

    monkeypatch.setattr(rule_runner, "build_tenant_facts", ordered_snapshot)
    monkeypatch.setattr("app.audit.service.utcnow", fixed_audit_utcnow)
    legacy = Finding(
        tenant_id=tenant.id,
        repo_id=repo_a.id,
        rule_id="review_too_fast",
        rule_version=1,
        severity="warning",
        confidence="medium",
        priority_score=65,
        status="acknowledged",
        title="Fast approval for a large PR",
        description="Synthetic legacy finding",
        evidence_json={"pr_number": 12, "repo_full_name": "org/b"},
        metrics_json={"n": 1},
        dedupe_key="review_too_fast@v1:team:pr-12",
        detected_at=AS_OF,
    )
    session.add(legacy)
    session.commit()
    legacy_id = legacy.id

    first = run_rules_for_tenant(session, tenant.id, as_of=AS_OF)
    session.commit()
    rows = session.exec(
        select(Finding).where(Finding.tenant_id == tenant.id, Finding.rule_id == "review_too_fast")
    ).all()
    migrated = next(row for row in rows if row.id == legacy_id)
    finding_a = next(row for row in rows if row.repo_id == repo_a.id)

    assert len(rows) == 2
    assert first.created == 1
    assert first.resolved == 1
    assert migrated.repo_id == repo_b.id
    assert migrated.dedupe_key == f"review_too_fast@v1:team:repo-{repo_b.id}:pr-12"
    assert migrated.status == "resolved" and migrated.resolved_at == AS_OF.replace(tzinfo=None)
    assert migrated.evidence_json["repo_full_name"] == "org/b"
    assert migrated.evidence_json["pr_number"] == 12
    assert "repo_id" not in migrated.evidence_json
    assert finding_a.status == "open"

    second = run_rules_for_tenant(session, tenant.id, as_of=AS_OF + timedelta(minutes=1))
    session.commit()
    assert second.created == 0
    assert (
        len(
            session.exec(
                select(Finding).where(
                    Finding.tenant_id == tenant.id, Finding.rule_id == "review_too_fast"
                )
            ).all()
        )
        == 2
    )


def test_ambiguous_legacy_finding_isolated_at_execute_rules_boundary(
    session: Session,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    tenant, repo_a, repo_b, _pr_a, _pr_b = _seed_same_number_prs(session)
    old_pr_time = AS_OF - timedelta(days=40)
    session.add_all(
        [
            PullRequest(
                tenant_id=tenant.id,
                repo_id=repo_a.id,
                github_id=9620,
                number=13,
                title="Synthetic stale PR",
                state="open",
                created_at=old_pr_time,
                updated_at=old_pr_time,
            ),
            Issue(
                tenant_id=tenant.id,
                repo_id=repo_a.id,
                github_id=9621,
                number=14,
                title="Synthetic stale issue",
                state="open",
                created_at=old_pr_time,
                updated_at=old_pr_time,
            ),
        ]
    )
    other_tenant = Tenant(slug="review-depth-isolation", name="Review depth isolation")
    session.add(other_tenant)
    session.commit()
    other_marker = Finding(
        tenant_id=other_tenant.id,
        rule_id="wip_limit",
        rule_version=1,
        severity="warning",
        confidence="medium",
        priority_score=65,
        status="acknowledged",
        title="Other tenant marker",
        description="Must remain untouched",
        evidence_json={},
        metrics_json={"n": 1},
        dedupe_key="wip_limit@v1:team:other-tenant-marker",
        detected_at=AS_OF,
    )
    legacy = Finding(
        tenant_id=tenant.id,
        repo_id=repo_a.id,
        rule_id="review_too_fast",
        rule_version=1,
        severity="warning",
        confidence="medium",
        priority_score=65,
        status="acknowledged",
        title="Fast approval for a large PR",
        description="Synthetic ambiguous legacy finding",
        evidence_json={"pr_number": 12},
        metrics_json={"n": 1},
        dedupe_key="review_too_fast@v1:team:pr-12",
        detected_at=AS_OF,
    )
    session.add_all([other_marker, legacy])
    session.commit()
    legacy_id = legacy.id
    other_marker_id = other_marker.id

    monotonic_tick = 0

    def fixed_audit_utcnow() -> datetime:
        nonlocal monotonic_tick
        value = AS_OF + timedelta(seconds=monotonic_tick)
        monotonic_tick += 1
        return value

    monkeypatch.setattr("app.audit.service.utcnow", fixed_audit_utcnow)
    with caplog.at_level("WARNING", logger="app.rules.runner"):
        first, first_error = execute_rules(session, tenant.id, as_of=AS_OF)

    assert first_error is None
    assert first is not None
    session.refresh(legacy)
    assert legacy.id == legacy_id
    assert legacy.dedupe_key == "review_too_fast@v1:team:pr-12"
    assert legacy.status == "acknowledged"
    rows = session.exec(select(Finding).where(Finding.tenant_id == tenant.id)).all()
    assert {row.rule_id for row in rows} >= {"stale_pr", "stale_issue", "review_too_fast"}
    review_rows = [row for row in rows if row.rule_id == "review_too_fast"]
    assert len(review_rows) == 3
    assert sum(row.id == legacy_id for row in review_rows) == 1
    assert {row.repo_id for row in review_rows if row.id != legacy_id} == {repo_a.id, repo_b.id}

    repeated, repeated_error = execute_rules(session, tenant.id, as_of=AS_OF + timedelta(minutes=1))
    assert repeated_error is None
    assert repeated is not None and repeated.created == 0
    review_rows = session.exec(
        select(Finding).where(Finding.tenant_id == tenant.id, Finding.rule_id == "review_too_fast")
    ).all()
    assert len(review_rows) == 3
    session.refresh(other_marker)
    assert other_marker.id == other_marker_id and other_marker.status == "acknowledged"
    assert "review_depth.legacy_identity_ambiguous" in caplog.text
    assert "ambiguous_count=1" in caplog.text

    # Reliable provenance appearing later safely reconciles to repo B's row.
    legacy.evidence_json = {"pr_number": 12, "repo_full_name": "org/b"}
    session.add(legacy)
    session.commit()
    recovered, recovery_error = execute_rules(
        session, tenant.id, as_of=AS_OF + timedelta(minutes=2)
    )
    assert recovery_error is None
    assert recovered is not None
    session.refresh(legacy)
    assert legacy.repo_id == repo_b.id
    assert legacy.status == "resolved"
    rows = session.exec(
        select(Finding).where(Finding.tenant_id == tenant.id, Finding.rule_id == "review_too_fast")
    ).all()
    repo_b_row = next(row for row in rows if row.id != legacy_id and row.repo_id == repo_b.id)
    assert repo_b_row.status == "acknowledged"
    repo_a_row = next(row for row in rows if row.repo_id == repo_a.id)
    assert repo_a_row.status == "open"
    assert AuditService().verify(session, tenant_id=tenant.id)["valid"] is True


def test_legacy_deleted_destination_conflict_does_not_block_other_findings(
    session: Session, caplog: pytest.LogCaptureFixture
) -> None:
    tenant, repo_a, repo_b, _pr_a, _pr_b = _seed_same_number_prs(session)
    deleted_destination = Finding(
        tenant_id=tenant.id,
        repo_id=repo_b.id,
        rule_id="review_too_fast",
        rule_version=1,
        severity="warning",
        confidence="medium",
        priority_score=65,
        status="resolved",
        title="Deleted destination",
        description="Synthetic destination conflict",
        evidence_json={"pr_number": 12},
        metrics_json={"n": 1},
        dedupe_key=f"review_too_fast@v1:team:repo-{repo_b.id}:pr-12",
        detected_at=AS_OF,
        deleted_at=AS_OF,
    )
    ambiguous = Finding(
        tenant_id=tenant.id,
        repo_id=repo_a.id,
        rule_id="review_too_fast",
        rule_version=1,
        severity="warning",
        confidence="medium",
        priority_score=65,
        status="acknowledged",
        title="Ambiguous legacy finding",
        description="Must remain unchanged",
        evidence_json={"pr_number": 12, "repo_full_name": "org/b"},
        metrics_json={"n": 1},
        dedupe_key="review_too_fast@v1:team:pr-12",
        detected_at=AS_OF,
    )
    session.add_all([deleted_destination, ambiguous])
    session.commit()

    with caplog.at_level("WARNING", logger="app.rules.runner"):
        result, error = execute_rules(session, tenant.id, as_of=AS_OF)

    assert error is None and result is not None and result.created > 0
    assert "destination_conflict_count=1" in caplog.text
    session.refresh(ambiguous)
    assert ambiguous.dedupe_key == "review_too_fast@v1:team:pr-12"
    assert ambiguous.repo_id == repo_a.id
    assert ambiguous.status == "acknowledged"


def test_active_agreement_overrides_rule_threshold_in_runner(session: Session) -> None:
    tenant, _repo = _seed(session)
    # _seed creates 3 open non-draft PRs (10, 12, 13): default wip_limit (>5) does not fire.
    run_rules_for_tenant(session, tenant.id, as_of=AS_OF)
    session.commit()
    assert "wip_limit" not in _by_rule(session, tenant)

    # Active agreement lowers wip_count target to 2 -> wip_limit fires with agreement source.
    session.add(
        Agreement(
            tenant_id=tenant.id,
            name="Low WIP limit",
            metric_key="wip_count",
            comparator="<=",
            target=2.0,
            active_from=AS_OF.date() - timedelta(days=5),
            active_to=AS_OF.date() + timedelta(days=5),
        )
    )
    # Expired agreement with lower target must be ignored.
    session.add(
        Agreement(
            tenant_id=tenant.id,
            name="Expired WIP limit",
            metric_key="wip_count",
            comparator="<=",
            target=0.0,
            active_from=AS_OF.date() - timedelta(days=30),
            active_to=AS_OF.date() - timedelta(days=1),
        )
    )
    # Non-rule-backed key must not affect rule evaluation.
    session.add(
        Agreement(
            tenant_id=tenant.id,
            name="Cycle target",
            metric_key="target_cycle_hours",
            comparator="<=",
            target=12.0,
            active_from=AS_OF.date() - timedelta(days=5),
        )
    )
    session.commit()

    run_rules_for_tenant(session, tenant.id, as_of=AS_OF)
    session.commit()
    wip_finding = _by_rule(session, tenant)["wip_limit"]
    assert wip_finding.evidence_json["threshold_value"] == 2.0
    assert wip_finding.evidence_json["threshold_source"] == "agreement"
    assert wip_finding.priority_score == 90.0  # 85 base + (3/2 - 1)*10 = 90.0
