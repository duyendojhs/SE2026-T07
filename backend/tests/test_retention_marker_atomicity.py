"""Atomicity, rollback, key-failure, and PG16 concurrency tests for purge markers (#177)."""

from __future__ import annotations

import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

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
    SCOPE_INGESTION,
    grant_consent,
    withdraw_consent,
)
from app.core.config import settings
from app.ingestion import retention as retention_module
from app.ingestion.privacy import (
    WithdrawalMarkerKeyError,
    compute_login_marker_hmac,
    compute_marker_key_fingerprint,
)
from app.ingestion.retention import (
    execute_member_purge,
    purge_member_personal_data,
    reconcile_legacy_withdrawal,
    run_retention,
)
from app.models import (
    AuditLog,
    Consent,
    Issue,
    Member,
    PulseResponse,
    Repository,
    Tenant,
    WithdrawalLoginMarker,
)

KEY_V1 = "synthetic-atomicity-key-v1-disposable"
KEY_V2 = "synthetic-atomicity-key-v2-disposable"


def _set_marker_key(
    monkeypatch: pytest.MonkeyPatch,
    *,
    secret: str | None = KEY_V1,
    key_id: str = "v1",
    previous: str | None = None,
) -> None:
    monkeypatch.setattr(settings, "withdrawal_marker_hmac_secret", secret)
    monkeypatch.setattr(settings, "withdrawal_marker_key_id", key_id)
    monkeypatch.setattr(settings, "withdrawal_marker_previous_secrets", previous)


def _seed_member_with_issue(
    session: Session,
    *,
    slug: str,
    github_id: int,
    login: str,
    repo_github_id: int,
    issue_github_id: int,
) -> tuple[Tenant, Member]:
    tenant = Tenant(slug=slug, name=slug.upper())
    session.add(tenant)
    session.flush()
    repo = Repository(
        tenant_id=tenant.id,
        github_id=repo_github_id,
        full_name=f"{slug}/repo",
    )
    member = Member(
        tenant_id=tenant.id,
        github_id=github_id,
        login=login,
        display_name=f"Display {login}",
        role="owner",
    )
    session.add_all([repo, member])
    session.flush()
    now = datetime.now(UTC)
    session.add(
        Issue(
            tenant_id=tenant.id,
            repo_id=repo.id,
            github_id=issue_github_id,
            number=1,
            title="Synthetic issue",
            state="open",
            author_login=login,
            assignee_logins=[login],
            labels=[],
            created_at=now,
            updated_at=now,
        )
    )
    session.commit()
    return tenant, member


