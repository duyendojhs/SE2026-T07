"""Pull request backfill actor-filtering privacy tests (#177)."""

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
    Member,
    PullRequest,
    RawEvent,
    Repository,
    Tenant,
)


class _PullRequestFakeClient:
    def __init__(
        self,
        pages: list[list[dict[str, Any]]],
        *,
        on_page: Any = None,
        fail_on_page: int | None = None,
    ) -> None:
        self._pages = pages
        self._on_page = on_page
        self._fail_on_page = fail_on_page

    def paginate(
        self, path: str, *, params: dict[str, Any] | None = None
    ) -> Iterator[list[dict[str, Any]]]:
        if path.endswith("/pulls"):
            for idx, page in enumerate(self._pages):
                if self._on_page is not None:
                    self._on_page(idx)
                if self._fail_on_page is not None and idx == self._fail_on_page:
                    raise RuntimeError("page fetch failed")
                yield page
            return
        return


def _seed(
    session: Session,
    *,
    slug: str,
    install_id: int,
    repo_gh_id: int,
    grant_ai: bool = False,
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
    if grant_ai:
        grant_consent(session, tenant.id, alice.id, "ai_signal")
        grant_consent(session, tenant.id, bob.id, "ai_signal")
    session.commit()
    return tenant, repo, alice, bob


def _pr_item(
    gh_id: int,
    number: int,
    *,
    user: Any,
    merged_by: Any = None,
    closed_by: Any = None,
    assignee: Any = None,
    assignees: list[Any] | None = None,
    requested_reviewers: list[Any] | None = None,
    milestone_creator: Any = None,
    auto_merge_enabled_by: Any = None,
    head_ref: str = "feat/demo",
    head_user: Any = None,
    head_repo_owner: Any = None,
    base_user: Any = None,
    base_repo_owner: Any = None,
) -> dict[str, Any]:
    head: dict[str, Any] = {"ref": head_ref, "sha": "a" * 40}
    if head_user is not None:
        head["user"] = head_user
    if head_repo_owner is not None:
        head["repo"] = {"name": "fork", "owner": head_repo_owner}
    base: dict[str, Any] = {"ref": "main", "sha": "b" * 40}
    if base_user is not None:
        base["user"] = base_user
    if base_repo_owner is not None:
        base["repo"] = {"name": "repo", "owner": base_repo_owner}
    item: dict[str, Any] = {
        "id": gh_id,
        "number": number,
        "title": f"PR {number}",
        "state": "closed",
        "merged_at": "2026-10-03T00:00:00Z",
        "closed_at": "2026-10-03T00:00:00Z",
        "draft": False,
        "user": user,
        "head": head,
        "base": base,
        "merge_commit_sha": "c" * 40,
        "created_at": "2026-10-01T00:00:00Z",
        "updated_at": "2026-10-03T00:00:00Z",
    }
    if merged_by is not None:
        item["merged_by"] = merged_by
    if closed_by is not None:
        item["closed_by"] = closed_by
    if assignee is not None:
        item["assignee"] = assignee
    if assignees is not None:
        item["assignees"] = assignees
    if requested_reviewers is not None:
        item["requested_reviewers"] = requested_reviewers
    if milestone_creator is not None:
        item["milestone"] = {"number": 1, "title": "M1", "creator": milestone_creator}
    if auto_merge_enabled_by is not None:
        item["auto_merge"] = {"enabled_by": auto_merge_enabled_by}
    return item


def _assert_payload_hash_matches(ev: RawEvent) -> None:
    expected = hashlib.sha256(
        json.dumps(ev.payload_json, sort_keys=True, separators=(",", ":"), default=str).encode(
            "utf-8"
        )
    ).hexdigest()
    assert ev.payload_hash == expected


@pytest.mark.parametrize("stage", ["pending", "purged"])
def test_pr_backfill_filters_all_actor_roles_and_preserves_metadata_and_ai(
    session: Session, stage: str
) -> None:
    offset = 0 if stage == "pending" else 1
    tenant, repo, alice, _bob = _seed(
        session,
        slug=f"pr-bf-{stage}",
        install_id=7100 + offset,
        repo_gh_id=8100 + offset,
        grant_ai=True,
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

    alice_id = {"id": 9001, "login": "alice"}
    bob_id = {"id": 9002, "login": "bob"}
    pr_payload = _pr_item(
        2001,
        12,
        user=alice_id,
        merged_by=alice_id,
        closed_by=alice_id,
        assignee=alice_id,
        assignees=[alice_id, bob_id],
        requested_reviewers=[alice_id, bob_id],
        milestone_creator=alice_id,
        auto_merge_enabled_by=alice_id,
        head_ref="copilot/fix-177",
        head_user=alice_id,
        head_repo_owner=alice_id,
        base_user={"login": "alice"},
        base_repo_owner={"login": "alice"},
    )
    bot_pr = _pr_item(
        2002,
        13,
        user={"id": 42, "login": "dependabot[bot]", "type": "Bot"},
        requested_reviewers=[bob_id],
    )

    # Repeat backfill twice to verify idempotency and no restoration.
    for _ in range(2):
        res = BackfillService(
            session,
            _PullRequestFakeClient([[pr_payload, bot_pr]]),
            tenant_id=tenant.id,
            repo=repo,
        ).run()
        assert res.status == "ready"
        session.expire_all()

    pr = session.exec(select(PullRequest).where(PullRequest.github_id == 2001)).one()
    assert pr.author_login is None
    assert pr.title == "PR 12"
    assert pr.state == "merged"
    assert pr.base_branch == "main"
    assert pr.head_sha == "a" * 40
    assert pr.merge_commit_sha == "c" * 40
    # Workspace AI flag is still on (both members hold ai_signal); branch prefix survives.
    assert pr.ai_signal is True
    assert pr.ai_signal_reason == "branch_prefix"

    bot_row = session.exec(select(PullRequest).where(PullRequest.github_id == 2002)).one()
    assert bot_row.author_login == "dependabot[bot]"
    assert bot_row.ai_signal is True
    assert bot_row.ai_signal_reason == "bot"

    raw_rows = [
        ev
        for ev in session.exec(
            select(RawEvent).where(
                RawEvent.repo_id == repo.id,
                RawEvent.event_type == "backfill.pull_request",
            )
        ).all()
        if ev.payload_json.get("id") == 2001
    ]
    assert len(raw_rows) == 2
    for ev in raw_rows:
        pj = ev.payload_json
        assert pj["user"] is None
        assert pj["merged_by"] is None
        assert pj["closed_by"] is None
        assert pj["assignee"] is None
        assert pj["assignees"] == [bob_id]
        assert pj["requested_reviewers"] == [bob_id]
        assert pj["milestone"]["creator"] is None
        assert pj["auto_merge"]["enabled_by"] is None
        assert pj["head"]["user"] is None
        assert pj["head"]["repo"]["owner"] is None
        assert pj["base"]["user"] is None
        assert pj["base"]["repo"]["owner"] is None
        assert "alice" not in json.dumps(pj).lower()
        _assert_payload_hash_matches(ev)


def test_pr_backfill_id_precedence_regrant_tenant_isolation_and_ai_gate_off(
    session: Session,
) -> None:
    t1, r1, alice1, _bob1 = _seed(session, slug="pr-p-t1", install_id=7201, repo_gh_id=8201)
    t2, r2, _alice2, _bob2 = _seed(session, slug="pr-p-t2", install_id=7202, repo_gh_id=8202)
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
        _pr_item(
            3001,
            1,
            user={"id": 9100, "login": "alice"},
            requested_reviewers=[
                {"id": 9100, "login": "alice"},
                {"id": 9001, "login": "alice"},
            ],
            head_ref="copilot/no-ai-consent",
        ),
        # Unrelated Bob (Alice's display_name is "Bob") -> preserved.
        _pr_item(3002, 2, user={"login": "bob"}, assignees=[{"login": "bob"}]),
        # Login-only Alice -> redacted via active marker.
        _pr_item(3003, 3, user={"login": "alice"}, merged_by={"login": "alice"}),
    ]
    assert (
        BackfillService(session, _PullRequestFakeClient([items]), tenant_id=t1.id, repo=r1)
        .run()
        .status
        == "ready"
    )
    t2_item = _pr_item(
        3004,
        1,
        user={"id": 9001, "login": "alice"},
        requested_reviewers=[{"login": "alice"}],
    )
    assert (
        BackfillService(session, _PullRequestFakeClient([[t2_item]]), tenant_id=t2.id, repo=r2)
        .run()
        .status
        == "ready"
    )
    session.expire_all()

    ext = session.exec(select(PullRequest).where(PullRequest.github_id == 3001)).one()
    assert ext.author_login == "alice"
    # ai_signal consent is not granted in t1 -> stays False/None.
    assert ext.ai_signal is False
    assert ext.ai_signal_reason is None
    ext_raw = next(
        ev
        for ev in session.exec(
            select(RawEvent).where(
                RawEvent.repo_id == r1.id,
                RawEvent.event_type == "backfill.pull_request",
            )
        ).all()
        if ev.payload_json.get("id") == 3001
    )
    assert ext_raw.payload_json["requested_reviewers"] == [{"id": 9100, "login": "alice"}]

    bob_pr = session.exec(select(PullRequest).where(PullRequest.github_id == 3002)).one()
    assert bob_pr.author_login == "bob"

    redacted_pr = session.exec(select(PullRequest).where(PullRequest.github_id == 3003)).one()
    assert redacted_pr.author_login is None

    other_tenant = session.exec(select(PullRequest).where(PullRequest.github_id == 3004)).one()
    assert other_tenant.author_login == "alice"

    # Legitimate re-grant in T1 restores eligibility for future PR backfills.
    grant_consent(session, t1.id, alice1.id, "ingestion")
    session.commit()
    regrant_pr = _pr_item(
        3005, 5, user={"login": "alice"}, requested_reviewers=[{"login": "alice"}]
    )
    assert (
        BackfillService(session, _PullRequestFakeClient([[regrant_pr]]), tenant_id=t1.id, repo=r1)
        .run()
        .status
        == "ready"
    )
    session.expire_all()
    assert (
        session.exec(select(PullRequest).where(PullRequest.github_id == 3005)).one().author_login
        == "alice"
    )


def test_pr_backfill_key_rotation_fail_closed_and_pagination_retry(
    session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    tenant, repo, alice, _bob = _seed(session, slug="pr-key-rot", install_id=7301, repo_gh_id=8301)
    v1_secret = "synthetic-pr-marker-v1-secret-32b"
    v2_secret = "synthetic-pr-marker-v2-secret-32b"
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
    p0 = [
        _pr_item(
            4001,
            1,
            user={"login": "alice"},
            requested_reviewers=[{"login": "alice"}, {"login": "bob"}],
        )
    ]
    p1 = [_pr_item(4002, 2, user={"login": "bob"})]

    # Failure on page 2 leaves page 1 safely sanitized and committed.
    partial_res = BackfillService(
        session,
        _PullRequestFakeClient([p0, p1], fail_on_page=1),
        tenant_id=tenant.id,
        repo=repo,
    ).run()
    assert partial_res.status == "partial"
    assert any("pull_requests: RuntimeError" in err for err in partial_res.errors)
    session.expire_all()
    assert (
        session.exec(select(PullRequest).where(PullRequest.github_id == 4001)).one().author_login
        is None
    )
    assert session.exec(select(PullRequest).where(PullRequest.github_id == 4002)).first() is None

    # Retry succeeds and finishes page 2 without restoring Alice.
    retry_res = BackfillService(
        session,
        _PullRequestFakeClient([p0, p1]),
        tenant_id=tenant.id,
        repo=repo,
    ).run()
    assert retry_res.status == "ready"
    session.expire_all()
    assert (
        session.exec(select(PullRequest).where(PullRequest.github_id == 4001)).one().author_login
        is None
    )
    assert (
        session.exec(select(PullRequest).where(PullRequest.github_id == 4002)).one().author_login
        == "bob"
    )

    # Drop v1 while active v1 marker exists -> must fail closed.
    monkeypatch.setattr(settings, "withdrawal_marker_previous_secrets", None)
    p2 = [_pr_item(4003, 3, user={"login": "alice"})]
    fail_res = BackfillService(
        session,
        _PullRequestFakeClient([p2]),
        tenant_id=tenant.id,
        repo=repo,
    ).run()
    assert fail_res.status in ("partial", "error")
    assert any("WithdrawalMarkerKeyError" in err for err in fail_res.errors)
    session.expire_all()
    assert session.exec(select(PullRequest).where(PullRequest.github_id == 4003)).first() is None


def test_pg_pr_backfill_withdrawal_race_releases_locks_between_pages(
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

    db_name = f"test_pr_race_{uuid.uuid4().hex[:12]}"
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
                s, slug="pr-pg-race", install_id=7401, repo_gh_id=8401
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

        page0 = [_pr_item(5001, 1, user={"id": 9001, "login": "alice"})]
        page1 = [
            _pr_item(
                5002,
                2,
                user={"login": "alice"},
                merged_by={"login": "alice"},
                requested_reviewers=[{"login": "alice"}, {"login": "bob"}],
            )
        ]
        with Session(eng) as s_bf:
            repo_row = s_bf.get(Repository, repo_id)
            assert repo_row is not None
            res = BackfillService(
                s_bf,
                _PullRequestFakeClient([page0, page1], on_page=_withdraw_between_pages),
                tenant_id=tenant_id,
                repo=repo_row,
            ).run()
            assert res.status == "ready"

        assert withdrawn_now.is_set()
        with Session(eng) as s_check:
            pr1 = s_check.exec(select(PullRequest).where(PullRequest.github_id == 5001)).one()
            pr2 = s_check.exec(select(PullRequest).where(PullRequest.github_id == 5002)).one()
            assert pr1.author_login == "alice"
            assert pr2.author_login is None
            raw2 = [
                ev
                for ev in s_check.exec(
                    select(RawEvent).where(
                        RawEvent.repo_id == repo_id,
                        RawEvent.event_type == "backfill.pull_request",
                    )
                ).all()
                if ev.payload_json.get("id") == 5002
            ]
            assert len(raw2) == 1
            assert raw2[0].payload_json["requested_reviewers"] == [{"login": "bob"}]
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
