"""PostgreSQL concurrency regression tests for retention lock ordering (#177)."""

from __future__ import annotations

import time
import uuid
from collections.abc import Generator, Sequence
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, cast

import pytest
from alembic.config import Config
from sqlalchemy import create_engine, text
from sqlalchemy.engine import URL, Engine, make_url
from sqlalchemy.exc import OperationalError
from sqlalchemy.pool import NullPool
from sqlmodel import Session, select

from alembic import command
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
from app.models import (
    AuditCheckpoint,
    AuditLog,
    Consent,
    Installation,
    Member,
    RawEvent,
    Repository,
    Tenant,
)


def _drop_disposable_database(parent_url: URL, db_name: str) -> None:
    """Terminate stray connections and drop only the test-owned disposable DB."""
    admin_engine = create_engine(
        parent_url, isolation_level="AUTOCOMMIT", poolclass=NullPool
    )
    try:
        with admin_engine.connect() as conn:
            conn.execute(
                text(
                    "SELECT pg_terminate_backend(pid) FROM pg_stat_activity "
                    "WHERE datname = :db_name AND pid <> pg_backend_pid()"
                ),
                {"db_name": db_name},
            )
            conn.execute(text(f'DROP DATABASE IF EXISTS "{db_name}"'))
    finally:
        admin_engine.dispose()


