"""Comment backfill actor-filtering privacy tests (#177)."""

from __future__ import annotations

import hashlib
import json
import threading
import uuid
from collections.abc import Iterator
from datetime import UTC, datetime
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
    Comment,
    Installation,
    Member,
    RawEvent,
    Repository,
    Review,
    Tenant,
)


class _CommentFakeClient:
    def __init__(
        self,
        *,
        issues: list[dict[str, Any]] | None = None,
        prs: list[dict[str, Any]] | None = None,
        reviews_by_pr: dict[int, list[dict[str, Any]]] | None = None,
        comment_pages_by_number: dict[int, list[list[dict[str, Any]]]] | None = None,
        on_comment_page: Any = None,
        fail_comment_page: tuple[int, int] | None = None,
    ) -> None:
        self._issues = issues or []
        self._prs = prs or []
        self._reviews_by_pr = reviews_by_pr or {}
        self._comment_pages_by_number = comment_pages_by_number or {}
        self._on_comment_page = on_comment_page
        self._fail_comment_page = fail_comment_page

    def paginate(
        self, path: str, *, params: dict[str, Any] | None = None
    ) -> Iterator[list[dict[str, Any]]]:
        if path.endswith("/issues"):
            yield self._issues
            return
        if path.endswith("/pulls"):
            yield self._prs
            return
        if path.endswith("/reviews"):
            number = int(path.split("/pulls/")[1].split("/")[0])
            items = self._reviews_by_pr.get(number)
            if items:
                yield items
            return
        if path.endswith("/comments"):
            number = int(path.split("/issues/")[1].split("/")[0])
            for idx, page in enumerate(self._comment_pages_by_number.get(number, [])):
                if self._on_comment_page is not None:
                    self._on_comment_page(number, idx)
                if self._fail_comment_page == (number, idx):
                    raise RuntimeError("comment page fetch failed")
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


def _issue_item(gh_id: int, number: int) -> dict[str, Any]:
    return {
        "id": gh_id,
        "number": number,
        "title": f"Issue {number}",
        "state": "open",
        "user": {"id": 9002, "login": "bob"},
        "assignees": [],
        "labels": [],
        "created_at": "2026-10-01T00:00:00Z",
        "updated_at": "2026-10-02T00:00:00Z",
    }


def _pr_item(gh_id: int, number: int) -> dict[str, Any]:
    return {
        "id": gh_id,
        "number": number,
        "title": f"PR {number}",
        "state": "open",
        "draft": False,
        "user": {"id": 9002, "login": "bob"},
        "head": {"ref": "feat/comments", "sha": "a" * 40},
        "base": {"ref": "main", "sha": "b" * 40},
        "created_at": "2026-10-01T00:00:00Z",
        "updated_at": "2026-10-03T00:00:00Z",
    }


def _comment_item(
    gh_id: int,
    *,
    user: Any,
    body: str = "hello",
    created_at: str = "2026-10-02T08:00:00Z",
    updated_at: str = "2026-10-02T09:00:00Z",
) -> dict[str, Any]:
    return {
        "id": gh_id,
        "user": user,
        "body": body,
        "created_at": created_at,
        "updated_at": updated_at,
    }


def _assert_payload_hash_matches(ev: RawEvent) -> None:
    expected = hashlib.sha256(
        json.dumps(ev.payload_json, sort_keys=True, separators=(",", ":"), default=str).encode(
            "utf-8"
        )
    ).hexdigest()
    assert ev.payload_hash == expected


