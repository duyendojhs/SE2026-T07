"""Issue backfill actor-filtering privacy tests (#177)."""

from __future__ import annotations

import hashlib
import json
import threading
import uuid
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from alembic.config import Config
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import OperationalError
from sqlalchemy.pool import NullPool
from sqlmodel import Session, select

from alembic import command
from app.consents.service import grant_consent, withdraw_consent
from app.core.config import settings
from app.ingestion.backfill import BackfillService
from app.ingestion.retention import execute_member_purge
from app.models import (
    Installation,
    Issue,
    Member,
    RawEvent,
    Repository,
    Tenant,
)


class _IssueFakeClient:
    def __init__(
        self,
        pages: list[list[dict[str, Any]]],
        *,
        on_page: Any = None,
    ) -> None:
        self._pages = pages
        self._on_page = on_page

    def paginate(
        self, path: str, *, params: dict[str, Any] | None = None
    ) -> Iterator[list[dict[str, Any]]]:
        if path.endswith("/issues"):
            for idx, page in enumerate(self._pages):
                if self._on_page is not None:
                    self._on_page(idx)
                yield page
            return
        return


def _seed(
    session: Session, *, slug: str, install_id: int, repo_gh_id: int
) -> tuple[Tenant, Repository, Member, Member]:
    tenant = Tenant(slug=slug, name=slug)
    session.add(tenant)
    session.flush()
    install = Installation(tenant_id=tenant.id, installation_id=install_id, account_login="acme")
    session.add(install)
    session.flush()
    repo = Repository(
        tenant_id=tenant.id,
        installation_id=install.id,
        github_id=repo_gh_id,
        full_name=f"acme/{slug}",
    )
    alice = Member(
        tenant_id=tenant.id,
        github_id=9001,
        login="alice",
        display_name="Bob",
        role="owner",
        active=True,
    )
    bob = Member(
        tenant_id=tenant.id,
        github_id=9002,
        login="bob",
        role="member",
        active=True,
    )
    session.add_all([repo, alice, bob])
    session.flush()
    grant_consent(session, tenant.id, alice.id, "ingestion")
    grant_consent(session, tenant.id, bob.id, "ingestion")
    session.commit()
    return tenant, repo, alice, bob


def _issue_item(
    gh_id: int,
    number: int,
    *,
    user: Any,
    closed_by: Any = None,
    assignee: Any = None,
    assignees: list[Any] | None = None,
    milestone_creator: Any = None,
) -> dict[str, Any]:
    item: dict[str, Any] = {
        "id": gh_id,
        "number": number,
        "title": f"Issue {number}",
        "state": "closed" if closed_by is not None else "open",
        "user": user,
        "assignees": assignees if assignees is not None else [],
        "labels": [{"name": "bug"}],
        "created_at": "2026-10-01T00:00:00Z",
        "updated_at": "2026-10-02T00:00:00Z",
    }
    if closed_by is not None:
        item["closed_by"] = closed_by
    if assignee is not None:
        item["assignee"] = assignee
    if milestone_creator is not None:
        item["milestone"] = {
            "number": 1,
            "title": "M1",
            "creator": milestone_creator,
        }
    return item


def _assert_payload_hash_matches(ev: RawEvent) -> None:
    expected = hashlib.sha256(
        json.dumps(ev.payload_json, sort_keys=True, separators=(",", ":"), default=str).encode(
            "utf-8"
        )
    ).hexdigest()
    assert ev.payload_hash == expected


