"""Schema, migration, and constraint tests for withdrawal_login_markers (#177)."""

from __future__ import annotations

import os
import re
import subprocess
import sys
import uuid
from collections.abc import Generator
from pathlib import Path
from typing import Any

import pytest
from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy import create_engine, event, inspect, text
from sqlalchemy.engine import URL, Engine, make_url
from sqlalchemy.exc import IntegrityError, OperationalError
from sqlalchemy.pool import NullPool
from sqlmodel import Session, SQLModel

from alembic import command
from app.consents.service import grant_consent
from app.core.config import settings
from app.models import Member, Tenant, WithdrawalLoginMarker

EXPECTED_HEAD = "c1d2e3f4a5b6"
MARKER_REVISION = "f7a8b9c0d1e2"
PARENT_REVISION = "e6f7a8b9c0d1"
VALID_FP = "a" * 64
VALID_HMAC = "b" * 64


def _alembic_config() -> Config:
    alembic_dir = Path(__file__).resolve().parents[1] / "alembic"
    cfg = Config()
    cfg.set_main_option("script_location", str(alembic_dir))
    return cfg


def _drop_disposable_database(parent_url: URL, db_name: str) -> None:
    admin_engine = create_engine(parent_url, isolation_level="AUTOCOMMIT", poolclass=NullPool)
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
def pg_disposable_db(
    monkeypatch: pytest.MonkeyPatch,
) -> Generator[tuple[str, Engine], None, None]:
    """Create a fresh empty disposable PostgreSQL database per test."""
    parent_url_str = settings.database_url
    if not parent_url_str.startswith("postgresql"):
        pytest.skip("PostgreSQL DATABASE_URL not configured")
    parent_url = make_url(parent_url_str)
    probe_engine = create_engine(parent_url, poolclass=NullPool, pool_pre_ping=True)
    try:
        with probe_engine.connect() as conn:
            conn.execute(text("SELECT 1"))
    except OperationalError:
        pytest.skip("PostgreSQL is not reachable")
    finally:
        probe_engine.dispose()

    db_name = f"test_wlm_{uuid.uuid4().hex[:12]}"
    isolated_url = parent_url.set(database=db_name)
    isolated_url_str = isolated_url.render_as_string(hide_password=False)
    created_db = False
    db_engine: Engine | None = None

    admin_engine = create_engine(parent_url, isolation_level="AUTOCOMMIT", poolclass=NullPool)
    try:
        with admin_engine.connect() as conn:
            conn.execute(text(f'CREATE DATABASE "{db_name}"'))
            created_db = True
    finally:
        admin_engine.dispose()

    try:
        monkeypatch.setattr(settings, "database_url", isolated_url_str)
        monkeypatch.setenv("DATABASE_URL", isolated_url_str)
        db_engine = create_engine(isolated_url_str, poolclass=NullPool)
        with db_engine.connect() as conn:
            active_db = str(conn.execute(text("SELECT current_database()")).scalar_one())
        if active_db != db_name:
            raise RuntimeError(
                f"expected isolated database {db_name!r}, connected to {active_db!r}"
            )
        yield db_name, db_engine
    finally:
        if db_engine is not None:
            db_engine.dispose()
        if created_db:
            _drop_disposable_database(parent_url, db_name)


