"""PostgreSQL-only audit chain regression tests for #181.

These run when ``DATABASE_URL`` points at a reachable PostgreSQL database
(as in CI, after ``alembic upgrade head``); locally without PostgreSQL they
skip instead of failing. All other audit tests cover the SQLite path.
"""

from __future__ import annotations

import json
import threading
import uuid
from collections.abc import Generator
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine
from sqlalchemy.exc import OperationalError
from sqlmodel import Session, select

from app.audit.service import (
    CHECKPOINT_EVERY,
    GENESIS,
    AuditIntegrityError,
    AuditService,
    entry_digest,
)
from app.auth.session import SessionData, create_session_token
from app.consents.service import CONSENT_VERSION, SCOPE_INGESTION, SCOPE_PULSE
from app.core.config import settings
from app.db import get_session
from app.ingestion.retention import purge_member_personal_data
from app.main import app
from app.models import (
    AuditCheckpoint,
    AuditLog,
    Consent,
    Member,
    Tenant,
)


@pytest.fixture
def pg_engine() -> Generator[Engine, None, None]:
    url = settings.database_url
    if not url.startswith("postgresql"):
        pytest.skip("PostgreSQL DATABASE_URL not configured")
    engine = create_engine(url, pool_pre_ping=True)
    try:
        with engine.connect() as connection:
            connection.execute(text("SELECT 1"))
    except OperationalError:
        engine.dispose()
        pytest.skip("PostgreSQL is not reachable")
    yield engine
    engine.dispose()


def _new_tenant(engine: Engine, prefix: str) -> tuple[uuid.UUID, str]:
    slug = f"{prefix}-{uuid.uuid4().hex[:10]}"
    with Session(engine) as session:
        tenant = Tenant(slug=slug, name=slug)
        session.add(tenant)
        session.commit()
        session.refresh(tenant)
        return tenant.id, slug


def test_pg_forced_2_1_3_order_and_later_append(
    pg_engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    tenant_id, _slug = _new_tenant(pg_engine, "pg-213")
    service = AuditService(secret="test-secret")
    fixed = datetime(2026, 12, 20, 4, 58, 27, 958775, tzinfo=UTC)
    actions = ("member.personal_data_purged", "consent.granted", "pulse.submitted")
    ids = [uuid.UUID(int=5002), uuid.UUID(int=5001), uuid.UUID(int=5003)]
    prev_hash = GENESIS
    rows: list[dict[str, object]] = []
    for seq, (entry_id, action) in enumerate(zip(ids, actions, strict=True), start=1):
        digest = entry_digest(
            prev_hash=prev_hash,
            timestamp=fixed,
            tenant_id=tenant_id,
            actor_hash=service.actor_hash("system:test"),
            action=action,
            resource="forced",
            request_hash=service.request_hash({}),
        )
        rows.append(
            {
                "id": entry_id,
                "tenant_id": tenant_id,
                "seq": seq,
                "actor_hash": service.actor_hash("system:test"),
                "action": action,
                "resource": "forced",
                "request_hash": service.request_hash({}),
                "prev_hash": prev_hash,
                "entry_hash": digest,
                "created_at": fixed,
            }
        )
        prev_hash = digest

    with Session(pg_engine) as session:
        session.execute(AuditLog.__table__.insert(), rows)
        session.execute(
            AuditCheckpoint.__table__.insert(),
            [
                {
                    "id": uuid.UUID(int=6001),
                    "tenant_id": tenant_id,
                    "upto_entry_id": ids[2],
                    "hash": rows[2]["entry_hash"],
                    "created_at": fixed,
                }
            ],
        )
        session.commit()
        verified = service.verify(session, tenant_id=tenant_id)
        assert verified["valid"] is True
        assert verified["checked_entries"] == 3

        monkeypatch.setattr(
            "app.audit.service.utcnow", lambda: fixed + timedelta(seconds=10)
        )
        late = service.append(
            session,
            tenant_id=tenant_id,
            actor_id="system:test",
            action="late",
            resource="forced",
        )
        session.commit()
        assert late.seq == 4
        assert service.verify(session, tenant_id=tenant_id)["checked_entries"] == 4


def test_pg_concurrent_same_tenant_appends_serialize(
    pg_engine: Engine, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings, "audit_checkpoint_path", str(tmp_path))
    tenant_id, _slug = _new_tenant(pg_engine, "pg-same")
    service = AuditService(secret="test-secret")
    rounds = 10

    for round_no in range(rounds):
        barrier = threading.Barrier(2)
        errors: list[BaseException] = []

        def worker(
            slot: int,
            round_no: int = round_no,
            errors: list[BaseException] = errors,
            barrier: threading.Barrier = barrier,
        ) -> None:
            try:
                with Session(pg_engine) as session:
                    barrier.wait(timeout=20)
                    service.append(
                        session,
                        tenant_id=tenant_id,
                        actor_id=f"pg:{slot}",
                        action="concurrent",
                        resource=f"round:{round_no}",
                    )
                    session.commit()
            except BaseException as exc:  # noqa: BLE001 - surfaced below
                errors.append(exc)

        threads = [
            threading.Thread(target=worker, args=(slot,)) for slot in range(2)
        ]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=40)
        assert not any(thread.is_alive() for thread in threads)
        assert errors == []

    with Session(pg_engine) as session:
        entries = session.exec(
            select(AuditLog)
            .where(AuditLog.tenant_id == tenant_id)
            .order_by(AuditLog.seq)
        ).all()
        assert [entry.seq for entry in entries] == list(range(1, 21))
        result = service.verify(session, tenant_id=tenant_id)
        assert result["valid"] is True
        assert result["checked_entries"] == 20


