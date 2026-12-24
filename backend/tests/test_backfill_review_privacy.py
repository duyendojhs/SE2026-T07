"""Review backfill actor-filtering privacy tests (#177)."""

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
    Installation,
    Member,
    PullRequest,
    RawEvent,
    Repository,
    Review,
    Tenant,
)


class _ReviewFakeClient:
    def __init__(
        self,
        pr_items: list[dict[str, Any]],
        review_pages: list[list[dict[str, Any]]],
        *,
        on_review_page: Any = None,
        fail_review_page: int | None = None,
    ) -> None:
        self._pr_items = pr_items
        self._review_pages = review_pages
        self._on_review_page = on_review_page
        self._fail_review_page = fail_review_page

    def paginate(
        self, path: str, *, params: dict[str, Any] | None = None
    ) -> Iterator[list[dict[str, Any]]]:
        if path.endswith("/pulls"):
            yield self._pr_items
            return
        if path.endswith("/reviews"):
            for idx, page in enumerate(self._review_pages):
                if self._on_review_page is not None:
                    self._on_review_page(idx)
                if self._fail_review_page is not None and idx == self._fail_review_page:
                    raise RuntimeError("review page fetch failed")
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


def _pr_item(gh_id: int, number: int) -> dict[str, Any]:
    return {
        "id": gh_id,
        "number": number,
        "title": f"PR {number}",
        "state": "open",
        "draft": False,
        "user": {"id": 9002, "login": "bob"},
        "head": {"ref": "feat/review", "sha": "a" * 40},
        "base": {"ref": "main", "sha": "b" * 40},
        "created_at": "2026-10-01T00:00:00Z",
        "updated_at": "2026-10-03T00:00:00Z",
    }


def _review_item(
    gh_id: int,
    *,
    user: Any,
    state: str = "APPROVED",
    submitted_at: str = "2026-10-02T00:00:00Z",
) -> dict[str, Any]:
    return {
        "id": gh_id,
        "user": user,
        "state": state,
        "submitted_at": submitted_at,
    }


def _assert_payload_hash_matches(ev: RawEvent) -> None:
    expected = hashlib.sha256(
        json.dumps(ev.payload_json, sort_keys=True, separators=(",", ":"), default=str).encode(
            "utf-8"
        )
    ).hexdigest()
    assert ev.payload_hash == expected


