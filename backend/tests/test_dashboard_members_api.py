"""`analytics.members`: team counts of members and activity consent (#321)."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import event
from sqlalchemy.engine import Engine
from sqlmodel import Session, select
from test_dashboard_progress_api import _install_fake_redis, _login, _seed_tenant

from app.consents.service import CONSENT_VERSION, grant_consent, withdraw_consent
from app.ingestion.retention import (
    execute_member_purge,
    reconcile_legacy_withdrawal,
    run_retention,
)
from app.metrics.cache import invalidate_dashboard_cache
from app.models import Consent, Member, Tenant

SLUG = "dash-members"
URL = f"/api/v1/tenants/{SLUG}/dashboard"


def _member(session: Session, tenant: Tenant, github_id: int, login: str, **kw: object) -> Member:
    member = Member(tenant_id=tenant.id, github_id=github_id, login=login, role="member", **kw)
    session.add(member)
    session.commit()
    return member


def _consent(
    session: Session,
    tenant: Tenant,
    member: Member,
    scope: str = "ingestion",
    version: int = CONSENT_VERSION,
    withdrawn: bool = False,
) -> None:
    now = datetime.now(UTC)
    session.add(
        Consent(
            tenant_id=tenant.id,
            member_id=member.id,
            scope_item=scope,
            consent_version=version,
            granted_at=now,
            withdrawn_at=now if withdrawn else None,
        )
    )
    session.commit()


def _team(client: TestClient, session: Session) -> tuple[Tenant, Member]:
    """The seed has two active members, neither with a consent."""
    tenant, _ = _seed_tenant(session, SLUG, 8601)
    _login(client, SLUG)
    alice = session.exec(
        select(Member).where(Member.tenant_id == tenant.id, Member.github_id == 7001)
    ).one()
    return tenant, alice


def _members(client: TestClient) -> dict[str, int]:
    return client.get(URL).json()["analytics"]["members"]


def test_counts_active_human_members_and_their_current_activity_consent(
    client: TestClient, session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake = _install_fake_redis(monkeypatch)
    tenant, alice = _team(client, session)
    # A value cached by the version before this one has no member counts.
    fake.store[f"gpc:dashboard:v3:{tenant.id}:8"] = '{"as_of": "old"}'
    _consent(session, tenant, alice)
    _consent(session, tenant, alice, scope="pulse")  # must not count a member twice
    _consent(session, tenant, _member(session, tenant, 7101, "withdrew"), withdrawn=True)
    _consent(session, tenant, _member(session, tenant, 7102, "old"), version=CONSENT_VERSION - 1)
    _consent(session, tenant, _member(session, tenant, 7103, "pulse-only"), scope="pulse")
    _consent(session, tenant, _member(session, tenant, 7104, "ci[bot]"))
    _consent(session, tenant, _member(session, tenant, 7105, "gone", active=False))
    other, _ = _seed_tenant(session, "dash-members-other", 8701, "acme/other")
    _consent(session, other, _member(session, other, 7200, "elsewhere"))

    # alice, the seeded second member, withdrew, old and pulse-only.
    assert _members(client) == {"active_n": 5, "activity_consent_n": 1}


def test_grant_and_withdrawal_show_at_once(
    client: TestClient, session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    _install_fake_redis(monkeypatch)
    _team(client, session)
    assert _members(client) == {"active_n": 2, "activity_consent_n": 0}

    granted = client.post(f"/api/v1/tenants/{SLUG}/me/consents", json={"scope": "a"})
    assert granted.status_code == 200
    assert _members(client)["activity_consent_n"] == 1

    withdrawn = client.post(f"/api/v1/tenants/{SLUG}/me/consents/a/withdraw")
    assert withdrawn.status_code == 200
    assert _members(client)["activity_consent_n"] == 0


@pytest.mark.parametrize("through", ["direct", "sweep", "reconciliation"])
def test_a_purge_that_deactivates_a_member_clears_the_cache(
    client: TestClient, session: Session, monkeypatch: pytest.MonkeyPatch, through: str
) -> None:
    _install_fake_redis(monkeypatch)
    tenant, alice = _team(client, session)
    grant_consent(session, tenant.id, alice.id, "ingestion")
    withdraw_consent(session, tenant.id, alice.id, "ingestion")
    session.commit()
    invalidate_dashboard_cache(tenant.id)
    assert _members(client)["active_n"] == 2  # cached from here on

    if through == "reconciliation":
        # A withdrawal from before purge completion was recorded.
        row = session.exec(select(Consent).where(Consent.member_id == alice.id)).one()
        row.legacy_unreconciled = True
        session.add(row)
        session.commit()
        result = reconcile_legacy_withdrawal(
            session,
            tenant_id=tenant.id,
            consent_id=row.id,
            disposition="execute_purge",
            evidence_ref="ticket",
            operator_id="operator",
        )
        assert result["status"] == "purged"
    elif through == "direct":
        status, _ = execute_member_purge(
            session, tenant_id=tenant.id, member_id=alice.id, require_withdrawn_ingestion=True
        )
        assert status == "purged"
    else:
        assert run_retention(session)["members_purged"] == 1

    assert _members(client) == {"active_n": 1, "activity_consent_n": 0}


def test_member_counts_cost_one_query_however_many_members(
    client: TestClient, session: Session, engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    _install_fake_redis(monkeypatch)
    tenant, _ = _team(client, session)
    statements: list[str] = []
    event.listen(engine, "before_cursor_execute", lambda *args: statements.append(args[2]))

    def queries() -> int:
        invalidate_dashboard_cache(tenant.id)
        statements.clear()
        assert client.get(URL).status_code == 200
        return len(statements)

    before = queries()
    for number in range(20):
        _consent(session, tenant, _member(session, tenant, 7300 + number, f"m{number}"))

    assert queries() == before
    assert _members(client) == {"active_n": 22, "activity_consent_n": 20}
