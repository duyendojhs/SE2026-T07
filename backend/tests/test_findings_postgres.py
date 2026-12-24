"""PostgreSQL-only regression test for acknowledging during a rule run (#262).

Runs when ``DATABASE_URL`` points at a reachable, migrated PostgreSQL database
(as in CI); otherwise it skips. SQLite has no row locks to exercise.
"""

from __future__ import annotations

import threading
import uuid
from collections.abc import Generator
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event, text
from sqlalchemy.engine import Engine
from sqlalchemy.exc import OperationalError
from sqlmodel import Session, select

from app.auth.session import SessionData, create_session_token
from app.core.config import settings
from app.db import get_session
from app.main import app
from app.models import AuditLog, Finding, Tenant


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


def test_acknowledge_waits_for_a_rule_run_that_is_resolving(pg_engine: Engine) -> None:
    slug = f"ack-race-{uuid.uuid4().hex[:10]}"
    with Session(pg_engine) as session:
        tenant = Tenant(slug=slug, name=slug)
        session.add(tenant)
        session.commit()
        finding = Finding(
            tenant_id=tenant.id,
            rule_id="stale_pr",
            rule_version=1,
            severity="warning",
            confidence="medium",
            priority_score=70.0,
            status="open",
            title="Stale open pull requests",
            description="1 stale PR.",
            dedupe_key=f"stale_pr@v1:team:{slug}",
            detected_at=datetime(2026, 12, 10, tzinfo=UTC),
        )
        session.add(finding)
        session.commit()
        tenant_id, finding_id = tenant.id, finding.id

    def override_session() -> Generator[Session, None, None]:
        with Session(pg_engine) as session:
            yield session

    # Set just before the request sends the statement that needs the row lock.
    reached_row_lock = threading.Event()

    def watch(_conn: Any, _cursor: Any, statement: str, *_args: Any) -> None:
        sql = " ".join(statement.split()).upper()
        if sql.startswith("UPDATE FINDINGS") or "FOR NO KEY UPDATE" in sql:
            reached_row_lock.set()

    resolved_at = datetime(2026, 12, 12, tzinfo=UTC)
    token = create_session_token(
        SessionData(github_id=9001, login="owner1", tenant_slug=slug, role="owner")
    )
    app.dependency_overrides[get_session] = override_session
    try:
        with TestClient(app) as client, ThreadPoolExecutor(max_workers=1) as pool:
            client.cookies.set("gpc_session", token)
            with Session(pg_engine) as rule_run:
                row = rule_run.get(Finding, finding_id)
                assert row is not None
                row.status, row.resolved_at = "resolved", resolved_at
                rule_run.add(row)
                rule_run.flush()  # holds the row lock until the commit below

                event.listen(pg_engine, "before_cursor_execute", watch)
                pending = pool.submit(
                    client.post, f"/api/v1/tenants/{slug}/findings/{finding_id}/acknowledge"
                )
                reached = reached_row_lock.wait(timeout=30)
                rule_run.commit()
            response = pending.result(timeout=30)
    finally:
        app.dependency_overrides.clear()

    assert reached
    assert response.status_code == 409, response.text
    with Session(pg_engine) as session:
        row = session.get(Finding, finding_id)
        assert row is not None
        assert (row.status, row.resolved_at) == ("resolved", resolved_at)
        audits = session.exec(select(AuditLog).where(AuditLog.tenant_id == tenant_id)).all()
        assert audits == []
