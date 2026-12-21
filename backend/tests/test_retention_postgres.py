"""PostgreSQL concurrency regression tests for retention lock ordering (#177)."""

from __future__ import annotations

import time
import uuid
from collections.abc import Generator
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine
from sqlalchemy.exc import OperationalError
from sqlmodel import Session, select

from app.audit.service import AuditService
from app.consents.service import CONSENT_VERSION, SCOPE_INGESTION, grant_consent
from app.core.config import settings
from app.ingestion.retention import run_retention
from app.models import AuditLog, Consent, Member, Tenant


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
            .order_by(AuditLog.seq)
        ).all()
        assert [row.action for row in audit_rows] == [
            "consent.granted",
            "member.personal_data_purged",
        ]
        assert [row.seq for row in audit_rows] == [1, 2]
        assert AuditService().verify(check, tenant_id=tenant_id)["valid"] is True