def test_purge_persists_tenant_scoped_marker_and_is_idempotent(
    session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    _set_marker_key(monkeypatch, secret=KEY_V1, key_id="v1")
    t1, m1 = _seed_member_with_issue(
        session,
        slug="alpha",
        github_id=101,
        login="Alice",
        repo_github_id=1001,
        issue_github_id=2001,
    )
    t2, m2 = _seed_member_with_issue(
        session,
        slug="beta",
        github_id=101,
        login="Alice",
        repo_github_id=1002,
        issue_github_id=2002,
    )
    grant_consent(session, t1.id, m1.id, SCOPE_INGESTION)
    withdrawn, _ = withdraw_consent(session, t1.id, m1.id, SCOPE_INGESTION)
    assert withdrawn is not None
    session.commit()
    withdrawn_id = withdrawn.id

    status, _counts = execute_member_purge(
        session,
        tenant_id=t1.id,
        member_id=m1.id,
        expected_withdrawn_consent_id=withdrawn_id,
        require_withdrawn_ingestion=True,
    )
    assert status == "purged"

    # Retrying the same withdrawal is a no-op with no duplicate marker or audit.
    retry_status, _ = execute_member_purge(
        session,
        tenant_id=t1.id,
        member_id=m1.id,
        expected_withdrawn_consent_id=withdrawn_id,
        require_withdrawn_ingestion=True,
    )
    assert retry_status == "skipped_already_purged"

    session.expire_all()
    m1_after = session.get(Member, m1.id)
    m2_after = session.get(Member, m2.id)
    assert m1_after is not None and m1_after.login.startswith("withdrawn-")
    assert m2_after is not None and m2_after.login == "Alice"

    markers_t1 = session.exec(
        select(WithdrawalLoginMarker).where(WithdrawalLoginMarker.tenant_id == t1.id)
    ).all()
    markers_t2 = session.exec(
        select(WithdrawalLoginMarker).where(WithdrawalLoginMarker.tenant_id == t2.id)
    ).all()
    assert len(markers_t1) == 1
    assert markers_t2 == []
    mk = markers_t1[0]
    assert mk.source_consent_id == withdrawn_id
    assert mk.source_consent_scope == SCOPE_INGESTION
    assert mk.key_id == "v1"
    assert mk.key_fingerprint == compute_marker_key_fingerprint(KEY_V1.encode())
    assert mk.login_hmac == compute_login_marker_hmac(KEY_V1.encode(), t1.id, "alice")
    assert mk.login_hmac != compute_login_marker_hmac(KEY_V1.encode(), t2.id, "alice")
    assert "alice" not in mk.login_hmac.lower()

    purges = session.exec(
        select(AuditLog).where(
            AuditLog.tenant_id == t1.id,
            AuditLog.action == "member.personal_data_purged",
        )
    ).all()
    assert len(purges) == 1


def test_placeholder_login_never_creates_marker(
    session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    _set_marker_key(monkeypatch, secret=None, key_id="v1")
    tenant, member = _seed_member_with_issue(
        session,
        slug="placeholder-t",
        github_id=201,
        login="withdrawn-0123456789ab",
        repo_github_id=2001,
        issue_github_id=3001,
    )
    grant_consent(session, tenant.id, member.id, SCOPE_INGESTION)
    withdrawn, _ = withdraw_consent(session, tenant.id, member.id, SCOPE_INGESTION)
    assert withdrawn is not None
    session.commit()

    # Even with no marker key configured, placeholder login never generates a marker.
    status, _ = execute_member_purge(
        session,
        tenant_id=tenant.id,
        member_id=member.id,
        expected_withdrawn_consent_id=withdrawn.id,
        require_withdrawn_ingestion=True,
    )
    assert status == "purged"
    assert session.exec(select(WithdrawalLoginMarker)).all() == []


def test_manual_purge_uses_null_consent_tuple_and_is_idempotent(
    session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    _set_marker_key(monkeypatch, secret=KEY_V1, key_id="v1")
    tenant, member = _seed_member_with_issue(
        session,
        slug="manual-t",
        github_id=301,
        login="carol",
        repo_github_id=3001,
        issue_github_id=4001,
    )
    purge_member_personal_data(session, tenant_id=tenant.id, member_id=member.id)
    purge_member_personal_data(session, tenant_id=tenant.id, member_id=member.id)

    markers = session.exec(
        select(WithdrawalLoginMarker).where(WithdrawalLoginMarker.tenant_id == tenant.id)
    ).all()
    assert len(markers) == 1
    assert markers[0].source_consent_id is None
    assert markers[0].source_consent_scope is None
    assert markers[0].login_hmac == compute_login_marker_hmac(
        KEY_V1.encode(), tenant.id, "carol"
    )


def test_missing_or_mismatched_key_fails_before_any_mutation(
    session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    tenant, member = _seed_member_with_issue(
        session,
        slug="failfast-t",
        github_id=401,
        login="dave",
        repo_github_id=4001,
        issue_github_id=5001,
    )
    from app.api.pulse import respondent_key_for

    week_start = datetime.now(UTC).date()
    session.add(
        PulseResponse(
            tenant_id=tenant.id,
            week_start=week_start,
            respondent_key=respondent_key_for(member.id, week_start),
            satisfaction=4,
            learning=4,
            support=4,
        )
    )
    grant_consent(session, tenant.id, member.id, SCOPE_INGESTION)
    withdrawn, _ = withdraw_consent(session, tenant.id, member.id, SCOPE_INGESTION)
    assert withdrawn is not None
    session.commit()
    withdrawn_id = withdrawn.id

    # Missing key -> fails before any Pulse/Issue/Consent/Member mutation.
    _set_marker_key(monkeypatch, secret=None, key_id="v1")
    with pytest.raises(WithdrawalMarkerKeyError):
        execute_member_purge(
            session,
            tenant_id=tenant.id,
            member_id=member.id,
            expected_withdrawn_consent_id=withdrawn_id,
            require_withdrawn_ingestion=True,
        )
    session.expire_all()
    m_check = session.get(Member, member.id)
    c_check = session.get(Consent, withdrawn_id)
    i_check = session.exec(select(Issue).where(Issue.tenant_id == tenant.id)).one()
    assert m_check is not None and m_check.login == "dave" and m_check.active is True
    assert c_check is not None and c_check.purged_at is None
    assert i_check.author_login == "dave"
    assert session.exec(select(PulseResponse)).all() != []
    assert session.exec(select(WithdrawalLoginMarker)).all() == []

    # Seed a retired historical marker bound to v1 with KEY_V1 fingerprint.
    session.add(
        WithdrawalLoginMarker(
            tenant_id=tenant.id,
            member_id=member.id,
            source_consent_id=None,
            source_consent_scope=None,
            key_id="v1",
            key_fingerprint=compute_marker_key_fingerprint(KEY_V1.encode()),
            login_hmac=compute_login_marker_hmac(KEY_V1.encode(), tenant.id, "other"),
            retired_at=datetime.now(UTC),
        )
    )
    session.commit()

    # Reusing key_id="v1" with KEY_V2 fails before any mutation.
    _set_marker_key(monkeypatch, secret=KEY_V2, key_id="v1")
    with pytest.raises(WithdrawalMarkerKeyError, match="mismatch"):
        execute_member_purge(
            session,
            tenant_id=tenant.id,
            member_id=member.id,
            expected_withdrawn_consent_id=withdrawn_id,
            require_withdrawn_ingestion=True,
        )
    session.expire_all()
    m_after = session.get(Member, member.id)
    c_after = session.get(Consent, withdrawn_id)
    assert m_after is not None and m_after.login == "dave"
    assert c_after is not None and c_after.purged_at is None
    assert len(session.exec(select(WithdrawalLoginMarker)).all()) == 1


def test_rollback_on_audit_failure_removes_marker_and_retry_succeeds(
    session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    _set_marker_key(monkeypatch, secret=KEY_V1, key_id="v1")
    tenant, member = _seed_member_with_issue(
        session,
        slug="audit-rb-t",
        github_id=501,
        login="erin",
        repo_github_id=5001,
        issue_github_id=6001,
    )
    grant_consent(session, tenant.id, member.id, SCOPE_INGESTION)
    withdrawn, _ = withdraw_consent(session, tenant.id, member.id, SCOPE_INGESTION)
    assert withdrawn is not None
    session.commit()
    withdrawn_id = withdrawn.id

    orig_append = AuditService.append

    def boom_append(self: AuditService, *args: Any, **kwargs: Any) -> Any:
        raise RuntimeError("injected audit failure after marker flush")

    monkeypatch.setattr(AuditService, "append", boom_append)
    with pytest.raises(RuntimeError, match="injected audit failure"):
        execute_member_purge(
            session,
            tenant_id=tenant.id,
            member_id=member.id,
            expected_withdrawn_consent_id=withdrawn_id,
            require_withdrawn_ingestion=True,
        )

    session.expire_all()
    m_rb = session.get(Member, member.id)
    c_rb = session.get(Consent, withdrawn_id)
    i_rb = session.exec(select(Issue).where(Issue.tenant_id == tenant.id)).one()
    assert m_rb is not None and m_rb.login == "erin" and m_rb.active is True
    assert c_rb is not None and c_rb.purged_at is None
    assert i_rb.author_login == "erin"
    assert session.exec(select(WithdrawalLoginMarker)).all() == []

    monkeypatch.setattr(AuditService, "append", orig_append)
    status, _ = execute_member_purge(
        session,
        tenant_id=tenant.id,
        member_id=member.id,
        expected_withdrawn_consent_id=withdrawn_id,
        require_withdrawn_ingestion=True,
    )
    assert status == "purged"
    assert len(session.exec(select(WithdrawalLoginMarker)).all()) == 1
    assert (
        len(
            session.exec(
                select(AuditLog).where(AuditLog.action == "member.personal_data_purged")
            ).all()
        )
        == 1
    )


def test_commit_false_and_deferred_audit_preserve_outer_transaction(
    session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    _set_marker_key(monkeypatch, secret=KEY_V1, key_id="v1")
    tenant, member = _seed_member_with_issue(
        session,
        slug="defer-t",
        github_id=601,
        login="frank",
        repo_github_id=6001,
        issue_github_id=7001,
    )
    grant_consent(session, tenant.id, member.id, SCOPE_INGESTION)
    withdrawn, _ = withdraw_consent(session, tenant.id, member.id, SCOPE_INGESTION)
    assert withdrawn is not None
    session.commit()
    withdrawn_id = withdrawn.id

    deferred: list[tuple[uuid.UUID, str, dict[str, Any]]] = []
    status, _ = execute_member_purge(
        session,
        tenant_id=tenant.id,
        member_id=member.id,
        expected_withdrawn_consent_id=withdrawn_id,
        require_withdrawn_ingestion=True,
        commit=False,
        deferred_audits=deferred,
    )
    assert status == "purged"
    assert len(deferred) == 1
    assert len(session.exec(select(WithdrawalLoginMarker)).all()) == 1

    # Caller rollback removes the marker and login anonymization together.
    session.rollback()
    session.expire_all()
    m_rb = session.get(Member, member.id)
    assert m_rb is not None and m_rb.login == "frank"
    assert session.exec(select(WithdrawalLoginMarker)).all() == []


def test_legacy_reconciliation_execute_purge_targets_only_selected_row(
    session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    _set_marker_key(monkeypatch, secret=KEY_V1, key_id="v1")
    tenant, member = _seed_member_with_issue(
        session,
        slug="legacy-t",
        github_id=701,
        login="grace",
        repo_github_id=7001,
        issue_github_id=8001,
    )
    c1, _ = grant_consent(session, tenant.id, member.id, SCOPE_INGESTION)
    withdraw_consent(session, tenant.id, member.id, SCOPE_INGESTION)
    c2, _ = grant_consent(session, tenant.id, member.id, SCOPE_INGESTION)
    withdraw_consent(session, tenant.id, member.id, SCOPE_INGESTION)
    c1.legacy_unreconciled = True
    c2.legacy_unreconciled = True
    session.add_all([c1, c2])
    session.commit()
    c1_id, c2_id = c1.id, c2.id

    result = reconcile_legacy_withdrawal(
        session,
        tenant_id=tenant.id,
        consent_id=c1_id,
        disposition="execute_purge",
        evidence_ref="ticket-177-legacy",
        operator_id="dpo-test",
    )
    assert result["status"] == "purged"
    session.expire_all()
    c1_after = session.get(Consent, c1_id)
    c2_after = session.get(Consent, c2_id)
    assert c1_after is not None and c1_after.purged_at is not None
    assert c1_after.legacy_unreconciled is False
    assert c2_after is not None and c2_after.purged_at is None
    assert c2_after.legacy_unreconciled is True

    markers = session.exec(select(WithdrawalLoginMarker)).all()
    assert len(markers) == 1
    assert markers[0].source_consent_id == c1_id


def _drop_db(parent_url: URL, db_name: str) -> None:
    admin = create_engine(parent_url, isolation_level="AUTOCOMMIT", poolclass=NullPool)
    try:
        with admin.connect() as conn:
            conn.execute(
                text(
                    "SELECT pg_terminate_backend(pid) FROM pg_stat_activity "
                    "WHERE datname = :db_name AND pid <> pg_backend_pid()"
                ),
                {"db_name": db_name},
            )
            conn.execute(text(f'DROP DATABASE IF EXISTS "{db_name}"'))
    finally:
        admin.dispose()


def test_pg_sweep_persists_marker_atomically_and_respects_regrant(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    parent_url_str = settings.database_url
    if not parent_url_str.startswith("postgresql"):
        pytest.skip("PostgreSQL DATABASE_URL not configured")
    parent_url = make_url(parent_url_str)
    probe = create_engine(parent_url, poolclass=NullPool)
    try:
        with probe.connect() as conn:
            conn.execute(text("SELECT 1"))
    except OperationalError:
        pytest.skip("PostgreSQL is not reachable")
    finally:
        probe.dispose()

    db_name = f"test_b31_{uuid.uuid4().hex[:12]}"
    isolated_url = parent_url.set(database=db_name).render_as_string(hide_password=False)
    created = False
    eng: Engine | None = None
    admin = create_engine(parent_url, isolation_level="AUTOCOMMIT", poolclass=NullPool)
    try:
        with admin.connect() as conn:
            conn.execute(text(f'CREATE DATABASE "{db_name}"'))
            created = True
    finally:
        admin.dispose()

    try:
        monkeypatch.setattr(settings, "database_url", isolated_url)
        monkeypatch.setenv("DATABASE_URL", isolated_url)
        monkeypatch.setattr(settings, "audit_checkpoint_path", str(tmp_path))
        _set_marker_key(monkeypatch, secret=KEY_V1, key_id="v1")

        cfg = Config()
        cfg.set_main_option(
            "script_location", str(Path(__file__).resolve().parents[1] / "alembic")
        )
        command.upgrade(cfg, "head")
        eng = create_engine(isolated_url, pool_size=4, max_overflow=0, pool_pre_ping=True)

        with Session(eng) as s:
            t = Tenant(slug="pg-b31", name="PG B31")
            s.add(t)
            s.flush()
            m1 = Member(tenant_id=t.id, github_id=1, login="alice", role="owner")
            m2 = Member(tenant_id=t.id, github_id=2, login="bob", role="member")
            s.add_all([m1, m2])
            s.flush()
            grant_consent(s, t.id, m1.id, SCOPE_INGESTION)
            c1, _ = withdraw_consent(s, t.id, m1.id, SCOPE_INGESTION)
            grant_consent(s, t.id, m2.id, SCOPE_INGESTION)
            withdraw_consent(s, t.id, m2.id, SCOPE_INGESTION)
            assert c1 is not None
            s.commit()
            t_id, m1_id, m2_id, c1_id = t.id, m1.id, m2.id, c1.id

        # Inject a failure after m1 marker is written: full sweep rolls back!
        orig_purge = retention_module.execute_member_purge
        calls = {"n": 0}

        def fail_on_second(s: Session, **kwargs: Any) -> tuple[str, dict[str, int]]:
            calls["n"] += 1
            if calls["n"] == 2:
                raise RuntimeError("boom on second member")
            return orig_purge(s, **kwargs)

        monkeypatch.setattr(retention_module, "execute_member_purge", fail_on_second)
        with Session(eng) as s, pytest.raises(RuntimeError, match="boom on second"):
            run_retention(s, now=datetime.now(UTC) + timedelta(hours=25))

        with Session(eng) as s:
            assert s.exec(select(WithdrawalLoginMarker)).all() == []
            m1_rb = s.get(Member, m1_id)
            assert m1_rb is not None and m1_rb.login == "alice"

        monkeypatch.setattr(retention_module, "execute_member_purge", orig_purge)

        # Re-grant m2 inside an active transaction while a sweep starts concurrently.
        import threading

        regrant_started = threading.Event()
        release_regrant = threading.Event()

        def do_regrant() -> None:
            with Session(eng) as s:
                grant_consent(s, t_id, m2_id, SCOPE_INGESTION)
                regrant_started.set()
                release_regrant.wait(timeout=5)
                s.commit()

        def do_sweep() -> dict[str, int]:
            assert regrant_started.wait(timeout=5)
            with Session(eng) as s:
                return run_retention(s, now=datetime.now(UTC) + timedelta(hours=25))

        with ThreadPoolExecutor(max_workers=2) as pool:
            f_regrant = pool.submit(do_regrant)
            f_sweep = pool.submit(do_sweep)
            assert regrant_started.wait(timeout=5)
            threading.Timer(0.15, release_regrant.set).start()
            f_regrant.result(timeout=10)
            f_sweep.result(timeout=10)

        with Session(eng) as s:
            m1_fin = s.get(Member, m1_id)
            m2_fin = s.get(Member, m2_id)
            assert m1_fin is not None and m1_fin.login.startswith("withdrawn-")
            assert m2_fin is not None and m2_fin.login == "bob"
            markers = s.exec(select(WithdrawalLoginMarker)).all()
            assert len(markers) == 1
            assert markers[0].member_id == m1_id
            assert markers[0].source_consent_id == c1_id
            assert AuditService().verify(s, tenant_id=t_id)["valid"] is True
    finally:
        if eng is not None:
            eng.dispose()
        if created:
            _drop_db(parent_url, db_name)


def _create_isolated_pg_db(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, prefix: str
) -> tuple[URL, str, Engine]:
    parent_url_str = settings.database_url
    if not parent_url_str.startswith("postgresql"):
        pytest.skip("PostgreSQL DATABASE_URL not configured")
    parent_url = make_url(parent_url_str)
    probe = create_engine(parent_url, poolclass=NullPool, pool_pre_ping=True)
    try:
        with probe.connect() as conn:
            conn.execute(text("SELECT 1"))
    except OperationalError:
        pytest.skip("PostgreSQL is not reachable")
    finally:
        probe.dispose()

    db_name = f"{prefix}_{uuid.uuid4().hex[:12]}"
    isolated_url = parent_url.set(database=db_name).render_as_string(hide_password=False)
    admin = create_engine(parent_url, isolation_level="AUTOCOMMIT", poolclass=NullPool)
    try:
        with admin.connect() as conn:
            conn.execute(text(f'CREATE DATABASE "{db_name}"'))
    finally:
        admin.dispose()

    try:
        monkeypatch.setattr(settings, "database_url", isolated_url)
        monkeypatch.setenv("DATABASE_URL", isolated_url)
        monkeypatch.setattr(settings, "audit_checkpoint_path", str(tmp_path))
        cfg = Config()
        cfg.set_main_option(
            "script_location", str(Path(__file__).resolve().parents[1] / "alembic")
        )
        command.upgrade(cfg, "head")
        eng = create_engine(
            isolated_url, pool_size=6, max_overflow=0, pool_pre_ping=True
        )
        with eng.connect() as check_conn:
            active_db = str(
                check_conn.execute(text("SELECT current_database()")).scalar_one()
            )
        if active_db != db_name:
            eng.dispose()
            raise RuntimeError(f"expected isolated DB {db_name!r}, got {active_db!r}")
        return parent_url, db_name, eng
    except Exception:
        _drop_db(parent_url, db_name)
        raise


def _wait_for_pg_blocker(engine: Engine, blocking_pid: int, future: Any) -> bool:
    import time

    deadline = time.monotonic() + 5.0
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
            if future.done():
                return False
            time.sleep(0.015)
    return False


def _seed_two_tenants_withdrawn(
    eng: Engine,
) -> list[tuple[uuid.UUID, uuid.UUID, uuid.UUID]]:
    out: list[tuple[uuid.UUID, uuid.UUID, uuid.UUID]] = []
    with Session(eng) as s:
        for i in range(2):
            t, m = _seed_member_with_issue(
                s,
                slug=f"r1-tenant-{i}-{uuid.uuid4().hex[:6]}",
                github_id=700 + i,
                login="alice",
                repo_github_id=7000 + i,
                issue_github_id=8000 + i,
            )
            grant_consent(s, t.id, m.id, SCOPE_INGESTION)
            c, _ = withdraw_consent(s, t.id, m.id, SCOPE_INGESTION)
            assert c is not None
            out.append((t.id, m.id, c.id))
            s.commit()
    return out


def test_pg_marker_key_registration_serializes_conflicting_first_writes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Concurrent cross-tenant first-writes with same key_id and different secrets cannot split."""
    import threading

    from app.ingestion.privacy import verify_runtime_marker_key_readiness

    parent_url, db_name, eng = _create_isolated_pg_db(tmp_path, monkeypatch, "test_r1_split")
    tls = threading.local()
    orig_active_key = retention_module.active_withdrawal_marker_key

    def _per_thread_key() -> tuple[str, bytes]:
        return tls.pair  # type: ignore[no-any-return]

    try:
        rows = _seed_two_tenants_withdrawn(eng)
        (t0, m0, c0), (t1, m1, c1) = rows
        secret0 = "0" * 32
        secret1 = "1" * 32
        fp0 = compute_marker_key_fingerprint(secret0.encode("utf-8"))
        monkeypatch.setattr(
            retention_module, "active_withdrawal_marker_key", _per_thread_key
        )

        with Session(eng) as s0, ThreadPoolExecutor(max_workers=1) as pool:
            tls.pair = ("v1", secret0.encode("utf-8"))
            s0.execute(text("SET LOCAL lock_timeout = '6s'"))
            pid0 = int(s0.execute(text("SELECT pg_backend_pid()")).scalar_one())
            st0, _ = execute_member_purge(
                s0,
                tenant_id=t0,
                member_id=m0,
                expected_withdrawn_consent_id=c0,
                require_withdrawn_ingestion=True,
                commit=False,
            )
            assert st0 == "purged"

            def writer1() -> tuple[str, dict[str, int]]:
                tls.pair = ("v1", secret1.encode("utf-8"))
                with Session(eng) as s1:
                    s1.execute(text("SET LOCAL lock_timeout = '6s'"))
                    return execute_member_purge(
                        s1,
                        tenant_id=t1,
                        member_id=m1,
                        expected_withdrawn_consent_id=c1,
                        require_withdrawn_ingestion=True,
                        commit=True,
                    )

            f1 = pool.submit(writer1)
            blocked = _wait_for_pg_blocker(eng, pid0, f1)
            s0.commit()

            with pytest.raises(WithdrawalMarkerKeyError, match="mismatch"):
                f1.result(timeout=10)

        assert blocked is True
        monkeypatch.setattr(
            retention_module, "active_withdrawal_marker_key", orig_active_key
        )

        with Session(eng) as chk:
            markers = chk.exec(select(WithdrawalLoginMarker)).all()
            assert len(markers) == 1
            assert markers[0].tenant_id == t0
            assert markers[0].key_id == "v1"
            assert markers[0].key_fingerprint == fp0

            m0_row = chk.get(Member, m0)
            m1_row = chk.get(Member, m1)
            c0_row = chk.get(Consent, c0)
            c1_row = chk.get(Consent, c1)
            assert m0_row is not None and m0_row.login.startswith("withdrawn-")
            assert m1_row is not None and m1_row.login == "alice" and m1_row.active is True
            assert c0_row is not None and c0_row.purged_at is not None
            assert c1_row is not None and c1_row.purged_at is None

            audits_t0 = chk.exec(
                select(AuditLog).where(
                    AuditLog.tenant_id == t0,
                    AuditLog.action == "member.personal_data_purged",
                )
            ).all()
            audits_t1 = chk.exec(
                select(AuditLog).where(
                    AuditLog.tenant_id == t1,
                    AuditLog.action == "member.personal_data_purged",
                )
            ).all()
            assert len(audits_t0) == 1
            assert audits_t1 == []
            assert AuditService().verify(chk, tenant_id=t0)["valid"] is True

            _set_marker_key(monkeypatch, secret=secret0, key_id="v1")
            assert verify_runtime_marker_key_readiness(chk)["status"] == "pass"

            _set_marker_key(monkeypatch, secret=secret1, key_id="v1")
            with pytest.raises(WithdrawalMarkerKeyError, match="mismatch"):
                verify_runtime_marker_key_readiness(chk)
    finally:
        eng.dispose()
        _drop_db(parent_url, db_name)


def test_pg_marker_key_registration_allows_matching_concurrent_first_writes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Concurrent cross-tenant first-writes with matching key_id and secret both commit."""
    parent_url, db_name, eng = _create_isolated_pg_db(tmp_path, monkeypatch, "test_r1_match")
    secret = "m" * 32
    expected_fp = compute_marker_key_fingerprint(secret.encode("utf-8"))
    _set_marker_key(monkeypatch, secret=secret, key_id="v1")
    try:
        (t0, m0, c0), (t1, m1, c1) = _seed_two_tenants_withdrawn(eng)
        with Session(eng) as s0, ThreadPoolExecutor(max_workers=1) as pool:
            s0.execute(text("SET LOCAL lock_timeout = '6s'"))
            pid0 = int(s0.execute(text("SELECT pg_backend_pid()")).scalar_one())
            st0, _ = execute_member_purge(
                s0,
                tenant_id=t0,
                member_id=m0,
                expected_withdrawn_consent_id=c0,
                require_withdrawn_ingestion=True,
                commit=False,
            )
            assert st0 == "purged"

            def writer1() -> tuple[str, dict[str, int]]:
                with Session(eng) as s1:
                    s1.execute(text("SET LOCAL lock_timeout = '6s'"))
                    return execute_member_purge(
                        s1,
                        tenant_id=t1,
                        member_id=m1,
                        expected_withdrawn_consent_id=c1,
                        require_withdrawn_ingestion=True,
                        commit=True,
                    )

            f1 = pool.submit(writer1)
            blocked = _wait_for_pg_blocker(eng, pid0, f1)
            s0.commit()
            st1, _ = f1.result(timeout=10)

        assert blocked is True
        assert st1 == "purged"
        with Session(eng) as chk:
            markers = chk.exec(select(WithdrawalLoginMarker)).all()
            assert len(markers) == 2
            assert {m.key_id for m in markers} == {"v1"}
            assert {m.key_fingerprint for m in markers} == {expected_fp}
            assert AuditService().verify(chk, tenant_id=t0)["valid"] is True
            assert AuditService().verify(chk, tenant_id=t1)["valid"] is True
    finally:
        eng.dispose()
        _drop_db(parent_url, db_name)


def test_pg_marker_key_registration_first_writer_rollback_unblocks_second(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """When the first writer rolls back, the waiting writer sees an empty table and succeeds."""
    import threading

    from app.ingestion.privacy import verify_runtime_marker_key_readiness

    parent_url, db_name, eng = _create_isolated_pg_db(tmp_path, monkeypatch, "test_r1_rb")
    tls = threading.local()

    def _per_thread_key() -> tuple[str, bytes]:
        return tls.pair  # type: ignore[no-any-return]

    try:
        (t0, m0, c0), (t1, m1, c1) = _seed_two_tenants_withdrawn(eng)
        secret0 = "a" * 32
        secret1 = "b" * 32
        fp1 = compute_marker_key_fingerprint(secret1.encode("utf-8"))
        monkeypatch.setattr(
            retention_module, "active_withdrawal_marker_key", _per_thread_key
        )

        with Session(eng) as s0, ThreadPoolExecutor(max_workers=1) as pool:
            tls.pair = ("v1", secret0.encode("utf-8"))
            s0.execute(text("SET LOCAL lock_timeout = '6s'"))
            pid0 = int(s0.execute(text("SELECT pg_backend_pid()")).scalar_one())
            execute_member_purge(
                s0,
                tenant_id=t0,
                member_id=m0,
                expected_withdrawn_consent_id=c0,
                require_withdrawn_ingestion=True,
                commit=False,
            )

            def writer1() -> tuple[str, dict[str, int]]:
                tls.pair = ("v1", secret1.encode("utf-8"))
                with Session(eng) as s1:
                    s1.execute(text("SET LOCAL lock_timeout = '6s'"))
                    return execute_member_purge(
                        s1,
                        tenant_id=t1,
                        member_id=m1,
                        expected_withdrawn_consent_id=c1,
                        require_withdrawn_ingestion=True,
                        commit=True,
                    )

            f1 = pool.submit(writer1)
            blocked = _wait_for_pg_blocker(eng, pid0, f1)
            s0.rollback()
            st1, _ = f1.result(timeout=10)

        assert blocked is True
        assert st1 == "purged"
        with Session(eng) as chk:
            markers = chk.exec(select(WithdrawalLoginMarker)).all()
            assert len(markers) == 1
            assert markers[0].tenant_id == t1
            assert markers[0].key_fingerprint == fp1
            m0_row = chk.get(Member, m0)
            m1_row = chk.get(Member, m1)
            assert m0_row is not None and m0_row.login == "alice" and m0_row.active is True
            assert m1_row is not None and m1_row.login.startswith("withdrawn-")
            _set_marker_key(monkeypatch, secret=secret1, key_id="v1")
            assert verify_runtime_marker_key_readiness(chk)["status"] == "pass"
    finally:
        eng.dispose()
        _drop_db(parent_url, db_name)


def test_pg_marker_key_registration_rejects_conflict_with_retired_row(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Conflicting key_id reuse against a retired marker row fails without mutating member."""
    parent_url, db_name, eng = _create_isolated_pg_db(tmp_path, monkeypatch, "test_r1_ret")
    try:
        (t0, m0, c0), (t1, m1, c1) = _seed_two_tenants_withdrawn(eng)
        _set_marker_key(monkeypatch, secret=KEY_V1, key_id="v1")
        with Session(eng) as s:
            st, _ = execute_member_purge(
                s,
                tenant_id=t0,
                member_id=m0,
                expected_withdrawn_consent_id=c0,
                require_withdrawn_ingestion=True,
                commit=True,
            )
            assert st == "purged"
            marker = s.exec(select(WithdrawalLoginMarker)).one()
            marker.retired_at = datetime.now(UTC)
            s.add(marker)
            s.commit()

        _set_marker_key(monkeypatch, secret=KEY_V2, key_id="v1")
        with Session(eng) as s, pytest.raises(WithdrawalMarkerKeyError, match="mismatch"):
            execute_member_purge(
                s,
                tenant_id=t1,
                member_id=m1,
                expected_withdrawn_consent_id=c1,
                require_withdrawn_ingestion=True,
                commit=True,
            )

        with Session(eng) as chk:
            assert len(chk.exec(select(WithdrawalLoginMarker)).all()) == 1
            m1_row = chk.get(Member, m1)
            c1_row = chk.get(Consent, c1)
            assert m1_row is not None and m1_row.login == "alice"
            assert c1_row is not None and c1_row.purged_at is None
            assert (
                chk.exec(
                    select(AuditLog).where(
                        AuditLog.tenant_id == t1,
                        AuditLog.action == "member.personal_data_purged",
                    )
                ).all()
                == []
            )
    finally:
        eng.dispose()
        _drop_db(parent_url, db_name)


def test_pg_marker_key_lock_does_not_deadlock_sweep_and_regrant(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Two-tenant retention sweep + concurrent re-grant completes without deadlock."""
    parent_url, db_name, eng = _create_isolated_pg_db(tmp_path, monkeypatch, "test_r1_swp")
    _set_marker_key(monkeypatch, secret=KEY_V1, key_id="v1")
    try:
        (t0, m0, c0), (t1, m1, c1) = _seed_two_tenants_withdrawn(eng)
        with Session(eng) as grant_session, ThreadPoolExecutor(max_workers=1) as pool:
            grant_session.execute(text("SET LOCAL lock_timeout = '6s'"))
            grant_pid = int(
                grant_session.execute(text("SELECT pg_backend_pid()")).scalar_one()
            )
            _consent, created = grant_consent(
                grant_session, t0, m0, SCOPE_INGESTION
            )
            assert created is True

            def do_sweep() -> dict[str, int]:
                with Session(eng) as s:
                    s.execute(text("SET LOCAL lock_timeout = '6s'"))
                    return run_retention(s)

            f_sweep = pool.submit(do_sweep)
            blocked = _wait_for_pg_blocker(eng, grant_pid, f_sweep)
            AuditService().append(
                grant_session,
                tenant_id=t0,
                actor_id="fixture:regrant",
                action="consent.granted",
                resource=f"consent:{SCOPE_INGESTION}",
                request_payload={"scope": SCOPE_INGESTION, "version": 1},
            )
            grant_session.commit()
            counts = f_sweep.result(timeout=10)

        assert blocked is True
        assert counts["members_purged"] == 1
        with Session(eng) as chk:
            m0_row = chk.get(Member, m0)
            m1_row = chk.get(Member, m1)
            assert m0_row is not None and m0_row.login == "alice" and m0_row.active is True
            assert m1_row is not None and m1_row.login.startswith("withdrawn-")
            markers = chk.exec(select(WithdrawalLoginMarker)).all()
            assert len(markers) == 1
            assert markers[0].tenant_id == t1
            assert markers[0].source_consent_id == c1
            assert chk.get(Consent, c0) is not None
            assert chk.get(Consent, c0).purged_at is None  # type: ignore[union-attr]
            assert AuditService().verify(chk, tenant_id=t0)["valid"] is True
            assert AuditService().verify(chk, tenant_id=t1)["valid"] is True
    finally:
        eng.dispose()
        _drop_db(parent_url, db_name)