def test_pg_concurrent_different_tenants_do_not_conflict(
    pg_engine: Engine, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings, "audit_checkpoint_path", str(tmp_path))
    tenant_ids = [
        _new_tenant(pg_engine, "pg-diff-a")[0],
        _new_tenant(pg_engine, "pg-diff-b")[0],
    ]
    service = AuditService(secret="test-secret")
    rounds = 10

    for round_no in range(rounds):
        barrier = threading.Barrier(2)
        errors: list[BaseException] = []

        def worker(
            slot: int,
            round_no: int = round_no,
            errors: list[BaseException] = errors,
            barrier: threading.Barrier = barrier,
        ) -> None:
            try:
                with Session(pg_engine) as session:
                    barrier.wait(timeout=20)
                    service.append(
                        session,
                        tenant_id=tenant_ids[slot],
                        actor_id=f"pg:{slot}",
                        action="concurrent",
                        resource=f"round:{round_no}",
                    )
                    session.commit()
            except BaseException as exc:  # noqa: BLE001 - surfaced below
                errors.append(exc)

        threads = [
            threading.Thread(target=worker, args=(slot,)) for slot in range(2)
        ]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=40)
        assert not any(thread.is_alive() for thread in threads)
        assert errors == []

    with Session(pg_engine) as session:
        for tenant_id in tenant_ids:
            entries = session.exec(
                select(AuditLog)
                .where(AuditLog.tenant_id == tenant_id)
                .order_by(AuditLog.seq)
            ).all()
            assert [entry.seq for entry in entries] == list(range(1, rounds + 1))
            assert service.verify(session, tenant_id=tenant_id)["valid"] is True


def test_pg_checkpoint_at_row_1000_anchors_true_tip(
    pg_engine: Engine, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings, "audit_checkpoint_path", str(tmp_path))
    fixed = datetime(2026, 12, 20, 4, 58, 27, 958775, tzinfo=UTC)
    monkeypatch.setattr("app.audit.service.utcnow", lambda: fixed)
    tenant_id, _slug = _new_tenant(pg_engine, "pg-1000")
    service = AuditService(secret="test-secret")
    anchor_file = tmp_path / f"{tenant_id}.json"

    with Session(pg_engine) as session:
        last: AuditLog | None = None
        for index in range(1, CHECKPOINT_EVERY + 1):
            last = service.append(
                session,
                tenant_id=tenant_id,
                actor_id="system:test",
                action=f"tick-{index}",
                resource="row",
            )
        assert last is not None and last.seq == CHECKPOINT_EVERY
        assert not anchor_file.exists()
        session.commit()
        assert anchor_file.exists()

        checkpoints = session.exec(
            select(AuditCheckpoint).where(AuditCheckpoint.tenant_id == tenant_id)
        ).all()
        seq_by_id = {
            entry.id: entry.seq
            for entry in session.exec(
                select(AuditLog).where(AuditLog.tenant_id == tenant_id)
            ).all()
        }
        assert sorted(seq_by_id[cp.upto_entry_id] for cp in checkpoints) == [
            1,
            CHECKPOINT_EVERY,
        ]
        tip_checkpoint = next(cp for cp in checkpoints if cp.upto_entry_id == last.id)
        anchor = json.loads(anchor_file.read_text(encoding="utf-8"))
        assert anchor["checkpoint_id"] == str(tip_checkpoint.id)
        result = service.verify(session, tenant_id=tenant_id)
        assert result["valid"] is True
        assert result["checked_entries"] == CHECKPOINT_EVERY
        assert result["anchor"] == "verified"