@pytest.mark.parametrize("stage", ["pending", "purged"])
def test_issue_backfill_filters_login_only_and_mixed_roles_without_restoring(
    session: Session, stage: str
) -> None:
    offset = 0 if stage == "pending" else 1
    tenant, repo, alice, _bob = _seed(
        session,
        slug=f"iss-bf-{stage}",
        install_id=9100 + offset,
        repo_gh_id=10100 + offset,
    )
    login_only_item = _issue_item(
        1001,
        7,
        user={"login": "alice"},
        closed_by={"login": "alice"},
        assignee={"login": "alice"},
        assignees=[{"login": "alice"}, {"login": "bob"}],
        milestone_creator={"login": "alice"},
    )
    # Seed initial consented issue.
    assert (
        BackfillService(
            session, _IssueFakeClient([[login_only_item]]), tenant_id=tenant.id, repo=repo
        )
        .run()
        .status
        == "ready"
    )
    session.expire_all()
    assert session.exec(select(Issue).where(Issue.github_id == 1001)).one().author_login == "alice"

    withdraw_consent(session, tenant.id, alice.id, "ingestion")
    session.commit()
    if stage == "purged":
        assert (
            execute_member_purge(
                session,
                tenant_id=tenant.id,
                member_id=alice.id,
                require_withdrawn_ingestion=True,
            )[0]
            == "purged"
        )
    # Drop pre-withdrawal raw events so assertions check only post-withdrawal writes.
    for old_ev in session.exec(
        select(RawEvent).where(RawEvent.repo_id == repo.id, RawEvent.event_type == "backfill.issue")
    ).all():
        session.delete(old_ev)
    session.commit()

    # Two repeated login-only backfills must never restore Alice in DB or raw events.
    for _ in range(2):
        res = BackfillService(
            session, _IssueFakeClient([[login_only_item]]), tenant_id=tenant.id, repo=repo
        ).run()
        assert res.status == "ready"
        session.expire_all()

    iss = session.exec(select(Issue).where(Issue.github_id == 1001)).one()
    assert iss.author_login is None
    assert iss.closed_by_login is None
    assert iss.assignee_logins == ["bob"]

    raw_rows = session.exec(
        select(RawEvent).where(RawEvent.repo_id == repo.id, RawEvent.event_type == "backfill.issue")
    ).all()
    assert len(raw_rows) == 2
    for ev in raw_rows:
        assert ev.payload_json["user"] is None
        assert ev.payload_json["closed_by"] is None
        assert ev.payload_json["assignee"] is None
        assert ev.payload_json["assignees"] == [{"login": "bob"}]
        assert ev.payload_json["milestone"]["creator"] is None
        assert "alice" not in json.dumps(ev.payload_json).lower()
        _assert_payload_hash_matches(ev)


def test_issue_backfill_id_precedence_regrant_tenant_isolation_and_explicit_clears(
    session: Session,
) -> None:
    t1, r1, alice1, _bob1 = _seed(session, slug="iss-p-t1", install_id=9201, repo_gh_id=10201)
    t2, r2, _alice2, _bob2 = _seed(session, slug="iss-p-t2", install_id=9202, repo_gh_id=10202)
    other_alice = Member(
        tenant_id=t1.id, github_id=9100, login="alice-alt", role="member", active=True
    )
    session.add(other_alice)
    session.flush()
    grant_consent(session, t1.id, other_alice.id, "ingestion")
    withdraw_consent(session, t1.id, alice1.id, "ingestion")
    session.commit()
    assert (
        execute_member_purge(
            session, tenant_id=t1.id, member_id=alice1.id, require_withdrawn_ingestion=True
        )[0]
        == "purged"
    )

    items = [
        # External nonmember with distinct trusted ID reusing login "alice" -> preserved.
        _issue_item(
            2001,
            1,
            user={"id": 9100, "login": "alice"},
            closed_by={"id": 9100, "login": "alice"},
            assignees=[{"id": 9100, "login": "alice"}, {"id": 9001, "login": "alice"}],
        ),
        # Unrelated Bob (display_name of Alice is "Bob") -> preserved.
        _issue_item(2002, 2, user={"login": "bob"}, assignees=[{"login": "bob"}]),
        # Explicit clears on non-withdrawn issue -> preserved.
        _issue_item(2003, 3, user=None, assignees=[]),
    ]
    assert (
        BackfillService(session, _IssueFakeClient([items]), tenant_id=t1.id, repo=r1).run().status
        == "ready"
    )
    t2_item = _issue_item(
        2004, 1, user={"id": 9001, "login": "alice"}, assignees=[{"login": "alice"}]
    )
    assert (
        BackfillService(session, _IssueFakeClient([[t2_item]]), tenant_id=t2.id, repo=r2)
        .run()
        .status
        == "ready"
    )
    session.expire_all()

    ext = session.exec(select(Issue).where(Issue.github_id == 2001)).one()
    assert ext.author_login == "alice"
    assert ext.closed_by_login == "alice"
    assert ext.assignee_logins == ["alice"]

    bob_iss = session.exec(select(Issue).where(Issue.github_id == 2002)).one()
    assert bob_iss.author_login == "bob"
    assert bob_iss.assignee_logins == ["bob"]

    cleared = session.exec(select(Issue).where(Issue.github_id == 2003)).one()
    assert cleared.author_login is None
    assert cleared.assignee_logins == []

    other_tenant = session.exec(select(Issue).where(Issue.github_id == 2004)).one()
    assert other_tenant.author_login == "alice"
    assert other_tenant.assignee_logins == ["alice"]

    # Legitimate re-grant in T1 allows Alice's future backfill even though
    # the historical active marker row remains in withdrawal_login_markers.
    grant_consent(session, t1.id, alice1.id, "ingestion")
    session.commit()
    regrant_item = _issue_item(2005, 5, user={"login": "alice"}, assignees=[{"login": "alice"}])
    assert (
        BackfillService(session, _IssueFakeClient([[regrant_item]]), tenant_id=t1.id, repo=r1)
        .run()
        .status
        == "ready"
    )
    session.expire_all()
    rg = session.exec(select(Issue).where(Issue.github_id == 2005)).one()
    assert rg.author_login == "alice"
    assert rg.assignee_logins == ["alice"]


