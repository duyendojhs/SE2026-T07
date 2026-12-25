"""Diagnostic regressions for ADR-013 scope-c gating at ingestion boundaries."""

from collections.abc import Iterator
from datetime import UTC, datetime
from typing import Any

import pytest
from sqlmodel import Session, select

from app.consents.service import clear_tenant_ai_signals, withdraw_consent
from app.ingestion.ai_signal import ai_flag_enabled
from app.ingestion.backfill import BackfillService
from app.ingestion.processor import process_raw_event
from app.models import Consent, Installation, Member, PullRequest, RawEvent, Repository, Tenant


def _workspace(
    session: Session, slug: str, logins: list[str]
) -> tuple[Tenant, Repository, list[Member]]:
    tenant = Tenant(slug=slug, name=slug)
    session.add(tenant)
    session.flush()
    installation = Installation(
        tenant_id=tenant.id,
        installation_id=71001 + sum(ord(char) for char in slug),
        account_login="acme",
    )
    session.add(installation)
    session.flush()
    repo = Repository(
        tenant_id=tenant.id,
        installation_id=installation.id,
        github_id=71002 + sum(ord(char) for char in slug),
        full_name=f"acme/{slug}",
    )
    members = [
        Member(tenant_id=tenant.id, github_id=71100 + index, login=login)
        for index, login in enumerate(logins)
    ]
    session.add(repo)
    session.add_all(members)
    session.commit()
    return tenant, repo, members


def _grant(session: Session, tenant: Tenant, member: Member, scope: str) -> None:
    session.add(
        Consent(tenant_id=tenant.id, member_id=member.id, scope_item=scope, consent_version=1)
    )
    session.commit()


def _payload(
    number: int, *, branch: str = "fix/plain", login: str = "alice", kind: str = "User"
) -> dict[str, Any]:
    return {
        "pull_request": {
            "id": 72000 + number,
            "number": number,
            "title": "Synthetic PR",
            "state": "open",
            "user": {"login": login, "type": kind},
            "base": {"ref": "main"},
            "head": {"ref": branch, "sha": f"{number:040x}"},
            "created_at": "2026-12-01T00:00:00Z",
            "updated_at": "2026-12-02T00:00:00Z",
            "body": "synthetic body must not become a stored field",
        }
    }


def _process(
    session: Session,
    tenant: Tenant,
    repo: Repository,
    number: int,
    *,
    branch: str = "fix/plain",
    login: str = "alice",
    kind: str = "User",
    delivery: str | None = None,
) -> PullRequest:
    event = RawEvent(
        tenant_id=tenant.id,
        repo_id=repo.id,
        delivery_id=delivery or f"delivery-{number}-{branch}",
        event_type="pull_request",
        payload_json=_payload(number, branch=branch, login=login, kind=kind),
        payload_hash="a" * 64,
    )
    session.add(event)
    session.commit()
    assert process_raw_event(session, event) == "pull_request_upserted"
    session.commit()
    return session.exec(
        select(PullRequest).where(
            PullRequest.repo_id == repo.id, PullRequest.github_id == 72000 + number
        )
    ).one()


@pytest.mark.xfail(
    strict=True,
    reason="confirmed: webhook processor persists derived bot signal without scope-c gate",
)
def test_webhook_bot_signal_is_off_without_scope_c_consent(session: Session) -> None:
    tenant, repo, members = _workspace(session, "ai-webhook-none", ["alice"])
    _grant(session, tenant, members[0], "ingestion")
    pr = _process(session, tenant, repo, 1, login="dependabot[bot]", kind="Bot")
    assert pr.ai_signal is False
    assert pr.ai_signal_reason is None


@pytest.mark.xfail(
    strict=True,
    reason="confirmed: webhook processor does not enforce unanimous scope-c consent",
)
def test_webhook_branch_signal_requires_unanimous_scope_c(session: Session) -> None:
    tenant, repo, members = _workspace(session, "ai-webhook-partial", ["alice", "bob"])
    for member in members:
        _grant(session, tenant, member, "ingestion")
    _grant(session, tenant, members[0], "ai_signal")
    pr = _process(session, tenant, repo, 2, branch="copilot/assist")
    assert pr.ai_signal is False
    assert pr.ai_signal_reason is None


def test_webhook_signal_is_allowed_with_unanimous_scope_c(session: Session) -> None:
    tenant, repo, members = _workspace(session, "ai-webhook-all", ["alice", "bob"])
    for member in members:
        _grant(session, tenant, member, "ingestion")
        _grant(session, tenant, member, "ai_signal")
    pr = _process(session, tenant, repo, 3, branch="copilot/assist")
    assert pr.ai_signal is True
    assert pr.ai_signal_reason == "branch_prefix"