@pytest.fixture
def pg_engine(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> Generator[Engine, None, None]:
    """Provide an isolated, freshly migrated disposable PostgreSQL database per test.

    Never connects tests to application tables or runs global cleanup against
    the configured parent database.
    """
    parent_url_str = settings.database_url
    if not parent_url_str.startswith("postgresql"):
        pytest.skip("PostgreSQL DATABASE_URL not configured")
    parent_url = make_url(parent_url_str)
    probe_engine = create_engine(parent_url, poolclass=NullPool, pool_pre_ping=True)
    try:
        with probe_engine.connect() as connection:
            connection.execute(text("SELECT 1"))
    except OperationalError:
        pytest.skip("PostgreSQL is not reachable")
    finally:
        probe_engine.dispose()

    db_name = f"test_ret_{uuid.uuid4().hex[:12]}"
    isolated_url = parent_url.set(database=db_name)
    isolated_url_str = isolated_url.render_as_string(hide_password=False)
    created_db = False
    engine: Engine | None = None

    admin_engine = create_engine(
        parent_url, isolation_level="AUTOCOMMIT", poolclass=NullPool
    )
    try:
        with admin_engine.connect() as conn:
            conn.execute(text(f'CREATE DATABASE "{db_name}"'))
            created_db = True
    finally:
        admin_engine.dispose()

    try:
        monkeypatch.setattr(settings, "database_url", isolated_url_str)
        monkeypatch.setenv("DATABASE_URL", isolated_url_str)
        monkeypatch.setattr(settings, "audit_checkpoint_path", str(tmp_path))

        alembic_dir = Path(__file__).resolve().parents[1] / "alembic"
        cfg = Config()
        cfg.set_main_option("script_location", str(alembic_dir))
        command.upgrade(cfg, "head")

        engine = create_engine(
            isolated_url_str, pool_size=6, max_overflow=0, pool_pre_ping=True
        )
        with engine.connect() as check_conn:
            active_db = str(
                check_conn.execute(text("SELECT current_database()")).scalar_one()
            )
        if active_db != db_name:
            raise RuntimeError(
                f"expected isolated database {db_name!r}, connected to {active_db!r}"
            )
        yield engine
    finally:
        if engine is not None:
            engine.dispose()
        settings.database_url = parent_url_str
        if created_db:
            _drop_disposable_database(parent_url, db_name)


def _wait_for_blocker(engine: Engine, blocking_pid: int, future: object) -> bool:
    """Wait with bounded polling until another backend blocks on a lock held by blocking_pid."""
    deadline = time.monotonic() + 4.0
    with engine.connect().execution_options(isolation_level="AUTOCOMMIT") as observer:
        while time.monotonic() < deadline:
            blocked = observer.execute(
                text(
                    "SELECT pid FROM pg_stat_activity "
                    "WHERE datname = current_database() "
                    "AND wait_event_type = 'Lock' "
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


def _unique_installation_id() -> int:
    return 100_000 + (uuid.uuid4().int % 1_000_000_000)


def _assert_no_login_in_audit(audit_rows: Sequence[AuditLog], *logins: str) -> None:
    for row in audit_rows:
        for login in logins:
            assert login not in row.resource
            assert login not in row.action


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
        assert active_ingestion[0].purged_at is None
        withdrawn_first = check.exec(
            select(Consent).where(
                Consent.tenant_id == tenant_id,
                Consent.member_id == first_member_id,
                Consent.scope_item == SCOPE_INGESTION,
                Consent.withdrawn_at != None,
            )
        ).one()
        assert withdrawn_first.purged_at is None
        second_consent = check.exec(
            select(Consent).where(
                Consent.tenant_id == tenant_id,
                Consent.member_id == second_member_id,
                Consent.scope_item == SCOPE_INGESTION,
            )
        ).one()
        assert second_consent.purged_at is not None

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
        assert audit_rows[1].resource == f"member:{second_member_id}"
        _assert_no_login_in_audit(audit_rows, "pg-lock-rev-one", "pg-lock-rev-two")
        assert AuditService().verify(check, tenant_id=tenant_id)["valid"] is True


def test_pg_retention_sweep_multiple_tenants_concurrent_regrant(
    pg_engine: Engine,
) -> None:
    """Multi-tenant sweep locks globally in order and isolates unaffected tenants."""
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
            assert row.login.startswith("withdrawn-")
            consent = check.exec(
                select(Consent).where(
                    Consent.tenant_id == other_tenant,
                    Consent.member_id == mid,
                    Consent.scope_item == SCOPE_INGESTION,
                )
            ).one()
            assert consent.purged_at is not None
        purged_target = check.get(Member, target_purged)
        kept_target = check.get(Member, target_regrant)
        kept_untouched = check.get(Member, untouched_member_id)
        assert purged_target is not None and purged_target.active is False
        assert purged_target.login.startswith("withdrawn-")
        assert kept_target is not None and kept_target.active is True
        assert not kept_target.login.startswith("withdrawn-")
        assert kept_untouched is not None and kept_untouched.active is True
        assert kept_untouched.login == "pg-mt-keep-user"

        target_purged_consent = check.exec(
            select(Consent).where(
                Consent.tenant_id == target_tenant,
                Consent.member_id == target_purged,
                Consent.scope_item == SCOPE_INGESTION,
            )
        ).one()
        assert target_purged_consent.purged_at is not None
        untouched_consent = check.exec(
            select(Consent).where(
                Consent.tenant_id == untouched_tenant_id,
                Consent.member_id == untouched_member_id,
                Consent.scope_item == SCOPE_INGESTION,
            )
        ).one()
        assert untouched_consent.withdrawn_at is None
        assert untouched_consent.purged_at is None

        other_audits = check.exec(
            select(AuditLog)
            .where(AuditLog.tenant_id == other_tenant)
            .order_by(cast(Any, AuditLog.seq))
        ).all()
        assert [row.action for row in other_audits] == [
            "member.personal_data_purged",
            "member.personal_data_purged",
        ]
        assert [row.seq for row in other_audits] == [1, 2]
        assert {row.resource for row in other_audits} == {
            f"member:{mid}" for mid in other_purged
        }
        _assert_no_login_in_audit(
            other_audits, "pg-mt-a-one", "pg-mt-a-two", "pg-mt-b-one", "pg-mt-b-two"
        )

        target_audits = check.exec(
            select(AuditLog)
            .where(AuditLog.tenant_id == target_tenant)
            .order_by(cast(Any, AuditLog.seq))
        ).all()
        assert [row.action for row in target_audits] == [
            "consent.granted",
            "member.personal_data_purged",
        ]
        assert [row.seq for row in target_audits] == [1, 2]
        assert target_audits[1].resource == f"member:{target_purged}"
        _assert_no_login_in_audit(
            target_audits, "pg-mt-a-one", "pg-mt-a-two", "pg-mt-b-one", "pg-mt-b-two"
        )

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
    withdrawn_at = datetime.now(UTC) - timedelta(hours=1)
    with Session(pg_engine) as seed:
        tenant = Tenant(slug=f"pg-purge-race-{uuid.uuid4().hex[:8]}", name="pg-purge-race")
        seed.add(tenant)
        seed.flush()
        member_row = Member(
            tenant_id=tenant.id,
            github_id=17751,
            login="pg-purge-race-one",
            role="owner",
        )
        seed.add(member_row)
        seed.flush()
        seed.add(
            Consent(
                tenant_id=tenant.id,
                member_id=member_row.id,
                scope_item=SCOPE_INGESTION,
                consent_version=CONSENT_VERSION,
                granted_at=withdrawn_at - timedelta(days=1),
                withdrawn_at=withdrawn_at,
            )
        )
        tenant_id = tenant.id
        first_member_id = member_row.id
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
        assert not member.login.startswith("withdrawn-")
        all_consents = check.exec(
            select(Consent).where(
                Consent.tenant_id == tenant_id,
                Consent.member_id == first_member_id,
                Consent.scope_item == SCOPE_INGESTION,
            )
        ).all()
        active = [c for c in all_consents if c.withdrawn_at is None]
        withdrawn = [c for c in all_consents if c.withdrawn_at is not None]
        assert len(active) == 1 and active[0].purged_at is None
        assert len(withdrawn) == 1 and withdrawn[0].purged_at is None
        audit_rows = check.exec(
            select(AuditLog)
            .where(AuditLog.tenant_id == tenant_id)
            .order_by(cast(Any, AuditLog.seq))
        ).all()
        assert [row.action for row in audit_rows] == ["consent.granted"]
        assert [row.seq for row in audit_rows] == [1]
        _assert_no_login_in_audit(audit_rows, "pg-purge-race-one")
        assert AuditService().verify(check, tenant_id=tenant_id)["valid"] is True


def test_pg_retention_sweep_rollback_after_first_purge_and_retry(
    pg_engine: Engine, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Failure after the second member purge flush rolls back the entire sweep cleanly."""
    tenant_id, first_member_id, second_member_id = _seed_two_withdrawn_members(
        pg_engine, "pg-rollback", github_base=17761
    )
    now = datetime.now(UTC)
    with Session(pg_engine) as seed:
        inst = Installation(
            tenant_id=tenant_id,
            installation_id=_unique_installation_id(),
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
        assert {audit_rows[0].resource, audit_rows[1].resource} == {
            f"member:{first_member_id}",
            f"member:{second_member_id}",
        }
        assert audit_rows[2].resource == "retention"
        _assert_no_login_in_audit(audit_rows, "pg-rollback-one", "pg-rollback-two")
        verify_result = AuditService().verify(verify_session, tenant_id=tenant_id)
        assert verify_result["valid"] is True
        assert verify_result["anchor"] == "verified"


def test_pg_retention_sweep_rollback_after_audit_append_drops_anchor(
    pg_engine: Engine, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Failure during step-4 audit appends rolls back rows, checkpoints, and pending anchors."""
    withdrawn_at = datetime.now(UTC) - timedelta(hours=1)
    now = datetime.now(UTC)
    with Session(pg_engine) as seed:
        tenant = Tenant(slug=f"pg-audit-rb-{uuid.uuid4().hex[:8]}", name="pg-audit-rb")
        seed.add(tenant)
        seed.flush()
        member = Member(
            tenant_id=tenant.id,
            github_id=17771,
            login="pg-audit-rb-one",
            role="owner",
        )
        seed.add(member)
        seed.flush()
        seed.add(
            Consent(
                tenant_id=tenant.id,
                member_id=member.id,
                scope_item=SCOPE_INGESTION,
                consent_version=CONSENT_VERSION,
                granted_at=withdrawn_at - timedelta(days=1),
                withdrawn_at=withdrawn_at,
            )
        )
        inst = Installation(
            tenant_id=tenant.id,
            installation_id=_unique_installation_id(),
            account_login="sandbox-org",
        )
        seed.add(inst)
        seed.flush()
        repo = Repository(
            tenant_id=tenant.id,
            installation_id=inst.id,
            github_id=17772,
            full_name="sandbox-org/audit-rb",
        )
        seed.add(repo)
        seed.flush()
        raw_event = RawEvent(
            tenant_id=tenant.id,
            repo_id=repo.id,
            event_type="issues",
            payload_json={},
            payload_hash="a" * 64,
            received_at=now - timedelta(days=45),
        )
        seed.add(raw_event)
        tenant_id = tenant.id
        member_id = member.id
        raw_event_id = raw_event.id
        seed.commit()

    real_append = AuditService.append

    def fail_on_retention_run(
        self: AuditService, *args: object, **kwargs: object
    ) -> object:
        if kwargs.get("tenant_id") == tenant_id and kwargs.get("action") == "retention.run":
            raise RuntimeError("injected failure during retention audit")
        return real_append(self, *args, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(AuditService, "append", fail_on_retention_run)
    with (
        Session(pg_engine) as failing_sweep,
        pytest.raises(RuntimeError, match="injected failure during retention audit"),
    ):
        run_retention(failing_sweep, now=now)

    anchor_file = tmp_path / f"{tenant_id}.json"
    assert not anchor_file.exists()

    with Session(pg_engine) as check:
        assert check.get(RawEvent, raw_event_id) is not None
        still = check.get(Member, member_id)
        assert still is not None and still.active is True
        assert still.login == "pg-audit-rb-one"
        consent = check.exec(
            select(Consent).where(
                Consent.tenant_id == tenant_id,
                Consent.member_id == member_id,
                Consent.scope_item == SCOPE_INGESTION,
            )
        ).one()
        assert consent.purged_at is None
        assert (
            check.exec(select(AuditLog).where(AuditLog.tenant_id == tenant_id)).all()
            == []
        )
        assert (
            check.exec(
                select(AuditCheckpoint).where(AuditCheckpoint.tenant_id == tenant_id)
            ).all()
            == []
        )

    monkeypatch.setattr(AuditService, "append", real_append)
    with Session(pg_engine) as retry_sweep:
        counts = run_retention(retry_sweep, now=now)
    assert counts["raw_events_deleted"] == 1
    assert counts["members_purged"] == 1
    assert anchor_file.exists()

    with Session(pg_engine) as verify_session:
        assert verify_session.get(RawEvent, raw_event_id) is None
        audit_rows = verify_session.exec(
            select(AuditLog)
            .where(AuditLog.tenant_id == tenant_id)
            .order_by(cast(Any, AuditLog.seq))
        ).all()
        assert [row.action for row in audit_rows] == [
            "member.personal_data_purged",
            "retention.run",
        ]
        assert [row.seq for row in audit_rows] == [1, 2]
        _assert_no_login_in_audit(audit_rows, "pg-audit-rb-one")
        verify_result = AuditService().verify(verify_session, tenant_id=tenant_id)
        assert verify_result["valid"] is True
        assert verify_result["anchor"] == "verified"
