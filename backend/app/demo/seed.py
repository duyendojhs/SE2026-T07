"""Deterministic, idempotent synthetic demo workspace seeder (Wave P4b).

Seeds a purely fictional tenant (`demo-team`) and repository
(`demo-org/demo-project`) with 150 days of synthetic collaboration metadata,
pre-seeded active consents, an active working agreement, a measured 21-day
intervention, weekly pulse responses, deterministic rule findings, and a
valid SHA-256 hash-chained audit log. Never uses real student names, logins,
or repository data.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import text
from sqlmodel import Session, select

from app.api.pulse import respondent_key_for
from app.audit.service import AuditService
from app.consents.service import CONSENT_SCOPES, grant_consent
from app.models import (
    Agreement,
    Comment,
    Commit,
    Finding,
    Installation,
    Intervention,
    Issue,
    Member,
    PrFile,
    PullRequest,
    PulseResponse,
    Repository,
    Review,
    Tenant,
)
from app.rules.runner import run_rules_for_tenant

DEMO_TENANT_SLUG = "demo-team"
DEMO_TENANT_NAME = "Demo Team (Synthetic)"
DEMO_REPO_FULL_NAME = "demo-org/demo-project"
DEMO_REPO_GITHUB_ID = 900_001
DEMO_INSTALLATION_ID = 900_001
_DEMO_SEED_LOCK_KEY = 900_000_001

DEMO_MEMBERS: tuple[tuple[int, str, str, str], ...] = (
    (900_101, "demo-lead", "Demo Lead", "owner"),
    (900_102, "demo-dev-a", "Demo Dev A", "member"),
    (900_103, "demo-dev-b", "Demo Dev B", "member"),
    (900_104, "demo-dev-c", "Demo Dev C", "member"),
)

_MODULES: tuple[tuple[str, str], ...] = (
    ("backend/api/routes.py", "backend/tests/test_routes.py"),
    ("backend/rules/engine.py", "backend/tests/test_engine.py"),
    ("frontend/components/chart.tsx", "frontend/tests/chart.test.tsx"),
    ("docs/architecture.md", "backend/core/config.py"),
)


def _acquire_seed_lock(session: Session) -> None:
    bind = session.get_bind()
    if bind.dialect.name == "postgresql":
        session.execute(text("SELECT pg_advisory_xact_lock(:key)"), {"key": _DEMO_SEED_LOCK_KEY})


def _current_week_start(now: datetime, timezone_name: str) -> datetime:
    tz = ZoneInfo(timezone_name)
    today = now.astimezone(tz).date()
    week_start = today - timedelta(days=today.weekday())
    return datetime(week_start.year, week_start.month, week_start.day, tzinfo=UTC)


def seed_demo_workspace(
    session: Session,
    *,
    as_of: datetime | None = None,
) -> tuple[Tenant, Member]:
    """Idempotently seed the synthetic demo tenant and return ``(tenant, owner)``."""

    _acquire_seed_lock(session)

    existing_tenant = session.exec(select(Tenant).where(Tenant.slug == DEMO_TENANT_SLUG)).first()
    if existing_tenant is not None:
        existing_repo = session.exec(
            select(Repository).where(
                Repository.tenant_id == existing_tenant.id,
                Repository.full_name == DEMO_REPO_FULL_NAME,
            )
        ).first()
        existing_owner = session.exec(
            select(Member).where(
                Member.tenant_id == existing_tenant.id,
                Member.github_id == DEMO_MEMBERS[0][0],
            )
        ).first()
        if existing_repo is not None and existing_owner is not None:
            return existing_tenant, existing_owner

    now = (as_of or datetime.now(UTC)).replace(minute=0, second=0, microsecond=0)

    tenant = existing_tenant or Tenant(
        slug=DEMO_TENANT_SLUG,
        name=DEMO_TENANT_NAME,
        timezone="Asia/Ho_Chi_Minh",
    )
    if existing_tenant is None:
        session.add(tenant)
        session.flush()

    installation = Installation(
        tenant_id=tenant.id,
        installation_id=DEMO_INSTALLATION_ID,
        account_login="demo-org",
        suspended=False,
    )
    session.add(installation)
    session.flush()

    repo = Repository(
        tenant_id=tenant.id,
        installation_id=installation.id,
        github_id=DEMO_REPO_GITHUB_ID,
        full_name=DEMO_REPO_FULL_NAME,
        default_branch="main",
        private=False,
        connected_at=now - timedelta(days=150),
        last_synced_at=now - timedelta(hours=1),
        sync_status="ready",
    )
    session.add(repo)
    session.flush()

    members: list[Member] = []
    for github_id, login, display_name, role in DEMO_MEMBERS:
        member = Member(
            tenant_id=tenant.id,
            github_id=github_id,
            login=login,
            display_name=display_name,
            role=role,
            timezone=tenant.timezone,
            active=True,
        )
        session.add(member)
        members.append(member)
    session.flush()

    for member in members:
        for scope in CONSENT_SCOPES:
            grant_consent(session, tenant.id, member.id, scope)

    logins = [m.login for m in members]
    lead = members[0]

    # Seed 24 closed issues across 10 weeks + 6 open issues in active Sprint 5
    # (plus 3 stale open issues) so progress, milestones, and forecasts are rich.
    sprint_due = (now + timedelta(days=14)).date()
    issue_num = 1
    for idx in range(24):
        days_ago = 70 - idx * 3 + (idx % 2)
        created_at = now - timedelta(days=days_ago + 4)
        closed_at = now - timedelta(days=max(days_ago, 1))
        closer = logins[idx % len(logins)]
        in_current_sprint = idx >= 8
        session.add(
            Issue(
                tenant_id=tenant.id,
                repo_id=repo.id,
                github_id=910_000 + issue_num,
                number=issue_num,
                title=f"Synthetic task #{issue_num}",
                state="closed",
                author_login=logins[(idx + 1) % len(logins)],
                assignee_logins=[closer],
                labels=["sprint"],
                created_at=created_at,
                updated_at=closed_at,
                closed_at=closed_at,
                closed_by_login=closer,
                milestone_number=5 if in_current_sprint else 4,
                milestone_title="Sprint 5" if in_current_sprint else "Sprint 4",
                milestone_due_on=sprint_due
                if in_current_sprint
                else (now - timedelta(days=14)).date(),
                milestone_assigned_at=created_at,
                is_stale=False,
            )
        )
        issue_num += 1

    for idx in range(6):
        stale = idx < 3
        age_days = 26 + idx * 4 if stale else 3 + idx
        created_at = now - timedelta(days=age_days)
        updated_at = now - timedelta(days=20 + idx * 2 if stale else 1)
        session.add(
            Issue(
                tenant_id=tenant.id,
                repo_id=repo.id,
                github_id=910_000 + issue_num,
                number=issue_num,
                title=f"Synthetic open item #{issue_num}",
                state="open",
                author_login=logins[idx % len(logins)],
                assignee_logins=[logins[(idx + 1) % len(logins)]],
                labels=["sprint", "stale-check"] if stale else ["sprint"],
                created_at=created_at,
                updated_at=updated_at,
                closed_at=None,
                closed_by_login=None,
                milestone_number=5,
                milestone_title="Sprint 5",
                milestone_due_on=sprint_due,
                milestone_assigned_at=created_at,
                is_stale=stale,
            )
        )
        issue_num += 1

    # Seed 24 merged PRs across 150 days:
    # - 10 historical (145d..50d ago)
    # - 6 baseline before intervention (40d..23d ago, ~46h-54h cycle)
    # - 8 post-intervention + perception-gap window (19d..2d ago, ~18h-26h cycle)
    merged_specs: list[tuple[int, int]] = [
        *[(145 - i * 10, 36 + (i % 3) * 6) for i in range(10)],
        *[(40 - i * 3, 46 + (i % 3) * 4) for i in range(6)],
        *[(19 - i * 2, 18 + (i % 3) * 4) for i in range(8)],
    ]
    pr_num = 1
    review_gid = 930_000
    comment_gid = 940_000
    for idx, (merged_days_ago, cycle_hours) in enumerate(merged_specs):
        merged_at = now - timedelta(days=merged_days_ago)
        created_at = merged_at - timedelta(hours=cycle_hours)
        author = logins[idx % len(logins)]
        # Skew reviews slightly toward demo-lead and demo-dev-a for realistic HHI.
        reviewer = logins[0] if idx % 3 != 0 else logins[(idx + 1) % len(logins)]
        if reviewer == author:
            reviewer = logins[(idx + 1) % len(logins)]
        sha = f"{pr_num:040x}"
        pr = PullRequest(
            tenant_id=tenant.id,
            repo_id=repo.id,
            github_id=920_000 + pr_num,
            number=pr_num,
            title=f"feat(demo): synthetic change #{pr_num}",
            state="closed",
            author_login=author,
            created_at=created_at,
            updated_at=merged_at,
            merged_at=merged_at,
            closed_at=merged_at,
            is_draft=False,
            additions=85 + (idx % 4) * 35,
            deletions=20 + (idx % 3) * 10,
            changed_files=2,
            base_branch="main",
            head_sha=sha,
            merge_commit_sha=sha,
            ai_signal=idx % 5 == 0,
            ai_signal_reason="coauthor" if idx % 5 == 0 else None,
        )
        session.add(pr)
        session.flush()

        for file_path in _MODULES[idx % len(_MODULES)]:
            session.add(
                PrFile(
                    tenant_id=tenant.id,
                    repo_id=repo.id,
                    pr_id=pr.id,
                    path=file_path,
                    additions=40,
                    deletions=10,
                )
            )

        review_gid += 1
        review_time = created_at + timedelta(hours=max(cycle_hours // 2, 2))
        session.add(
            Review(
                tenant_id=tenant.id,
                pr_id=pr.id,
                github_id=review_gid,
                reviewer_login=reviewer,
                state="APPROVED",
                submitted_at=review_time,
            )
        )

        comment_gid += 1
        session.add(
            Comment(
                tenant_id=tenant.id,
                repo_id=repo.id,
                github_id=comment_gid,
                parent_type="pr",
                parent_id=pr_num,
                author_login=reviewer,
                created_at=review_time,
                updated_at=review_time,
                body_length=120,
                has_code_block=False,
            )
        )

        session.add(
            Commit(
                tenant_id=tenant.id,
                repo_id=repo.id,
                sha=sha,
                author_login=author,
                committed_at=merged_at - timedelta(hours=1),
                message_subject=f"feat(demo): synthetic commit #{pr_num}",
                ai_coauthored=idx % 5 == 0,
                pr_id=pr.id,
            )
        )
        pr_num += 1

    # Seed 4 open non-draft PRs (2 waiting > 72h for review) so dashboard KPIs & rules activate.
    for idx in range(4):
        age_hours = 84 + idx * 12 if idx < 2 else 10 + idx * 4
        created_at = now - timedelta(hours=age_hours)
        pr = PullRequest(
            tenant_id=tenant.id,
            repo_id=repo.id,
            github_id=920_000 + pr_num,
            number=pr_num,
            title=f"feat(demo): open review PR #{pr_num}",
            state="open",
            author_login=logins[idx % len(logins)],
            created_at=created_at,
            updated_at=created_at + timedelta(hours=1),
            merged_at=None,
            closed_at=None,
            is_draft=False,
            additions=120,
            deletions=30,
            changed_files=2,
            base_branch="main",
        )
        session.add(pr)
        session.flush()
        for file_path in _MODULES[idx % len(_MODULES)]:
            session.add(
                PrFile(
                    tenant_id=tenant.id,
                    repo_id=repo.id,
                    pr_id=pr.id,
                    path=file_path,
                    additions=60,
                    deletions=15,
                )
            )
        pr_num += 1

    # Active working agreement (used by Perception Gap & /coaching).
    session.add(
        Agreement(
            tenant_id=tenant.id,
            name="Target PR cycle time <= 48h",
            metric_key="target_cycle_hours",
            comparator="<=",
            target=48.0,
            active_from=(now - timedelta(days=45)).date(),
            created_by=lead.id,
        )
    )

    # Weekly Pulse responses (n=4) for current week so /pulse aggregate is unsuppressed.
    week_start = _current_week_start(now, tenant.timezone).date()
    pulse_scores = ((4, 5, 4), (4, 4, 5), (3, 4, 4), (5, 5, 4))
    for member, (sat, lrn, sup) in zip(members, pulse_scores, strict=True):
        session.add(
            PulseResponse(
                tenant_id=tenant.id,
                week_start=week_start,
                respondent_key=respondent_key_for(member.id, week_start),
                satisfaction=sat,
                learning=lrn,
                support=sup,
            )
        )
    session.flush()

    # Append initial audit entry + evaluate deterministic rules to populate Finding rows.
    AuditService().append(
        session,
        tenant_id=tenant.id,
        actor_id="system:demo",
        action="demo.seeded",
        resource=f"tenant:{DEMO_TENANT_SLUG}",
        request_payload={"repo": DEMO_REPO_FULL_NAME, "members": len(members)},
    )
    run_rules_for_tenant(session, tenant.id, as_of=now, audit=True)

    top_finding = session.exec(
        select(Finding).where(Finding.tenant_id == tenant.id, Finding.deleted_at == None)
    ).first()
    session.add(
        Intervention(
            tenant_id=tenant.id,
            finding_id=top_finding.id if top_finding else None,
            action="Rotate daily PR reviewers and target 24h first-review turnaround",
            owner=lead.id,
            planned_at=now - timedelta(days=21),
            expected_effect="Reduce median PR cycle time below 30 hours",
            notes="Synthetic 21-day coaching intervention for offline sandbox demonstration.",
        )
    )
    session.commit()
    return tenant, lead
