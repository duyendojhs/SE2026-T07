"""PostgreSQL concurrency regression tests for retention lock ordering (#177)."""

from __future__ import annotations

import time
import uuid
from collections.abc import Generator
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, cast

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine
from sqlalchemy.exc import OperationalError
from sqlmodel import Session, select

from app.audit.service import AuditService
from app.consents.service import (
    CONSENT_VERSION,
    SCOPE_CONTRIBUTION_MAP,
    SCOPE_INGESTION,
    grant_consent,
)
from app.core.config import settings
from app.ingestion import retention as retention_module
from app.ingestion.retention import execute_member_purge, run_retention
from app.models import AuditLog, Consent, Installation, Member, RawEvent, Repository, Tenant


@pytest.fixture
def pg_engine() -> Generator[Engine, None, None]:
    url = settings.database_url
    if not url.startswith("postgresql"):
        pytest.skip("PostgreSQL DATABASE_URL not configured")
    engine = create_engine(url, pool_size=6, max_overflow=0, pool_pre_ping=True)
    try:
        with engine.connect() as connection:
            connection.execute(text("SELECT 1"))
    except OperationalError:
        engine.dispose()
        pytest.skip("PostgreSQL is not reachable")
    yield engine
    engine.dispose()


def _wait_for_blocker(engine: Engine, blocking_pid: int, future: object) -> bool:
    """Wait with bounded polling until another backend blocks on blocking_pid."""
    deadline = time.monotonic() + 4.0
    with engine.connect() as observer:
        while time.monotonic() < deadline:
            blocked = observer.execute(
                text(
                    "SELECT pid FROM pg_stat_activity "
                    "WHERE datname = current_database() "
                    "AND :pid = ANY(pg_blocking_pids(pid))"
                ),
                {"pid": blocking_pid},
            ).fetchone()
            if blocked is not None:
                return True
            if getattr(future, "done", lambda: False)():
                return False
            time.sleep(0.015)
    return False


def _seed_two_withdrawn_members(
    engine: Engine, prefix: str, *, github_base: int
) -> tuple[uuid.UUID, uuid.UUID, uuid.UUID]:
    withdrawn_at = datetime.now(UTC) - timedelta(hours=1)
    granted_at = withdrawn_at - timedelta(days=1)
    with Session(engine) as session:
        tenant = Tenant(slug=f"{prefix}-{uuid.uuid4().hex[:8]}", name=prefix)
        session.add(tenant)
        session.flush()
        first = Member(
            tenant_id=tenant.id,
            github_id=github_base,
            login=f"{prefix}-one",
            role="owner",
        )
        second = Member(
            tenant_id=tenant.id,
            github_id=github_base + 1,
            login=f"{prefix}-two",
            role="member",
        )
        session.add_all([first, second])
        session.flush()
        for member in (first, second):
            session.add(
                Consent(
                    tenant_id=tenant.id,
                    member_id=member.id,
                    scope_item=SCOPE_INGESTION,
                    consent_version=CONSENT_VERSION,
                    granted_at=granted_at,
                    withdrawn_at=withdrawn_at,
                )
            )
        session.commit()
        ordered = sorted([first.id, second.id])
        return tenant.id, ordered[0], ordered[1]