@pytest.mark.parametrize("stage", ["pending", "purged"])
def test_comment_backfill_redacts_issue_and_pr_comments_preserving_metadata(
    session: Session, stage: str
) -> None:
    offset = 0 if stage == "pending" else 1
    tenant, repo, alice, _bob = _seed(
        session,
        slug=f"cmt-bf-{stage}",
        install_id=5100 + offset,
        repo_gh_id=5200 + offset,
    )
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

    client = _CommentFakeClient(
        issues=[_issue_item(1001, 7)],
        prs=[_pr_item(2001, 12)],
        comment_pages_by_number={
            7: [
                [
                    _comment_item(
                        4001,
                        user={"id": 9001, "login": "alice"},
                        body="issue comment",
                    ),
                    _comment_item(
                        4002,
                        user={"login": "alice"},
                        body="second note",
                    ),
                ]
            ],
            12: [
                [
                    _comment_item(
                        4003,
                        user={"id": 9001, "login": "alice"},
                        body="```\nreview note\n```",
                    ),
                    _comment_item(
                        4004,
                        user={"id": 9002, "login": "bob"},
                        body="keep bob",
                    ),
                ]
            ],
        },
    )
    for _ in range(2):
        res = BackfillService(session, client, tenant_id=tenant.id, repo=repo).run()
        assert res.status == "ready"
        session.expire_all()

    by_id = {
        c.github_id: c
        for c in session.exec(select(Comment).where(Comment.tenant_id == tenant.id)).all()
    }
    assert by_id[4001].author_login is None
    assert (by_id[4001].parent_type, by_id[4001].parent_id) == ("issue", 7)
    assert by_id[4001].body_length == len("issue comment")
    assert by_id[4001].has_code_block is False
    assert by_id[4001].created_at.replace(tzinfo=UTC) == datetime(2026, 10, 2, 8, 0, 0, tzinfo=UTC)
    assert by_id[4002].author_login is None
    assert (by_id[4002].parent_type, by_id[4002].parent_id) == ("issue", 7)
    assert by_id[4003].author_login is None
    assert (by_id[4003].parent_type, by_id[4003].parent_id) == ("pr", 12)
    assert by_id[4003].has_code_block is True
    assert by_id[4004].author_login == "bob"
    assert (by_id[4004].parent_type, by_id[4004].parent_id) == ("pr", 12)

    raw_rows = session.exec(
        select(RawEvent).where(
            RawEvent.repo_id == repo.id,
            RawEvent.event_type == "backfill.comment",
        )
    ).all()
    assert len(raw_rows) == 8
    for ev in raw_rows:
        assert "body" not in ev.payload_json
        _assert_payload_hash_matches(ev)
        if ev.payload_json["id"] in (4001, 4002, 4003):
            assert ev.payload_json["user"] is None
            assert "alice" not in json.dumps(ev.payload_json).lower()
        else:
            assert ev.payload_json["user"] == {"id": 9002, "login": "bob"}


def test_comment_backfill_id_precedence_regrant_and_tenant_isolation(
    session: Session,
) -> None:
    t1, r1, alice1, _bob1 = _seed(session, slug="cmt-p-t1", install_id=5301, repo_gh_id=5401)
    t2, r2, _alice2, _bob2 = _seed(session, slug="cmt-p-t2", install_id=5302, repo_gh_id=5402)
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

    c1 = _CommentFakeClient(
        issues=[_issue_item(1101, 1)],
        comment_pages_by_number={
            1: [
                [
                    _comment_item(4101, user={"id": 9100, "login": "alice"}),
                    _comment_item(4102, user={"login": "bob"}),
                    _comment_item(4103, user={"login": "alice"}),
                ]
            ]
        },
    )
    c2 = _CommentFakeClient(
        issues=[_issue_item(1102, 1)],
        comment_pages_by_number={1: [[_comment_item(4104, user={"id": 9001, "login": "alice"})]]},
    )
    assert BackfillService(session, c1, tenant_id=t1.id, repo=r1).run().status == "ready"
    assert BackfillService(session, c2, tenant_id=t2.id, repo=r2).run().status == "ready"
    session.expire_all()

    rows_t1 = {
        c.github_id: c.author_login
        for c in session.exec(select(Comment).where(Comment.tenant_id == t1.id)).all()
    }
    assert rows_t1 == {4101: "alice", 4102: "bob", 4103: None}
    assert (
        session.exec(select(Comment).where(Comment.tenant_id == t2.id)).one().author_login
        == "alice"
    )

    grant_consent(session, t1.id, alice1.id, "ingestion")
    session.commit()
    c_rg = _CommentFakeClient(
        issues=[_issue_item(1101, 1)],
        comment_pages_by_number={1: [[_comment_item(4105, user={"login": "alice"})]]},
    )
    assert BackfillService(session, c_rg, tenant_id=t1.id, repo=r1).run().status == "ready"
    session.expire_all()
    assert (
        session.exec(select(Comment).where(Comment.github_id == 4105)).one().author_login == "alice"
    )