def test_issue_backfill_marker_key_rotation_and_unavailable_key_fail_closed(
    session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    tenant, repo, alice, _bob = _seed(
        session, slug="iss-key-rot", install_id=9301, repo_gh_id=10301
    )
    v1_secret = "synthetic-issue-marker-v1-secret-32b"
    v2_secret = "synthetic-issue-marker-v2-secret-32b"
    monkeypatch.setattr(settings, "withdrawal_marker_key_id", "v1")
    monkeypatch.setattr(settings, "withdrawal_marker_hmac_secret", v1_secret)
    monkeypatch.setattr(settings, "withdrawal_marker_previous_secrets", None)

    withdraw_consent(session, tenant.id, alice.id, "ingestion")
    session.commit()
    assert (
        execute_member_purge(
            session, tenant_id=tenant.id, member_id=alice.id, require_withdrawn_ingestion=True
        )[0]
        == "purged"
    )

    # Rotate active key to v2 while retaining v1 in previous secrets.
    monkeypatch.setattr(settings, "withdrawal_marker_key_id", "v2")
    monkeypatch.setattr(settings, "withdrawal_marker_hmac_secret", v2_secret)
    monkeypatch.setattr(
        settings, "withdrawal_marker_previous_secrets", json.dumps({"v1": v1_secret})
    )
    login_only = _issue_item(
        3001, 1, user={"login": "alice"}, assignees=[{"login": "alice"}, {"login": "bob"}]
    )
    res = BackfillService(
        session, _IssueFakeClient([[login_only]]), tenant_id=tenant.id, repo=repo
    ).run()
    assert res.status == "ready"
    session.expire_all()
    iss = session.exec(select(Issue).where(Issue.github_id == 3001)).one()
    assert iss.author_login is None
    assert iss.assignee_logins == ["bob"]

    # Drop v1 while active v1 marker exists -> must fail closed, never restore Alice.
    monkeypatch.setattr(settings, "withdrawal_marker_previous_secrets", None)
    login_only_2 = _issue_item(3002, 2, user={"login": "alice"}, assignees=[{"login": "alice"}])
    res_fail = BackfillService(
        session, _IssueFakeClient([[login_only_2]]), tenant_id=tenant.id, repo=repo
    ).run()
    assert res_fail.status in ("partial", "error")
    assert any("WithdrawalMarkerKeyError" in err for err in res_fail.errors)
    session.expire_all()
    assert session.exec(select(Issue).where(Issue.github_id == 3002)).first() is None


def test_pg_issue_backfill_withdrawal_race_and_bounded_page_commits(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    url_str = settings.database_url
    if not url_str.startswith("postgresql"):
        pytest.skip("PostgreSQL DATABASE_URL not configured")
    parent_url = make_url(url_str)
    probe = create_engine(parent_url, poolclass=NullPool)
    try:
        with probe.connect() as conn:
            conn.execute(text("SELECT 1"))
    except OperationalError:
        pytest.skip("PostgreSQL not reachable")
    finally:
        probe.dispose()

    db_name = f"test_iss_race_{uuid.uuid4().hex[:12]}"
    isolated_url = parent_url.set(database=db_name).render_as_string(hide_password=False)
    admin = create_engine(parent_url, isolation_level="AUTOCOMMIT", poolclass=NullPool)
    created_db = False
    eng = None
    try:
        with admin.connect() as conn:
            conn.execute(text(f'CREATE DATABASE "{db_name}"'))
            created_db = True
        monkeypatch.setattr(settings, "database_url", isolated_url)
        monkeypatch.setenv("DATABASE_URL", isolated_url)
        cfg = Config()
        cfg.set_main_option("script_location", str(Path(__file__).resolve().parents[1] / "alembic"))
        command.upgrade(cfg, "head")
        eng = create_engine(isolated_url, poolclass=NullPool)
        with Session(eng) as s:
            tenant, repo, alice, _bob = _seed(
                s, slug="iss-pg-race", install_id=9401, repo_gh_id=10401
            )
            tenant_id, repo_id, alice_id = tenant.id, repo.id, alice.id

        withdrawn_now = threading.Event()

        def _withdraw_between_pages(idx: int) -> None:
            # Page 0 wrote while active; page 1's fetch triggers withdrawal on a
            # separate connection, proving no privacy lock is held across fetches.
            if idx == 1 and not withdrawn_now.is_set():
                with Session(eng) as s2:
                    _, changed = withdraw_consent(s2, tenant_id, alice_id, "ingestion")
                    assert changed is True
                    s2.commit()
                    withdrawn_now.set()

        page0 = [
            _issue_item(4001, 1, user={"id": 9001, "login": "alice"}, assignees=[{"login": "bob"}])
        ]
        page1 = [
            _issue_item(
                4002,
                2,
                user={"login": "alice"},
                closed_by={"login": "alice"},
                assignees=[{"login": "alice"}, {"login": "bob"}],
            )
        ]
        with Session(eng) as s_bf:
            repo_row = s_bf.get(Repository, repo_id)
            assert repo_row is not None
            res = BackfillService(
                s_bf,
                _IssueFakeClient([page0, page1], on_page=_withdraw_between_pages),
                tenant_id=tenant_id,
                repo=repo_row,
            ).run()
            assert res.status == "ready"

        assert withdrawn_now.is_set()
        with Session(eng) as s_check:
            iss1 = s_check.exec(select(Issue).where(Issue.github_id == 4001)).one()
            iss2 = s_check.exec(select(Issue).where(Issue.github_id == 4002)).one()
            assert iss1.author_login == "alice"
            assert iss2.author_login is None
            assert iss2.closed_by_login is None
            assert iss2.assignee_logins == ["bob"]
            raw2 = [
                ev
                for ev in s_check.exec(
                    select(RawEvent).where(
                        RawEvent.repo_id == repo_id, RawEvent.event_type == "backfill.issue"
                    )
                ).all()
                if ev.payload_json.get("id") == 4002
            ]
            assert len(raw2) == 1
            assert "alice" not in json.dumps(raw2[0].payload_json).lower()
            _assert_payload_hash_matches(raw2[0])
    finally:
        if eng is not None:
            eng.dispose()
        if created_db:
            with admin.connect() as conn:
                conn.execute(
                    text(
                        "SELECT pg_terminate_backend(pid) FROM pg_stat_activity "
                        "WHERE datname = :db_name AND pid <> pg_backend_pid()"
                    ),
                    {"db_name": db_name},
                )
                conn.execute(text(f'DROP DATABASE IF EXISTS "{db_name}"'))
        admin.dispose()