@pytest.mark.parametrize("stage", ["pending", "purged"])
def test_review_backfill_redacts_withdrawn_reviewer_and_preserves_metadata(
    session: Session, stage: str
) -> None:
    offset = 0 if stage == "pending" else 1
    tenant, repo, alice, _bob = _seed(
        session,
        slug=f"rev-bf-{stage}",
        install_id=6100 + offset,
        repo_gh_id=6200 + offset,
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

    reviews = [
        _review_item(
            3001,
            user={"id": 9001, "login": "alice"},
            state="APPROVED",
            submitted_at="2026-10-02T12:34:56Z",
        ),
        _review_item(
            3002,
            user={"login": "alice"},
            state="CHANGES_REQUESTED",
            submitted_at="2026-10-02T13:00:00Z",
        ),
        _review_item(
            3003,
            user={"id": 9002, "login": "bob"},
            state="COMMENTED",
            submitted_at="2026-10-02T14:00:00Z",
        ),
    ]
    for _ in range(2):
        res = BackfillService(
            session,
            _ReviewFakeClient([_pr_item(2001, 12)], [reviews]),
            tenant_id=tenant.id,
            repo=repo,
        ).run()
        assert res.status == "ready"
        session.expire_all()

    pr = session.exec(select(PullRequest).where(PullRequest.github_id == 2001)).one()
    by_id = {
        r.github_id: r
        for r in session.exec(select(Review).where(Review.tenant_id == tenant.id)).all()
    }
    assert by_id[3001].reviewer_login is None
    assert by_id[3001].state == "APPROVED"
    assert by_id[3001].pr_id == pr.id
    assert by_id[3001].submitted_at is not None
    assert by_id[3001].submitted_at.replace(tzinfo=UTC) == datetime(
        2026, 10, 2, 12, 34, 56, tzinfo=UTC
    )
    assert by_id[3002].reviewer_login is None
    assert by_id[3002].state == "CHANGES_REQUESTED"
    assert by_id[3003].reviewer_login == "bob"
    assert by_id[3003].state == "COMMENTED"

    raw_rows = session.exec(
        select(RawEvent).where(
            RawEvent.repo_id == repo.id,
            RawEvent.event_type == "backfill.review",
        )
    ).all()
    assert len(raw_rows) == 6
    for ev in raw_rows:
        _assert_payload_hash_matches(ev)
        if ev.payload_json["id"] in (3001, 3002):
            assert ev.payload_json["user"] is None
            assert "alice" not in json.dumps(ev.payload_json).lower()
        else:
            assert ev.payload_json["user"] == {"id": 9002, "login": "bob"}


def test_review_backfill_id_precedence_regrant_and_tenant_isolation(
    session: Session,
) -> None:
    t1, r1, alice1, _bob1 = _seed(session, slug="rev-p-t1", install_id=6301, repo_gh_id=6401)
    t2, r2, _alice2, _bob2 = _seed(session, slug="rev-p-t2", install_id=6302, repo_gh_id=6402)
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

    reviews_t1 = [
        _review_item(3101, user={"id": 9100, "login": "alice"}),
        _review_item(3102, user={"login": "bob"}),
        _review_item(3103, user={"login": "alice"}),
    ]
    assert (
        BackfillService(
            session, _ReviewFakeClient([_pr_item(2101, 1)], [reviews_t1]), tenant_id=t1.id, repo=r1
        )
        .run()
        .status
        == "ready"
    )
    assert (
        BackfillService(
            session,
            _ReviewFakeClient(
                [_pr_item(2102, 1)], [[_review_item(3104, user={"id": 9001, "login": "alice"})]]
            ),
            tenant_id=t2.id,
            repo=r2,
        )
        .run()
        .status
        == "ready"
    )
    session.expire_all()

    rows_t1 = {
        r.github_id: r.reviewer_login
        for r in session.exec(select(Review).where(Review.tenant_id == t1.id)).all()
    }
    assert rows_t1 == {3101: "alice", 3102: "bob", 3103: None}
    assert (
        session.exec(select(Review).where(Review.tenant_id == t2.id)).one().reviewer_login
        == "alice"
    )

    grant_consent(session, t1.id, alice1.id, "ingestion")
    session.commit()
    assert (
        BackfillService(
            session,
            _ReviewFakeClient([_pr_item(2101, 1)], [[_review_item(3105, user={"login": "alice"})]]),
            tenant_id=t1.id,
            repo=r1,
        )
        .run()
        .status
        == "ready"
    )
    session.expire_all()
    assert (
        session.exec(select(Review).where(Review.github_id == 3105)).one().reviewer_login == "alice"
    )


def test_review_backfill_key_rotation_fail_closed_and_pagination_retry(
    session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    tenant, repo, alice, _bob = _seed(session, slug="rev-key-rot", install_id=6501, repo_gh_id=6601)
    v1_secret = "synthetic-review-marker-v1-secret-32b"
    v2_secret = "synthetic-review-marker-v2-secret-32b"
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
    p0 = [_review_item(3201, user={"login": "alice"})]
    p1 = [_review_item(3202, user={"login": "bob"})]

    partial_res = BackfillService(
        session,
        _ReviewFakeClient([_pr_item(2201, 1)], [p0, p1], fail_review_page=1),
        tenant_id=tenant.id,
        repo=repo,
    ).run()
    assert partial_res.status == "partial"
    assert any("comments/reviews 1: RuntimeError" in err for err in partial_res.errors)
    session.expire_all()
    assert session.exec(select(Review).where(Review.github_id == 3201)).one().reviewer_login is None
    assert session.exec(select(Review).where(Review.github_id == 3202)).first() is None

    retry_res = BackfillService(
        session,
        _ReviewFakeClient([_pr_item(2201, 1)], [p0, p1]),
        tenant_id=tenant.id,
        repo=repo,
    ).run()
    assert retry_res.status == "ready"
    session.expire_all()
    assert session.exec(select(Review).where(Review.github_id == 3201)).one().reviewer_login is None
    assert (
        session.exec(select(Review).where(Review.github_id == 3202)).one().reviewer_login == "bob"
    )

    monkeypatch.setattr(settings, "withdrawal_marker_previous_secrets", None)
    fail_res = BackfillService(
        session,
        _ReviewFakeClient([_pr_item(2201, 1)], [[_review_item(3203, user={"login": "alice"})]]),
        tenant_id=tenant.id,
        repo=repo,
    ).run()
    assert fail_res.status == "partial"
    assert any("WithdrawalMarkerKeyError" in err for err in fail_res.errors)
    session.expire_all()
    assert session.exec(select(Review).where(Review.github_id == 3203)).first() is None


def test_pg_review_backfill_withdrawal_race_releases_locks_between_pages(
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

    db_name = f"test_rev_race_{uuid.uuid4().hex[:12]}"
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
                s, slug="rev-pg-race", install_id=6701, repo_gh_id=6801
            )
            tenant_id, repo_id, alice_id = tenant.id, repo.id, alice.id

        withdrawn_now = threading.Event()

        def _withdraw_between_pages(idx: int) -> None:
            if idx == 1 and not withdrawn_now.is_set():
                with Session(eng) as s2:
                    _, changed = withdraw_consent(s2, tenant_id, alice_id, "ingestion")
                    assert changed is True
                    s2.commit()
                    withdrawn_now.set()

        p0 = [_review_item(3301, user={"id": 9001, "login": "alice"})]
        p1 = [_review_item(3302, user={"login": "alice"})]
        with Session(eng) as s_bf:
            repo_row = s_bf.get(Repository, repo_id)
            assert repo_row is not None
            res = BackfillService(
                s_bf,
                _ReviewFakeClient(
                    [_pr_item(2301, 1)], [p0, p1], on_review_page=_withdraw_between_pages
                ),
                tenant_id=tenant_id,
                repo=repo_row,
            ).run()
            assert res.status == "ready"

        assert withdrawn_now.is_set()
        with Session(eng) as s_check:
            r1 = s_check.exec(select(Review).where(Review.github_id == 3301)).one()
            r2 = s_check.exec(select(Review).where(Review.github_id == 3302)).one()
            assert r1.reviewer_login == "alice"
            assert r2.reviewer_login is None
            raw2 = [
                ev
                for ev in s_check.exec(
                    select(RawEvent).where(
                        RawEvent.repo_id == repo_id,
                        RawEvent.event_type == "backfill.review",
                    )
                ).all()
                if ev.payload_json.get("id") == 3302
            ]
            assert len(raw2) == 1
            assert raw2[0].payload_json["user"] is None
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