def _assert_marker_constraints(db_engine: Engine) -> None:
    """Exercise valid rows, composite FKs, partial NULLs, CHECKs, and uniqueness."""
    with Session(db_engine) as s:
        t1 = Tenant(slug=f"t1-{uuid.uuid4().hex[:6]}", name="T1")
        t2 = Tenant(slug=f"t2-{uuid.uuid4().hex[:6]}", name="T2")
        s.add_all([t1, t2])
        s.flush()
        m1 = Member(tenant_id=t1.id, github_id=101, login="alice", role="owner")
        m1b = Member(tenant_id=t1.id, github_id=102, login="bob", role="member")
        m2 = Member(tenant_id=t2.id, github_id=101, login="alice", role="owner")
        s.add_all([m1, m1b, m2])
        s.flush()
        c1_ing, _ = grant_consent(s, t1.id, m1.id, "ingestion")
        c1_map, _ = grant_consent(s, t1.id, m1.id, "contribution_map")
        c1b_ing, _ = grant_consent(s, t1.id, m1b.id, "ingestion")
        c2_ing, _ = grant_consent(s, t2.id, m2.id, "ingestion")
        s.commit()

        # Valid rows: ingestion consent, manual NULL tuple, and rotated key_id.
        s.add_all(
            [
                WithdrawalLoginMarker(
                    tenant_id=t1.id,
                    member_id=m1.id,
                    source_consent_id=c1_ing.id,
                    source_consent_scope="ingestion",
                    key_id="v1",
                    key_fingerprint=VALID_FP,
                    login_hmac=VALID_HMAC,
                ),
                WithdrawalLoginMarker(
                    tenant_id=t1.id,
                    member_id=m1.id,
                    source_consent_id=None,
                    source_consent_scope=None,
                    key_id="v1",
                    key_fingerprint=VALID_FP,
                    login_hmac="c" * 64,
                ),
                WithdrawalLoginMarker(
                    tenant_id=t1.id,
                    member_id=m1.id,
                    source_consent_id=c1_ing.id,
                    source_consent_scope="ingestion",
                    key_id="v2",
                    key_fingerprint="d" * 64,
                    login_hmac=VALID_HMAC,
                ),
            ]
        )
        s.commit()

        invalid_cases: list[
            tuple[
                str,
                uuid.UUID,
                uuid.UUID,
                uuid.UUID | None,
                str | None,
                str,
                str,
                str,
            ]
        ] = [
            ("dup_with_consent", t1.id, m1.id, c1_ing.id, "ingestion", "v1", VALID_FP, VALID_HMAC),
            ("dup_no_consent", t1.id, m1.id, None, None, "v1", VALID_FP, "c" * 64),
            ("cross_tenant_member", t1.id, m2.id, None, None, "v1", VALID_FP, "e" * 64),
            (
                "cross_tenant_consent",
                t1.id,
                m1.id,
                c2_ing.id,
                "ingestion",
                "v1",
                VALID_FP,
                "e" * 64,
            ),
            (
                "wrong_member_consent",
                t1.id,
                m1.id,
                c1b_ing.id,
                "ingestion",
                "v1",
                VALID_FP,
                "e" * 64,
            ),
            (
                "wrong_scope_actual",
                t1.id,
                m1.id,
                c1_map.id,
                "contribution_map",
                "v1",
                VALID_FP,
                "e" * 64,
            ),
            ("wrong_scope_forged", t1.id, m1.id, c1_map.id, "ingestion", "v1", VALID_FP, "e" * 64),
            ("partial_null_scope", t1.id, m1.id, c1_ing.id, None, "v1", VALID_FP, "e" * 64),
            ("dangling_scope", t1.id, m1.id, None, "ingestion", "v1", VALID_FP, "e" * 64),
            ("bad_key_id", t1.id, m1.id, None, None, "bad key!", VALID_FP, "e" * 64),
            ("bad_key_id_empty", t1.id, m1.id, None, None, "", VALID_FP, "e" * 64),
            ("bad_hmac_upper", t1.id, m1.id, None, None, "v1", VALID_FP, "A" * 64),
            ("bad_fp_short", t1.id, m1.id, None, None, "v1", "a" * 32, "e" * 64),
        ]
        for label, tid, mid, cid, scope, kid, kfp, hval in invalid_cases:
            with pytest.raises(IntegrityError, match=r".+"), s.begin_nested():
                s.add(
                    WithdrawalLoginMarker(
                        tenant_id=tid,
                        member_id=mid,
                        source_consent_id=cid,
                        source_consent_scope=scope,
                        key_id=kid,
                        key_fingerprint=kfp,
                        login_hmac=hval,
                    )
                )
                s.flush()
            assert label  # keeps failure diagnostics clear
        assert s.execute(text("SELECT count(*) FROM withdrawal_login_markers")).scalar_one() == 3