def test_pg_retention_sweep_and_concurrent_regrant_do_not_deadlock(
    pg_engine: Engine,
) -> None:
    """Reproduces the #180 40P01 cycle and verifies deterministic completion."""
    tenant_id, first_member_id, second_member_id = _seed_two_withdrawn_members(
        pg_engine, "pg-lock-order", github_base=17701
    )

    with Session(pg_engine) as grant_session, ThreadPoolExecutor(max_workers=1) as pool:
        grant_session.execute(text("SET LOCAL lock_timeout = '6s'"))
        grant_pid = int(
            grant_session.execute(text("SELECT pg_backend_pid()")).scalar_one()
        )
        _consent, created = grant_consent(
            grant_session, tenant_id, second_member_id, SCOPE_INGESTION
        )
        assert created is True

        def sweep_job() -> dict[str, int]:
            with Session(pg_engine) as sweep_session:
                sweep_session.execute(text("SET LOCAL lock_timeout = '6s'"))
                return run_retention(sweep_session)

        future = pool.submit(sweep_job)
        overlap_observed = _wait_for_blocker(pg_engine, grant_pid, future)

        AuditService().append(
            grant_session,
            tenant_id=tenant_id,
            actor_id="fixture:regrant",
            action="consent.granted",
            resource=f"consent:{SCOPE_INGESTION}",
            request_payload={"scope": SCOPE_INGESTION, "version": CONSENT_VERSION},
        )
        grant_session.commit()
        sweep_counts = future.result(timeout=15)

    assert overlap_observed is True
    assert sweep_counts["members_purged"] == 1

    with Session(pg_engine) as check:
        first_member = check.get(Member, first_member_id)
        second_member = check.get(Member, second_member_id)
        assert first_member is not None and first_member.active is False
        assert first_member.login.startswith("withdrawn-")
        assert second_member is not None and second_member.active is True
        assert not second_member.login.startswith("withdrawn-")

        first_consents = check.exec(
            select(Consent).where(
                Consent.tenant_id == tenant_id,
                Consent.member_id == first_member_id,
                Consent.scope_item == SCOPE_INGESTION,
            )
        ).all()
        assert len(first_consents) == 1
        assert first_consents[0].purged_at is not None

        second_consents = check.exec(
            select(Consent).where(
                Consent.tenant_id == tenant_id,
                Consent.member_id == second_member_id,
                Consent.scope_item == SCOPE_INGESTION,
            )
        ).all()
        active_second = [c for c in second_consents if c.withdrawn_at is None]
        withdrawn_second = [c for c in second_consents if c.withdrawn_at is not None]
        assert len(active_second) == 1
        assert active_second[0].purged_at is None
        assert len(withdrawn_second) == 1
        assert withdrawn_second[0].purged_at is None

        audit_rows = check.exec(
            select(AuditLog)
            .where(AuditLog.tenant_id == tenant_id)
            .order_by(cast(Any, AuditLog.seq))
        ).all()
        assert [row.action for row in audit_rows] == [
            "consent.granted",
            "member.personal_data_purged",
        ]
        assert [row.seq for row in audit_rows] == [1, 2]
        assert AuditService().verify(check, tenant_id=tenant_id)["valid"] is True


def test_pg_retention_sweep_and_regrant_reversed_member_order(
    pg_engine: Engine,
) -> None:
    """Re-granting the smaller UUID member while the larger is purged stays deadlock-free."""
    tenant_id, first_member_id, second_member_id = _seed_two_withdrawn_members(
        pg_engine, "pg-lock-rev", github_base=17711
    )
    with Session(pg_engine) as seed:
        seed.add(
            Consent(
                tenant_id=tenant_id,
                member_id=first_member_id,
                scope_item=SCOPE_CONTRIBUTION_MAP,
                consent_version=CONSENT_VERSION,
            )
        )
        seed.commit()

    with Session(pg_engine) as grant_session, ThreadPoolExecutor(max_workers=1) as pool:
        grant_session.execute(text("SET LOCAL lock_timeout = '6s'"))
        grant_pid = int(
            grant_session.execute(text("SELECT pg_backend_pid()")).scalar_one()
        )
        _consent, created = grant_consent(
            grant_session, tenant_id, first_member_id, SCOPE_INGESTION
        )
        assert created is True

        def sweep_job() -> dict[str, int]:
            with Session(pg_engine) as sweep_session:
                sweep_session.execute(text("SET LOCAL lock_timeout = '6s'"))
                return run_retention(sweep_session)

        future = pool.submit(sweep_job)
        overlap_observed = _wait_for_blocker(pg_engine, grant_pid, future)

        AuditService().append(
            grant_session,
            tenant_id=tenant_id,
            actor_id="fixture:regrant-first",
            action="consent.granted",
            resource=f"consent:{SCOPE_INGESTION}",
            request_payload={"scope": SCOPE_INGESTION, "version": CONSENT_VERSION},
        )
        grant_session.commit()
        sweep_counts = future.result(timeout=15)

    assert overlap_observed is True
    assert sweep_counts["members_purged"] == 1

    with Session(pg_engine) as check:
        first_member = check.get(Member, first_member_id)
        second_member = check.get(Member, second_member_id)
        assert first_member is not None and first_member.active is True
        assert not first_member.login.startswith("withdrawn-")
        assert second_member is not None and second_member.active is False
        assert second_member.login.startswith("withdrawn-")

        unrelated = check.exec(
            select(Consent).where(
                Consent.tenant_id == tenant_id,
                Consent.member_id == first_member_id,
                Consent.scope_item == SCOPE_CONTRIBUTION_MAP,
            )
        ).one()
        assert unrelated.withdrawn_at is None
        assert unrelated.purged_at is None

        active_ingestion = check.exec(
            select(Consent).where(
                Consent.tenant_id == tenant_id,
                Consent.member_id == first_member_id,
                Consent.scope_item == SCOPE_INGESTION,
                Consent.withdrawn_at == None,
            )
        ).all()
        assert len(active_ingestion) == 1
        assert AuditService().verify(check, tenant_id=tenant_id)["valid"] is True