@pytest.mark.xfail(
    strict=True,
    reason="confirmed: queued webhook re-derives AI signal after scope-c withdrawal",
)
def test_queued_webhook_processed_after_scope_c_withdrawal_cannot_restore_signal(
    session: Session,
) -> None:
    tenant, repo, members = _workspace(session, "ai-webhook-queued", ["alice"])
    _grant(session, tenant, members[0], "ingestion")
    grant = Consent(
        tenant_id=tenant.id, member_id=members[0].id, scope_item="ai_signal", consent_version=1
    )
    session.add(grant)
    session.commit()
    queued = RawEvent(
        tenant_id=tenant.id,
        repo_id=repo.id,
        delivery_id="queued-after-withdrawal",
        event_type="pull_request",
        payload_json=_payload(4, branch="copilot/assist"),
        payload_hash="b" * 64,
    )
    session.add(queued)
    session.commit()
    withdraw_consent(session, tenant.id, members[0].id, "ai_signal")
    clear_tenant_ai_signals(session, tenant.id)
    session.commit()
    assert process_raw_event(session, queued) == "pull_request_upserted"
    session.commit()
    pr = session.exec(
        select(PullRequest).where(PullRequest.repo_id == repo.id, PullRequest.github_id == 72004)
    ).one()
    assert pr.ai_signal is False
    assert pr.ai_signal_reason is None


@pytest.mark.xfail(
    strict=True,
    reason="confirmed: webhook update can write AI signal without scope-c consent",
)
def test_webhook_update_of_existing_pr_cannot_add_signal_without_scope_c(session: Session) -> None:
    tenant, repo, members = _workspace(session, "ai-webhook-update", ["alice"])
    _grant(session, tenant, members[0], "ingestion")
    original = _process(session, tenant, repo, 5)
    assert original.ai_signal is False
    updated = _process(session, tenant, repo, 5, branch="claude/review", delivery="update-same-pr")
    assert updated.ai_signal is False
    assert updated.ai_signal_reason is None
    assert not hasattr(updated, "body")


@pytest.mark.xfail(
    strict=True,
    reason="confirmed: webhook result ignores denied tenant scope-c state",
)
def test_ai_signal_consent_is_isolated_per_tenant(session: Session) -> None:
    allowed, _repo_a, members_a = _workspace(session, "ai-webhook-allowed", ["alice"])
    denied, repo_b, members_b = _workspace(session, "ai-webhook-denied", ["bob"])
    _grant(session, allowed, members_a[0], "ingestion")
    _grant(session, allowed, members_a[0], "ai_signal")
    _grant(session, denied, members_b[0], "ingestion")
    pr = _process(session, denied, repo_b, 6, branch="copilot/assist")
    assert pr.ai_signal is False
    assert pr.ai_signal_reason is None


def test_ai_signal_consent_helper_is_tenant_scoped(session: Session) -> None:
    allowed, _repo_a, members_a = _workspace(session, "ai-consent-helper-allowed", ["alice"])
    denied, _repo_b, members_b = _workspace(session, "ai-consent-helper-denied", ["bob"])
    _grant(session, allowed, members_a[0], "ai_signal")
    _grant(session, denied, members_b[0], "ingestion")
    assert ai_flag_enabled(session, allowed.id) is True
    assert ai_flag_enabled(session, denied.id) is False


@pytest.mark.xfail(
    strict=True,
    reason="confirmed: replay of stored webhook restores AI signal after withdrawal",
)
def test_stored_webhook_replay_after_scope_c_withdrawal_cannot_restore_signal(
    session: Session,
) -> None:
    tenant, repo, members = _workspace(session, "ai-webhook-replay", ["alice"])
    _grant(session, tenant, members[0], "ingestion")
    _grant(session, tenant, members[0], "ai_signal")
    pr = _process(session, tenant, repo, 9, branch="copilot/initial")
    assert pr.ai_signal is True
    event = session.exec(select(RawEvent).where(RawEvent.repo_id == repo.id)).one()
    withdraw_consent(session, tenant.id, members[0].id, "ai_signal")
    clear_tenant_ai_signals(session, tenant.id)
    session.commit()
    assert process_raw_event(session, event) == "pull_request_upserted"
    session.commit()
    current = session.exec(select(PullRequest).where(PullRequest.repo_id == repo.id)).one()
    assert current.ai_signal is False
    assert current.ai_signal_reason is None


class _WithdrawalBetweenPages:
    def __init__(self, session: Session, tenant: Tenant, member: Member) -> None:
        self.session, self.tenant, self.member = session, tenant, member

    def paginate(
        self, path: str, *, params: dict[str, Any] | None = None
    ) -> Iterator[list[dict[str, Any]]]:
        assert path.endswith("/pulls")
        yield [_payload(7)["pull_request"]]
        withdraw_consent(self.session, self.tenant.id, self.member.id, "ai_signal")
        clear_tenant_ai_signals(self.session, self.tenant.id)
        self.session.commit()
        yield [_payload(8, branch="copilot/after-withdrawal")["pull_request"]]


@pytest.mark.xfail(
    strict=True,
    reason="confirmed: backfill caches scope-c consent and reuses it after withdrawal",
)
def test_long_backfill_does_not_reuse_cached_ai_consent_after_withdrawal(session: Session) -> None:
    tenant, repo, members = _workspace(session, "ai-backfill-stale-cache", ["alice"])
    _grant(session, tenant, members[0], "ingestion")
    _grant(session, tenant, members[0], "ai_signal")
    service = BackfillService(
        session,
        _WithdrawalBetweenPages(session, tenant, members[0]),
        tenant_id=tenant.id,
        repo=repo,
    )
    service._ingest_pull_requests(datetime(2026, 12, 1, tzinfo=UTC))
    pr = session.exec(
        select(PullRequest).where(PullRequest.repo_id == repo.id, PullRequest.github_id == 72008)
    ).one()
    assert pr.ai_signal is False
    assert pr.ai_signal_reason is None