def test_pg_rollback_anchor_and_savepoint_retry(
    pg_engine: Engine, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings, "audit_checkpoint_path", str(tmp_path))
    tenant_id, _slug = _new_tenant(pg_engine, "pg-rollback")
    service = AuditService(secret="test-secret")
    anchor_file = tmp_path / f"{tenant_id}.json"

    with Session(pg_engine) as session:
        service.append(
            session,
            tenant_id=tenant_id,
            actor_id="system:test",
            action="first",
            resource="repo",
        )
        assert not anchor_file.exists()
        session.rollback()
        assert not anchor_file.exists()
        assert (
            session.exec(
                select(AuditLog).where(AuditLog.tenant_id == tenant_id)
            ).all()
            == []
        )

        service.append(
            session,
            tenant_id=tenant_id,
            actor_id="system:test",
            action="first",
            resource="repo",
        )
        session.commit()
        assert anchor_file.exists()
        assert service.verify(session, tenant_id=tenant_id)["valid"] is True

        pending = Tenant(slug=f"pg-caller-{uuid.uuid4().hex[:10]}", name="Caller")
        session.add(pending)
        session.flush()
        monkeypatch.setattr(service, "_tip", lambda _session, _tenant_id: None)
        with pytest.raises(AuditIntegrityError):
            service.append(
                session,
                tenant_id=tenant_id,
                actor_id="system:test",
                action="conflict",
                resource="repo",
            )
        assert session.get(Tenant, pending.id) is not None
        session.commit()
        assert service.verify(session, tenant_id=tenant_id)["valid"] is True


def test_pg_purge_regrant_pulse_flow_keeps_chain_valid(
    pg_engine: Engine, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings, "audit_checkpoint_path", str(tmp_path))
    tenant_id, slug = _new_tenant(pg_engine, "pg-flow")
    github_id = 7771
    with Session(pg_engine) as session:
        member = Member(
            tenant_id=tenant_id, github_id=github_id, login="alice", role="member"
        )
        session.add(member)
        session.flush()
        for scope in (SCOPE_INGESTION, SCOPE_PULSE):
            session.add(
                Consent(
                    tenant_id=tenant_id,
                    member_id=member.id,
                    scope_item=scope,
                    consent_version=CONSENT_VERSION,
                )
            )
        session.commit()
        session.refresh(member)
        member_id = member.id

    service = AuditService()

    def override_session() -> Generator[Session, None, None]:
        with Session(pg_engine) as session:
            yield session

    with Session(pg_engine) as session:
        purge_member_personal_data(
            session, tenant_id=tenant_id, member_id=member_id
        )
        assert service.verify(session, tenant_id=tenant_id)["valid"] is True

    app.dependency_overrides[get_session] = override_session
    try:
        with TestClient(app) as client:
            token = create_session_token(
                SessionData(
                    github_id=github_id,
                    login="alice",
                    tenant_slug=slug,
                    role="member",
                )
            )
            client.cookies.set("gpc_session", token)
            for scope in (SCOPE_INGESTION, SCOPE_PULSE):
                response = client.post(
                    f"/api/v1/tenants/{slug}/me/consents",
                    json={"scope": scope},
                )
                assert response.status_code == 200
                assert response.json()["granted"] is True
                with Session(pg_engine) as session:
                    assert service.verify(session, tenant_id=tenant_id)["valid"] is True

            response = client.post(
                f"/api/v1/tenants/{slug}/pulse/responses",
                json={"satisfaction": 4, "learning": 4, "support": 4},
            )
            assert response.status_code == 201
            with Session(pg_engine) as session:
                result = service.verify(session, tenant_id=tenant_id)
                assert result["valid"] is True
                rows = session.exec(
                    select(AuditLog)
                    .where(AuditLog.tenant_id == tenant_id)
                    .order_by(AuditLog.seq)
                ).all()
                assert [row.action for row in rows] == [
                    "member.personal_data_purged",
                    "consent.granted",
                    "consent.granted",
                    "pulse.submitted",
                ]
                assert [row.seq for row in rows] == [1, 2, 3, 4]
    finally:
        app.dependency_overrides.clear()