def test_pg_retention_sweep_multiple_tenants_concurrent_regrant(
    pg_engine: Engine,
) -> None:
    """Multi-tenant sweep locks globally in order and isolates unaffected tenants."""
    # Settle any pending rows from earlier tests so exact sweep counts stay deterministic.
    with Session(pg_engine) as prep:
        run_retention(prep)

    t1_id, t1_first, t1_second = _seed_two_withdrawn_members(
        pg_engine, "pg-mt-a", github_base=17721
    )
    t2_id, t2_first, t2_second = _seed_two_withdrawn_members(
        pg_engine, "pg-mt-b", github_base=17731
    )
    with Session(pg_engine) as seed:
        untouched = Tenant(slug=f"pg-mt-keep-{uuid.uuid4().hex[:8]}", name="keep")
        seed.add(untouched)
        seed.flush()
        untouched_member = Member(
            tenant_id=untouched.id,
            github_id=17741,
            login="pg-mt-keep-user",
            role="owner",
        )
        seed.add(untouched_member)
        seed.flush()
        seed.add(
            Consent(
                tenant_id=untouched.id,
                member_id=untouched_member.id,
                scope_item=SCOPE_INGESTION,
                consent_version=CONSENT_VERSION,
            )
        )
        untouched_tenant_id = untouched.id
        untouched_member_id = untouched_member.id
        seed.commit()

    # Target the higher-UUID tenant so the sweep locks tenant_a members before blocking.
    if str(t1_id) > str(t2_id):
        target_tenant, target_regrant, target_purged = t1_id, t1_second, t1_first
        other_tenant, other_purged = t2_id, (t2_first, t2_second)
    else:
        target_tenant, target_regrant, target_purged = t2_id, t2_second, t2_first
        other_tenant, other_purged = t1_id, (t1_first, t1_second)

    with Session(pg_engine) as grant_session, ThreadPoolExecutor(max_workers=1) as pool:
        grant_session.execute(text("SET LOCAL lock_timeout = '6s'"))
        grant_pid = int(
            grant_session.execute(text("SELECT pg_backend_pid()")).scalar_one()
        )
        _consent, created = grant_consent(
            grant_session, target_tenant, target_regrant, SCOPE_INGESTION
        )
        assert created is True

        def sweep_job() -> dict[str, int]:
            with Session(pg_engine) as sweep_session:
                sweep_session.execute(text("SET LOCAL lock_timeout = '6s'"))
                return run_retention(sweep_session)

        future = pool.submit(sweep_job)
        overlap_observed = _wait_for_blocker(pg_engine, grant_pid, future)

        AuditService().append(
            grant_session,
            tenant_id=target_tenant,
            actor_id="fixture:mt-regrant",
            action="consent.granted",
            resource=f"consent:{SCOPE_INGESTION}",
            request_payload={"scope": SCOPE_INGESTION, "version": CONSENT_VERSION},
        )
        grant_session.commit()
        sweep_counts = future.result(timeout=15)

    assert overlap_observed is True
    assert sweep_counts["members_purged"] == 3

    with Session(pg_engine) as check:
        for mid in other_purged:
            row = check.get(Member, mid)
            assert row is not None and row.active is False
        purged_target = check.get(Member, target_purged)
        kept_target = check.get(Member, target_regrant)
        kept_untouched = check.get(Member, untouched_member_id)
        assert purged_target is not None and purged_target.active is False
        assert kept_target is not None and kept_target.active is True
        assert kept_untouched is not None and kept_untouched.active is True
        assert kept_untouched.login == "pg-mt-keep-user"

        assert AuditService().verify(check, tenant_id=other_tenant)["valid"] is True
        assert AuditService().verify(check, tenant_id=target_tenant)["valid"] is True
        assert (
            check.exec(
                select(AuditLog).where(AuditLog.tenant_id == untouched_tenant_id)
            ).all()
            == []
        )