def test_comment_backfill_key_rotation_fail_closed_and_pagination_retry(
    session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    tenant, repo, alice, _bob = _seed(session, slug="cmt-key-rot", install_id=5501, repo_gh_id=5601)
    v1_secret = "synthetic-comment-marker-v1-secret-32b"
    v2_secret = "synthetic-comment-marker-v2-secret-32b"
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

    monkeypatch.setattr(settings, "withdrawal_marker_key_id", "v2")
    monkeypatch.setattr(settings, "withdrawal_marker_hmac_secret", v2_secret)
    monkeypatch.setattr(
        settings, "withdrawal_marker_previous_secrets", json.dumps({"v1": v1_secret})
    )
    p0 = [_comment_item(4201, user={"login": "alice"})]
    p1 = [_comment_item(4202, user={"login": "bob"})]

    partial_res = BackfillService(
        session,
        _CommentFakeClient(
            issues=[_issue_item(1201, 1)],
            comment_pages_by_number={1: [p0, p1]},
            fail_comment_page=(1, 1),
        ),
        tenant_id=tenant.id,
        repo=repo,
    ).run()
    assert partial_res.status == "partial"
    assert any("comments/reviews 1: RuntimeError" in err for err in partial_res.errors)
    session.expire_all()
    assert session.exec(select(Comment).where(Comment.github_id == 4201)).one().author_login is None
    assert session.exec(select(Comment).where(Comment.github_id == 4202)).first() is None

    retry_res = BackfillService(
        session,
        _CommentFakeClient(
            issues=[_issue_item(1201, 1)],
            comment_pages_by_number={1: [p0, p1]},
        ),
        tenant_id=tenant.id,
        repo=repo,
    ).run()
    assert retry_res.status == "ready"
    session.expire_all()
    assert session.exec(select(Comment).where(Comment.github_id == 4201)).one().author_login is None
    assert (
        session.exec(select(Comment).where(Comment.github_id == 4202)).one().author_login == "bob"
    )

    monkeypatch.setattr(settings, "withdrawal_marker_previous_secrets", None)
    fail_res = BackfillService(
        session,
        _CommentFakeClient(
            issues=[_issue_item(1201, 1)],
            comment_pages_by_number={1: [[_comment_item(4203, user={"login": "alice"})]]},
        ),
        tenant_id=tenant.id,
        repo=repo,
    ).run()
    assert fail_res.status == "partial"
    assert any("WithdrawalMarkerKeyError" in err for err in fail_res.errors)
    session.expire_all()
    assert session.exec(select(Comment).where(Comment.github_id == 4203)).first() is None


def test_pg_withdrawal_race_between_reviews_and_comments_fetches(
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

    db_name = f"test_cmt_race_{uuid.uuid4().hex[:12]}"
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
                s, slug="cmt-pg-race", install_id=5701, repo_gh_id=5801
            )
            tenant_id, repo_id, alice_id = tenant.id, repo.id, alice.id

        withdrawn_now = threading.Event()

        def _withdraw_before_comments(_number: int, _idx: int) -> None:
            # Fires during comment fetch right after _ingest_reviews committed,
            # proving no privacy lock is held between reviews and comments.
            if not withdrawn_now.is_set():
                with Session(eng) as s2:
                    _, changed = withdraw_consent(s2, tenant_id, alice_id, "ingestion")
                    assert changed is True
                    s2.commit()
                    withdrawn_now.set()

        client = _CommentFakeClient(
            prs=[_pr_item(2301, 1)],
            reviews_by_pr={
                1: [
                    {
                        "id": 3301,
                        "user": {"id": 9001, "login": "alice"},
                        "state": "APPROVED",
                        "submitted_at": "2026-10-02T00:00:00Z",
                    }
                ]
            },
            comment_pages_by_number={
                1: [[_comment_item(4301, user={"login": "alice"}, body="after withdraw")]]
            },
            on_comment_page=_withdraw_before_comments,
        )
        with Session(eng) as s_bf:
            repo_row = s_bf.get(Repository, repo_id)
            assert repo_row is not None
            res = BackfillService(s_bf, client, tenant_id=tenant_id, repo=repo_row).run()
            assert res.status == "ready"

        assert withdrawn_now.is_set()
        with Session(eng) as s_check:
            rev = s_check.exec(select(Review).where(Review.github_id == 3301)).one()
            cmt = s_check.exec(select(Comment).where(Comment.github_id == 4301)).one()
            assert rev.reviewer_login == "alice"
            assert cmt.author_login is None
            assert (cmt.parent_type, cmt.parent_id) == ("pr", 1)
            raw_cmt = s_check.exec(
                select(RawEvent).where(
                    RawEvent.repo_id == repo_id,
                    RawEvent.event_type == "backfill.comment",
                )
            ).one()
            assert raw_cmt.payload_json["user"] is None
            assert "alice" not in json.dumps(raw_cmt.payload_json).lower()
            _assert_payload_hash_matches(raw_cmt)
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
