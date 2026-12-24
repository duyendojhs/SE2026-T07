"""AI-signal derivation, ADR-013 consent gate, and gated backfill (#49)."""

import uuid
from collections.abc import Iterator
from datetime import UTC, datetime
from typing import Any

from sqlmodel import Session, select

from app.ingestion.ai_signal import (
    ai_flag_enabled,
    derive_commit_ai_coauthored,
    derive_pr_ai_signal,
)
from app.ingestion.backfill import BackfillService
from app.models import Commit, Consent, Installation, Member, PullRequest, Repository, Tenant


def test_derive_commit_ai_coauthored_from_trailer_only() -> None:
    with_trailer = {
        "commit": {"message": "feat: x\n\nCo-authored-by: Copilot <copilot@github.com>"}
    }
    without = {"commit": {"message": "feat: x\n\nsome body text"}}
    subject_only = {"commit": {"message": "Co-authored-by: in subject line"}}
    assert derive_commit_ai_coauthored(with_trailer) is True
    assert derive_commit_ai_coauthored(without) is False
    # Any trailer line counts, including one on the first line.
    assert derive_commit_ai_coauthored(subject_only) is True


def test_derive_pr_ai_signal_bot_and_branch_prefix() -> None:
    bot_payload = {"user": {"login": "dependabot[bot]", "type": "Bot"}, "head": {"ref": "main"}}
    prefix_payload = {"user": {"login": "alice", "type": "User"}, "head": {"ref": "copilot/fix-x"}}
    plain_payload = {"user": {"login": "alice", "type": "User"}, "head": {"ref": "fix/x"}}
    assert derive_pr_ai_signal(bot_payload) == (True, "bot")
    assert derive_pr_ai_signal(prefix_payload) == (True, "branch_prefix")
    assert derive_pr_ai_signal(plain_payload) == (False, None)


def _tenant_with_members(
    session: Session, slug: str, logins: list[str]
) -> tuple[Tenant, list[Member]]:
    tenant = Tenant(slug=slug, name=slug)
    session.add(tenant)
    session.commit()
    members = []
    for i, login in enumerate(logins, start=1):
        member = Member(tenant_id=tenant.id, github_id=9000 + i, login=login)
        session.add(member)
        members.append(member)
    session.commit()
    for member in members:
        session.refresh(member)
    return tenant, members


def _grant(session: Session, tenant: Tenant, member: Member, *, withdrawn: bool = False) -> None:
    session.add(
        Consent(
            tenant_id=tenant.id,
            member_id=member.id,
            scope_item="ai_signal",
            consent_version=1,
            withdrawn_at=datetime.now(UTC) if withdrawn else None,
        )
    )
    session.commit()


def test_ai_flag_requires_unanimous_current_consent(session: Session) -> None:
    tenant, members = _tenant_with_members(session, "gate-test", ["alice", "bob"])
    assert ai_flag_enabled(session, tenant.id) is False

    _grant(session, tenant, members[0])
    assert ai_flag_enabled(session, tenant.id) is False

    _grant(session, tenant, members[1])
    assert ai_flag_enabled(session, tenant.id) is True


def test_ai_flag_disabled_by_withdrawal_and_other_tenant(session: Session) -> None:
    tenant, members = _tenant_with_members(session, "gate-test-2", ["alice"])
    other, other_members = _tenant_with_members(session, "gate-other", ["mallory"])
    _grant(session, other, other_members[0])

    # Another tenant's consent must not enable this tenant.
    assert ai_flag_enabled(session, tenant.id) is False

    _grant(session, tenant, members[0], withdrawn=True)
    assert ai_flag_enabled(session, tenant.id) is False


class _SignalClient:
    """One PR (normal branch) whose head commit carries a trailer."""

    def paginate(
        self, path: str, *, params: dict[str, Any] | None = None
    ) -> Iterator[list[dict[str, Any]]]:
        if path.endswith("/pulls"):
            yield [
                {
                    "id": 2001,
                    "number": 12,
                    "title": "PR",
                    "state": "open",
                    "draft": False,
                    "user": {"login": "alice", "type": "User"},
                    "base": {"ref": "main"},
                    "head": {"ref": "fix/xyz", "sha": "d" * 40},
                    "created_at": "2026-10-01T00:00:00Z",
                    "updated_at": "2026-10-03T00:00:00Z",
                }
            ]
        elif path.endswith("/commits"):
            yield [
                {
                    "sha": "d" * 40,
                    "author": {"login": "alice"},
                    "commit": {
                        "message": "feat: x\n\nCo-authored-by: Copilot <copilot@github.com>",
                        "author": {"name": "Alice", "date": "2026-10-02T00:00:00Z"},
                    },
                }
            ]
        else:
            yield []


def _seed_repo(session: Session, slug: str) -> tuple[Tenant, Repository, Member]:
    tenant, members = _tenant_with_members(session, slug, ["alice"])
    installation = Installation(
        tenant_id=tenant.id, installation_id=9001, account_login="duyendojhs"
    )
    session.add(installation)
    session.commit()
    repo = Repository(
        tenant_id=tenant.id,
        installation_id=installation.id,
        github_id=555,
        full_name="duyendojhs/SE2026-T07",
    )
    session.add(repo)
    session.commit()
    return tenant, repo, members[0]


def test_backfill_ai_signal_stays_off_without_unanimous_consent(session: Session) -> None:
    tenant, repo, _member = _seed_repo(session, "signal-off")

    BackfillService(session, _SignalClient(), tenant_id=tenant.id, repo=repo).run()

    pr = session.exec(select(PullRequest)).one()
    commit = session.exec(select(Commit)).one()
    assert pr.ai_signal is False
    assert pr.ai_signal_reason is None
    assert commit.ai_coauthored is False


def test_backfill_ai_signal_on_applies_trailer_to_pr(session: Session) -> None:
    tenant, repo, member = _seed_repo(session, "signal-on")
    _grant(session, tenant, member)

    BackfillService(session, _SignalClient(), tenant_id=tenant.id, repo=repo).run()

    pr = session.exec(select(PullRequest)).one()
    commit = session.exec(select(Commit)).one()
    assert commit.ai_coauthored is True
    assert pr.ai_signal is True
    assert pr.ai_signal_reason == "trailer"
    assert uuid.UUID(str(pr.id))