def test_pg_concurrent_purge_job_preserves_regrant(pg_engine: Engine) -> None:
    """A standalone purge overlapping a re-grant blocks cleanly and skips purge."""
    tenant_id, first_member_id, _second_member_id = _seed_two_withdrawn_members(
        pg_engine, "pg-purge-race", github_base=17751
    )

    with Session(pg_engine) as grant_session, ThreadPoolExecutor(max_workers=1) as pool:
        grant_session.execute(text("SET LOCAL lock_timeout = '6s'"))
        grant_pid = int(
            grant_session.execute(text("SELECT pg_backend_pid()")).scalar_one()
        )
        _consent, created = grant_consent(
            grant_session, tenant_id, first_member_id, SCOPE_INGESTION
        )
        assert created is True

        def purge_job() -> tuple[str, dict[str, int]]:
            with Session(pg_engine) as purge_session:
                purge_session.execute(text("SET LOCAL lock_timeout = '6s'"))
                return execute_member_purge(
                    purge_session,
                    tenant_id=tenant_id,
                    member_id=first_member_id,
                    require_withdrawn_ingestion=True,
                    allow_multiple_pending=False,
                )

        future = pool.submit(purge_job)
        overlap_observed = _wait_for_blocker(pg_engine, grant_pid, future)

        AuditService().append(
            grant_session,
            tenant_id=tenant_id,
            actor_id="fixture:purge-race",
            action="consent.granted",
            resource=f"consent:{SCOPE_INGESTION}",
            request_payload={"scope": SCOPE_INGESTION, "version": CONSENT_VERSION},
        )
        grant_session.commit()
        status, counts = future.result(timeout=15)

    assert overlap_observed is True
    assert status == "skipped_regranted"
    assert counts == {
        "pulse_deleted": 0,
        "logins_anonymized": 0,
        "consents_withdrawn": 0,
    }

    with Session(pg_engine) as check:
        member = check.get(Member, first_member_id)
        assert member is not None and member.active is True
        active = check.exec(
            select(Consent).where(
                Consent.tenant_id == tenant_id,
                Consent.member_id == first_member_id,
                Consent.scope_item == SCOPE_INGESTION,
                Consent.withdrawn_at == None,
            )
        ).all()
        assert len(active) == 1
        assert [
            row.action
            for row in check.exec(
                select(AuditLog)
                .where(AuditLog.tenant_id == tenant_id)
                .order_by(cast(Any, AuditLog.seq))
            ).all()
        ] == ["consent.granted"]
        assert AuditService().verify(check, tenant_id=tenant_id)["valid"] is True