def test_sqlite_migration_upgrade_and_downgrade_direct(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Exercise f7a8b9c0d1e2 SQLite branch directly (older c8f1d2a3b4e5 is PG-only)."""
    import importlib.util

    from alembic.operations import Operations
    from alembic.runtime.migration import MigrationContext

    mig_path = (
        Path(__file__).resolve().parents[1]
        / "alembic"
        / "versions"
        / "f7a8b9c0d1e2_withdrawal_login_markers.py"
    )
    spec = importlib.util.spec_from_file_location("wlm_mig", mig_path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    eng = create_engine("sqlite://")

    @event.listens_for(eng, "connect")
    def _enable_fk(dbapi_conn: Any, _rec: Any) -> None:
        cur = dbapi_conn.cursor()
        cur.execute("PRAGMA foreign_keys=ON")
        cur.close()

    try:
        with eng.begin() as conn:
            conn.execute(text("CREATE TABLE tenants (id CHAR(32) PRIMARY KEY)"))
            conn.execute(
                text(
                    "CREATE TABLE members (id CHAR(32) PRIMARY KEY, "
                    "tenant_id CHAR(32) NOT NULL, github_id INTEGER NOT NULL, "
                    "login VARCHAR(200) NOT NULL, role VARCHAR(20) NOT NULL, "
                    "timezone VARCHAR(64) NOT NULL, active BOOLEAN NOT NULL, "
                    "created_at DATETIME NOT NULL)"
                )
            )
            conn.execute(
                text(
                    "CREATE TABLE consents (id CHAR(32) PRIMARY KEY, "
                    "tenant_id CHAR(32) NOT NULL, member_id CHAR(32) NOT NULL, "
                    "scope_item VARCHAR(32) NOT NULL, consent_version INTEGER NOT NULL, "
                    "granted_at DATETIME NOT NULL, withdrawn_at DATETIME, "
                    "purged_at DATETIME, legacy_unreconciled BOOLEAN NOT NULL DEFAULT 0)"
                )
            )
            conn.execute(
                text("CREATE TABLE audit_logs (id CHAR(32) PRIMARY KEY, seq BIGINT NOT NULL)")
            )

        with eng.begin() as conn:
            ctx = MigrationContext.configure(conn)
            with Operations.context(ctx):
                mod.upgrade()

        with eng.connect() as conn:
            tables = set(inspect(conn).get_table_names())
            assert "withdrawal_login_markers" in tables

        # Populate via ORM-compatible raw SQL to test lossy downgrade guard.
        t_id = uuid.uuid4().hex
        m_id = uuid.uuid4().hex
        with eng.begin() as conn:
            conn.execute(text("INSERT INTO tenants (id) VALUES (:id)"), {"id": t_id})
            conn.execute(
                text(
                    "INSERT INTO members (id, tenant_id, github_id, login, role, "
                    "timezone, active, created_at) "
                    "VALUES (:mid, :tid, 1, 'alice', 'owner', 'UTC', 1, '2026-01-01')"
                ),
                {"mid": m_id, "tid": t_id},
            )
            conn.execute(
                text(
                    "INSERT INTO withdrawal_login_markers "
                    "(id, tenant_id, member_id, source_consent_id, source_consent_scope, "
                    "key_id, key_fingerprint, login_hmac, created_at) "
                    "VALUES (:id, :tid, :mid, NULL, NULL, 'v1', :fp, :h, '2026-01-01')"
                ),
                {"id": uuid.uuid4().hex, "tid": t_id, "mid": m_id, "fp": VALID_FP, "h": VALID_HMAC},
            )

        monkeypatch.delenv("ALLOW_LOSSY_MARKER_DOWNGRADE", raising=False)
        with eng.begin() as conn:
            ctx = MigrationContext.configure(conn)
            with (
                Operations.context(ctx),
                pytest.raises(RuntimeError, match="Refusing lossy downgrade"),
            ):
                mod.downgrade()

        monkeypatch.setenv("ALLOW_LOSSY_MARKER_DOWNGRADE", "1")
        with eng.begin() as conn:
            ctx = MigrationContext.configure(conn)
            with Operations.context(ctx):
                mod.downgrade()
        with eng.connect() as conn:
            assert "withdrawal_login_markers" not in set(inspect(conn).get_table_names())
    finally:
        eng.dispose()


def test_alembic_single_head_chains_from_merged_e6() -> None:
    script = ScriptDirectory.from_config(_alembic_config())
    heads = script.get_heads()
    assert heads == [EXPECTED_HEAD]
    sync_ownership = script.get_revision(EXPECTED_HEAD)
    assert sync_ownership is not None and sync_ownership.down_revision == "b9e8d7c6a502"
    sync_started = script.get_revision("b9e8d7c6a502")
    assert sync_started is not None and sync_started.down_revision == "a8d7c6e5f401"
    undo = script.get_revision("a8d7c6e5f401")
    assert undo is not None and undo.down_revision == MARKER_REVISION
    rev = script.get_revision(MARKER_REVISION)
    assert rev is not None
    assert rev.down_revision == PARENT_REVISION
    assert "ab1770000091" not in {r.revision for r in script.walk_revisions()}


def test_sqlite_constraints_partial_nulls_and_uniqueness() -> None:
    fk_engine = create_engine("sqlite://")

    @event.listens_for(fk_engine, "connect")
    def _enable_fk(dbapi_conn: Any, _rec: Any) -> None:
        cur = dbapi_conn.cursor()
        cur.execute("PRAGMA foreign_keys=ON")
        cur.close()

    SQLModel.metadata.create_all(fk_engine)
    try:
        _assert_marker_constraints(fk_engine)
    finally:
        fk_engine.dispose()


def test_pg_issue_title_upgrade_preserves_existing_rows(
    pg_disposable_db: tuple[str, Engine],
) -> None:
    _, engine = pg_disposable_db
    cfg = _alembic_config()
    command.upgrade(cfg, MARKER_REVISION)
    with engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO tenants (id, slug, name, timezone, created_at) "
                "VALUES (gen_random_uuid(), 'undo', 'Undo', 'UTC', now())"
            )
        )
        conn.execute(
            text(
                "INSERT INTO repositories (id, tenant_id, github_id, full_name, default_branch, "
                "private, connected_at, sync_status) "
                "SELECT gen_random_uuid(), id, 1, 'org/repo', 'main', false, now(), 'pending' "
                "FROM tenants"
            )
        )
        conn.execute(
            text(
                "INSERT INTO issues (id, tenant_id, repo_id, github_id, number, title, state, "
                "assignee_logins, labels, created_at, updated_at, is_stale) "
                "SELECT gen_random_uuid(), tenant_id, id, 42, 7, 'Existing', 'open', "
                "'[]', '[]', now(), now(), false FROM repositories"
            )
        )
        original = conn.execute(text("SELECT * FROM issues")).mappings().one()

    command.upgrade(cfg, "head")
    with engine.connect() as conn:
        upgraded = conn.execute(text("SELECT * FROM issues")).mappings().one()
        assert dict(upgraded) == {**original, "previous_title": None, "title_change_sync_id": None}


def test_pg_clean_upgrade_and_empty_downgrade(
    pg_disposable_db: tuple[str, Engine],
) -> None:
    _db_name, db_engine = pg_disposable_db
    cfg = _alembic_config()

    command.upgrade(cfg, "head")
    with db_engine.connect() as conn:
        assert (
            conn.execute(text("SELECT version_num FROM alembic_version")).scalar_one()
            == EXPECTED_HEAD
        )
        assert (
            conn.execute(text("SELECT to_regclass('withdrawal_login_markers')")).scalar_one()
            == "withdrawal_login_markers"
        )

    command.downgrade(cfg, PARENT_REVISION)
    with db_engine.connect() as conn:
        assert (
            conn.execute(text("SELECT version_num FROM alembic_version")).scalar_one()
            == PARENT_REVISION
        )
        assert (
            conn.execute(text("SELECT to_regclass('withdrawal_login_markers')")).scalar_one()
            is None
        )
        inspector = inspect(conn)
        member_uqs = {c["name"] for c in inspector.get_unique_constraints("members")}
        consent_uqs = {c["name"] for c in inspector.get_unique_constraints("consents")}
        assert "uq_members_tenant_id" not in member_uqs
        assert "uq_consents_tenant_id_member_scope" not in consent_uqs


def test_pg_populated_upgrade_constraints_and_lossy_downgrade_guard(
    pg_disposable_db: tuple[str, Engine],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _db_name, db_engine = pg_disposable_db
    cfg = _alembic_config()

    command.upgrade(cfg, PARENT_REVISION)
    with db_engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO tenants (id, slug, name, timezone, created_at) "
                "VALUES (gen_random_uuid(), 'seed-t', 'Seed', 'UTC', now())"
            )
        )
        conn.execute(
            text(
                "INSERT INTO members (id, tenant_id, github_id, login, role, timezone, active, created_at) "
                "SELECT gen_random_uuid(), id, 1, 'seed-one', 'owner', 'UTC', true, now() FROM tenants"
            )
        )
        for scope, end in [
            ("ingestion", "now()"),
            ("ingestion", "null"),
            ("pulse", "null"),
            ("ai_signal", "now()"),
        ]:
            conn.execute(
                text(
                    "INSERT INTO consents (id, tenant_id, member_id, scope_item, "
                    "consent_version, granted_at, withdrawn_at) "
                    f"SELECT gen_random_uuid(), tenant_id, id, :scope, 1, now() - interval '1 day', {end} "
                    "FROM members"
                ),
                {"scope": scope},
            )

    command.upgrade(cfg, "head")
    with db_engine.connect() as conn:
        assert (
            conn.execute(text("SELECT version_num FROM alembic_version")).scalar_one()
            == EXPECTED_HEAD
        )
        assert conn.execute(text("SELECT count(*) FROM consents")).scalar_one() == 4

    _assert_marker_constraints(db_engine)

    monkeypatch.delenv("ALLOW_LOSSY_MARKER_DOWNGRADE", raising=False)
    with pytest.raises(RuntimeError, match="Refusing lossy downgrade"):
        command.downgrade(cfg, PARENT_REVISION)
    with db_engine.connect() as conn:
        assert (
            conn.execute(text("SELECT version_num FROM alembic_version")).scalar_one()
            == EXPECTED_HEAD
        )
        assert conn.execute(text("SELECT count(*) FROM withdrawal_login_markers")).scalar_one() == 3

    monkeypatch.setenv("ALLOW_LOSSY_MARKER_DOWNGRADE", "1")
    command.downgrade(cfg, PARENT_REVISION)
    with db_engine.connect() as conn:
        assert (
            conn.execute(text("SELECT version_num FROM alembic_version")).scalar_one()
            == PARENT_REVISION
        )
        assert (
            conn.execute(text("SELECT to_regclass('withdrawal_login_markers')")).scalar_one()
            is None
        )


def _assert_no_marker_ddl_applied(db_engine: Engine) -> None:
    """Confirm revision stayed at e6 and no marker table or parent UQs were added."""
    with db_engine.connect() as conn:
        assert (
            conn.execute(text("SELECT version_num FROM alembic_version")).scalar_one()
            == PARENT_REVISION
        )
        assert (
            conn.execute(text("SELECT to_regclass('withdrawal_login_markers')")).scalar_one()
            is None
        )
        inspector = inspect(conn)
        member_uqs = {c["name"] for c in inspector.get_unique_constraints("members")}
        consent_uqs = {c["name"] for c in inspector.get_unique_constraints("consents")}
        assert "uq_members_tenant_id" not in member_uqs
        assert "uq_consents_tenant_id_member_scope" not in consent_uqs


def test_pg_detects_incompatible_draft_schema_before_writes(
    pg_disposable_db: tuple[str, Engine],
) -> None:
    _db_name, db_engine = pg_disposable_db
    cfg = _alembic_config()

    command.upgrade(cfg, PARENT_REVISION)

    # Case 1: pre-existing withdrawal_login_markers table (draft e6 collision).
    with db_engine.begin() as conn:
        conn.execute(text("CREATE TABLE withdrawal_login_markers (id uuid PRIMARY KEY)"))
    with pytest.raises(RuntimeError, match="already exists"):
        command.upgrade(cfg, "head")
    with db_engine.connect() as conn:
        assert (
            conn.execute(text("SELECT version_num FROM alembic_version")).scalar_one()
            == PARENT_REVISION
        )
        inspector = inspect(conn)
        member_uqs = {c["name"] for c in inspector.get_unique_constraints("members")}
        consent_uqs = {c["name"] for c in inspector.get_unique_constraints("consents")}
        assert "uq_members_tenant_id" not in member_uqs
        assert "uq_consents_tenant_id_member_scope" not in consent_uqs
    with db_engine.begin() as conn:
        conn.execute(text("DROP TABLE withdrawal_login_markers"))

    # Case 2: missing audit_logs table completely.
    with db_engine.begin() as conn:
        conn.execute(text("ALTER TABLE audit_logs RENAME TO missing_audit_logs"))
    with pytest.raises(RuntimeError, match=r"missing required table\(s\): audit_logs"):
        command.upgrade(cfg, "head")
    _assert_no_marker_ddl_applied(db_engine)
    with db_engine.begin() as conn:
        conn.execute(text("ALTER TABLE missing_audit_logs RENAME TO audit_logs"))

    # Case 3: audit_logs missing seq (draft branch ran without audit merge).
    with db_engine.begin() as conn:
        conn.execute(text("ALTER TABLE audit_logs DROP COLUMN seq"))
    with pytest.raises(RuntimeError, match=r"audit_logs\.seq is missing"):
        command.upgrade(cfg, "head")
    _assert_no_marker_ddl_applied(db_engine)
    with db_engine.begin() as conn:
        conn.execute(text("ALTER TABLE audit_logs ADD COLUMN seq bigint NOT NULL DEFAULT 1"))

    # Case 4: consents missing lifecycle columns (purged_at / legacy_unreconciled).
    with db_engine.begin() as conn:
        conn.execute(
            text("ALTER TABLE consents DROP CONSTRAINT ck_consents_legacy_unreconciled_state")
        )
        conn.execute(
            text("ALTER TABLE consents DROP CONSTRAINT ck_consents_purged_requires_withdrawn")
        )
        conn.execute(text("DROP INDEX ix_consents_pending_ingestion_purge"))
        conn.execute(text("ALTER TABLE consents DROP COLUMN legacy_unreconciled"))
        conn.execute(text("ALTER TABLE consents DROP COLUMN purged_at"))
    with pytest.raises(
        RuntimeError,
        match=r"consents missing required column\(s\): legacy_unreconciled, purged_at",
    ):
        command.upgrade(cfg, "head")
    _assert_no_marker_ddl_applied(db_engine)
    with db_engine.begin() as conn:
        conn.execute(text("ALTER TABLE consents ADD COLUMN purged_at timestamptz"))
        conn.execute(
            text(
                "ALTER TABLE consents ADD COLUMN legacy_unreconciled boolean NOT NULL DEFAULT false"
            )
        )

    # Case 5: pre-existing uq_members_tenant_id constraint.
    with db_engine.begin() as conn:
        conn.execute(
            text("ALTER TABLE members ADD CONSTRAINT uq_members_tenant_id UNIQUE (tenant_id, id)")
        )
    with pytest.raises(RuntimeError, match="uq_members_tenant_id already exists"):
        command.upgrade(cfg, "head")
    with db_engine.connect() as conn:
        assert (
            conn.execute(text("SELECT version_num FROM alembic_version")).scalar_one()
            == PARENT_REVISION
        )
        assert (
            conn.execute(text("SELECT to_regclass('withdrawal_login_markers')")).scalar_one()
            is None
        )
        consent_uqs = {c["name"] for c in inspect(conn).get_unique_constraints("consents")}
        assert "uq_consents_tenant_id_member_scope" not in consent_uqs
    with db_engine.begin() as conn:
        conn.execute(text("ALTER TABLE members DROP CONSTRAINT uq_members_tenant_id"))

    # Case 6: pre-existing uq_consents_tenant_id_member_scope constraint.
    with db_engine.begin() as conn:
        conn.execute(
            text(
                "ALTER TABLE consents ADD CONSTRAINT uq_consents_tenant_id_member_scope "
                "UNIQUE (tenant_id, id, member_id, scope_item)"
            )
        )
    with pytest.raises(RuntimeError, match="uq_consents_tenant_id_member_scope already exists"):
        command.upgrade(cfg, "head")
    with db_engine.connect() as conn:
        assert (
            conn.execute(text("SELECT version_num FROM alembic_version")).scalar_one()
            == PARENT_REVISION
        )
        assert (
            conn.execute(text("SELECT to_regclass('withdrawal_login_markers')")).scalar_one()
            is None
        )
        member_uqs = {c["name"] for c in inspect(conn).get_unique_constraints("members")}
        assert "uq_members_tenant_id" not in member_uqs


def test_sqlite_migration_rejects_missing_prerequisite_tables() -> None:
    """SQLite branch also fails before any DDL when prerequisite tables are absent."""
    import importlib.util

    from alembic.operations import Operations
    from alembic.runtime.migration import MigrationContext

    mig_path = (
        Path(__file__).resolve().parents[1]
        / "alembic"
        / "versions"
        / "f7a8b9c0d1e2_withdrawal_login_markers.py"
    )
    spec = importlib.util.spec_from_file_location("wlm_mig_missing", mig_path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    eng = create_engine("sqlite://")
    try:
        with eng.begin() as conn:
            ctx = MigrationContext.configure(conn)
            with (
                Operations.context(ctx),
                pytest.raises(
                    RuntimeError,
                    match=r"missing required table\(s\): audit_logs, consents, members",
                ),
            ):
                mod.upgrade()
        with eng.connect() as conn:
            assert "withdrawal_login_markers" not in set(inspect(conn).get_table_names())
    finally:
        eng.dispose()


@pytest.mark.parametrize(
    "database_url",
    [
        "postgresql+psycopg://localhost:1/unused",
        "sqlite://",
    ],
    ids=["postgresql", "sqlite"],
)
@pytest.mark.parametrize(
    "opt_in",
    [None, "1"],
    ids=["flag_unset", "flag_set"],
)
def test_offline_downgrade_refused_without_destructive_sql(
    database_url: str,
    opt_in: str | None,
) -> None:
    """Offline downgrade (--sql) must fail closed regardless of the env opt-in."""
    backend_dir = Path(__file__).resolve().parents[1]
    env = dict(os.environ, DATABASE_URL=database_url)
    env.pop("ALLOW_LOSSY_MARKER_DOWNGRADE", None)
    if opt_in is not None:
        env["ALLOW_LOSSY_MARKER_DOWNGRADE"] = opt_in

    result = subprocess.run(
        [
            sys.executable,
            "-B",
            "-m",
            "alembic",
            "downgrade",
            f"{MARKER_REVISION}:{PARENT_REVISION}",
            "--sql",
        ],
        cwd=backend_dir,
        env=env,
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )

    assert result.returncode != 0, (
        f"expected offline downgrade to fail, got rc=0; stdout:\n{result.stdout}"
    )
    combined = f"{result.stderr}\n{result.stdout}"
    assert "Offline downgrade (--sql)" in combined
    assert "withdrawal_login_markers" in combined
    assert not re.search(
        r"(?im)^\s*(?:DROP|ALTER|DELETE|UPDATE|TRUNCATE)\s+",
        result.stdout,
    )
    assert "DROP TABLE" not in result.stdout.upper()
    assert "DROP INDEX" not in result.stdout.upper()
    assert "DROP CONSTRAINT" not in result.stdout.upper()
    assert "alembic_version" not in result.stdout


@pytest.mark.parametrize(
    "database_url",
    [
        "postgresql+psycopg://localhost:1/unused",
        "sqlite://",
    ],
    ids=["postgresql", "sqlite"],
)
def test_offline_upgrade_still_generates_sql(database_url: str) -> None:
    """Offline upgrade (--sql) remains supported for review and SQL generation."""
    backend_dir = Path(__file__).resolve().parents[1]
    env = dict(os.environ, DATABASE_URL=database_url)
    env.pop("ALLOW_LOSSY_MARKER_DOWNGRADE", None)

    result = subprocess.run(
        [
            sys.executable,
            "-B",
            "-m",
            "alembic",
            "upgrade",
            f"{PARENT_REVISION}:{MARKER_REVISION}",
            "--sql",
        ],
        cwd=backend_dir,
        env=env,
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )

    assert result.returncode == 0, result.stderr
    assert "CREATE TABLE withdrawal_login_markers" in result.stdout
