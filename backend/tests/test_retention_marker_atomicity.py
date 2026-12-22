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