def test_pg_retention_sweep_rollback_after_first_purge_and_retry(
    pg_engine: Engine, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Failure after the first member purge rolls back the entire sweep cleanly."""
    # Settle any pending rows from earlier tests so exact sweep counts stay deterministic.
    with Session(pg_engine) as prep:
        run_retention(prep)

    monkeypatch.setattr(settings, "audit_checkpoint_path", str(tmp_path))
    tenant_id, first_member_id, second_member_id = _seed_two_withdrawn_members(
        pg_engine, "pg-rollback", github_base=17761
    )
    now = datetime.now(UTC)
    with Session(pg_engine) as seed:
        inst = Installation(
            tenant_id=tenant_id,
            installation_id=17761,
            account_login="sandbox-org",
        )
        seed.add(inst)
        seed.flush()
        repo = Repository(
            tenant_id=tenant_id,
            installation_id=inst.id,
            github_id=17762,
            full_name="sandbox-org/repo",
        )
        seed.add(repo)
        seed.flush()
        raw_event = RawEvent(
            tenant_id=tenant_id,
            repo_id=repo.id,
            event_type="issues",
            payload_json={},
            payload_hash="f" * 64,
            received_at=now - timedelta(days=45),
        )
        seed.add(raw_event)
        raw_event_id = raw_event.id
        seed.commit()

    real_purge = retention_module.execute_member_purge
    calls = 0

    def fail_on_second(
        session: Session, **kwargs: object
    ) -> tuple[str, dict[str, int]]:
        nonlocal calls
        result = real_purge(session, **kwargs)  # type: ignore[arg-type]
        if kwargs.get("tenant_id") == tenant_id:
            calls += 1
            if calls == 2:
                raise RuntimeError("injected failure after second purge flush")
        return result

    monkeypatch.setattr(retention_module, "execute_member_purge", fail_on_second)
    with (
        Session(pg_engine) as failing_sweep,
        pytest.raises(RuntimeError, match="injected failure"),
    ):
        run_retention(failing_sweep, now=now)

    anchor_file = tmp_path / f"{tenant_id}.json"
    assert not anchor_file.exists()

    # Fresh session must observe zero partially committed retention or purge effects.
    with Session(pg_engine) as check:
        assert check.get(RawEvent, raw_event_id) is not None
        for mid in (first_member_id, second_member_id):
            member = check.get(Member, mid)
            assert member is not None and member.active is True
            assert not member.login.startswith("withdrawn-")
            consent = check.exec(
                select(Consent).where(
                    Consent.tenant_id == tenant_id,
                    Consent.member_id == mid,
                    Consent.scope_item == SCOPE_INGESTION,
                )
            ).one()
            assert consent.purged_at is None
        assert (
            check.exec(select(AuditLog).where(AuditLog.tenant_id == tenant_id)).all()
            == []
        )

    # Restore normal purge execution and retry; duplicate execution must be a no-op.
    monkeypatch.setattr(retention_module, "execute_member_purge", real_purge)
    with Session(pg_engine) as retry_sweep:
        counts = run_retention(retry_sweep, now=now)
    assert counts["raw_events_deleted"] == 1
    assert counts["members_purged"] == 2
    assert anchor_file.exists()

    with Session(pg_engine) as duplicate_sweep:
        second_counts = run_retention(duplicate_sweep, now=now)
    assert all(value == 0 for value in second_counts.values())

    with Session(pg_engine) as verify_session:
        assert verify_session.get(RawEvent, raw_event_id) is None
        for mid in (first_member_id, second_member_id):
            member = verify_session.get(Member, mid)
            assert member is not None and member.active is False
            assert member.login.startswith("withdrawn-")
            consent = verify_session.exec(
                select(Consent).where(
                    Consent.tenant_id == tenant_id,
                    Consent.member_id == mid,
                    Consent.scope_item == SCOPE_INGESTION,
                )
            ).one()
            assert consent.purged_at is not None

        audit_rows = verify_session.exec(
            select(AuditLog)
            .where(AuditLog.tenant_id == tenant_id)
            .order_by(cast(Any, AuditLog.seq))
        ).all()
        assert [row.action for row in audit_rows] == [
            "member.personal_data_purged",
            "member.personal_data_purged",
            "retention.run",
        ]
        assert [row.seq for row in audit_rows] == [1, 2, 3]
        verify_result = AuditService().verify(verify_session, tenant_id=tenant_id)
        assert verify_result["valid"] is True
        assert verify_result["anchor"] == "verified"
