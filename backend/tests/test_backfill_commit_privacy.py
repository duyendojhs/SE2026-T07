"""Withdrawn commit-author redaction tests for backfill paths (#177)."""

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
from sqlalchemy import create_engine, event, text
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
    Commit,
    Installation,
    Member,
    PullRequest,
    RawEvent,
    Repository,
    Tenant,
)


class _CommitFakeClient:
    def __init__(
        self,
        commits: list[dict[str, Any]],
        pr_commits: list[dict[str, Any]] | None = None,
        *,
        on_paginate: Any = None,
    ) -> None:
        self._commits = commits
        self._pr_commits = pr_commits if pr_commits is not None else commits
        self._on_paginate = on_paginate

    def pull_request_size(self, full_name: str, number: int) -> dict[str, int] | None:
        return {"additions": 12, "deletions": 3, "changedFiles": 2}

    def pull_request_files(self, full_name: str, number: int) -> list[dict[str, Any]]:
        return []

    def paginate(
        self, path: str, *, params: dict[str, Any] | None = None
    ) -> Iterator[list[dict[str, Any]]]:
        if path.endswith(("/issues", "/reviews", "/comments")):
            return
        if path.endswith("/pulls"):
            yield [
                {
                    "id": 2001,
                    "number": 12,
                    "title": "PR",
                    "state": "open",
                    "draft": False,
                    "user": {"id": 9002, "login": "bob"},
                    "base": {"ref": "main"},
                    "head": {"sha": "a" * 40},
                    "created_at": "2026-10-01T00:00:00Z",
                    "updated_at": "2026-10-03T00:00:00Z",
                }
            ]
            return
        if path.endswith("/pulls/12/commits"):
            if self._on_paginate is not None:
                self._on_paginate(path)
            yield self._pr_commits
            return
        if path.endswith("/commits"):
            if self._on_paginate is not None:
                self._on_paginate(path)
            yield self._commits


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


def _commit_payload(
    sha: str,
    author: dict[str, Any] | None,
    *,
    name: str = "Alice Example",
    email: str = "alice@example.invalid",
    message: str = "feat: work\n\nCo-authored-by: Tool <tool@example.invalid>",
) -> dict[str, Any]:
    return {
        "sha": sha,
        "author": author,
        "commit": {
            "author": {
                "name": name,
                "email": email,
                "date": "2026-10-02T00:00:00Z",
            },
            "message": message,
        },
    }


@pytest.mark.parametrize("stage", ["pending", "purged"])
@pytest.mark.parametrize("role", ["author", "committer"])
@pytest.mark.parametrize(
    "withdrawn_actor",
    [
        pytest.param({"login": "alice"}, id="missing-id"),
        pytest.param({"id": None, "login": "alice"}, id="null-id"),
        pytest.param({"id": True, "login": "alice"}, id="boolean-true-id"),
        pytest.param({"id": False, "login": "alice"}, id="boolean-false-id"),
        pytest.param({"id": "9001", "login": "alice"}, id="string-id"),
        pytest.param({"id": 0, "login": "alice"}, id="zero-id"),
        pytest.param({"id": -1, "login": "alice"}, id="negative-id"),
        pytest.param({"id": 9001.5, "login": "alice"}, id="non-integer-id"),
    ],
)
def test_backfill_redacts_withdrawn_commit_author_on_repo_and_pr_paths(
    session: Session, stage: str, role: str, withdrawn_actor: dict[str, Any]
) -> None:
    tenant, repo, alice, bob = _seed(
        session,
        slug=f"bf-{stage}",
        install_id=7100 if stage == "pending" else 7101,
        repo_gh_id=8100 if stage == "pending" else 8101,
    )
    # Grant AI signal to everyone so we verify AI gate stays intact.
    grant_consent(session, tenant.id, alice.id, "ai_signal")
    grant_consent(session, tenant.id, bob.id, "ai_signal")
    session.commit()

    unrelated_actor = {"id": 9002, "login": "bob"}
    bad_commit = _commit_payload(
        "f" * 40,
        unrelated_actor if role == "committer" else withdrawn_actor,
        name="Bob Real" if role == "committer" else "Bad Identity",
        email="bob@example.invalid" if role == "committer" else "bad@example.invalid",
        message="fix: invalid actor id",
    )
    bad_commit["committer"] = withdrawn_actor if role == "committer" else unrelated_actor
    bad_commit["commit"]["committer"] = {
        "name": "Bad Identity" if role == "committer" else "Bob Real",
        "email": "bad@example.invalid" if role == "committer" else "bob@example.invalid",
        "date": "2026-10-02T00:00:00Z",
    }
    commits = [
        _commit_payload("a" * 40, {"id": 9001, "login": "alice"}),
        _commit_payload(
            "b" * 40,
            {"id": 9002, "login": "bob"},
            name="Bob Real",
            email="bob@example.invalid",
            message="fix: bob",
        ),
        _commit_payload(
            "c" * 40,
            {"id": 9100, "login": "alice"},
            name="External Alice",
            email="ext@example.invalid",
            message="fix: ext",
        ),
        _commit_payload(
            "d" * 40,
            None,
            name="Alice Example",
            email="unlinked@example.invalid",
            message="fix: unlinked",
        ),
        _commit_payload(
            "e" * 40,
            {},
            name="Bob",
            email="unlinked-bob@example.invalid",
            message="fix: unlinked-bob",
        ),
        bad_commit,
    ]
    withdraw_consent(session, tenant.id, alice.id, "ingestion")
    session.commit()
    if stage == "purged":
        status, _ = execute_member_purge(
            session, tenant_id=tenant.id, member_id=alice.id, require_withdrawn_ingestion=True
        )
        assert status == "purged"

    pr_commits = [
        *commits,
        _commit_payload(
            "0" * 40,
            {"id": 9001, "login": "alice"},
            message="feat: pr-only\n\nCo-authored-by: Tool <t@example.invalid>",
        ),
    ]
    client = _CommitFakeClient(commits, pr_commits=pr_commits)
    # Repeated backfill must never restore the withdrawn login or raw payload.
    for _ in range(2):
        res = BackfillService(session, client, tenant_id=tenant.id, repo=repo).run()
        assert res.status == "ready"
        session.expire_all()

    by_sha = {c.sha: c for c in session.exec(select(Commit).where(Commit.repo_id == repo.id)).all()}
    pr = session.exec(select(PullRequest).where(PullRequest.repo_id == repo.id)).one()

    assert by_sha["a" * 40].author_login is None
    assert by_sha["a" * 40].pr_id == pr.id
    assert by_sha["a" * 40].ai_coauthored is True
    assert by_sha["0" * 40].author_login is None
    assert by_sha["0" * 40].pr_id == pr.id
    assert by_sha["0" * 40].ai_coauthored is True
    assert pr.additions == 12
    assert pr.deletions == 3
    assert pr.changed_files == 2
    assert pr.ai_signal is True
    assert pr.ai_signal_reason == "trailer"

    # Unrelated consented actors and unlinked names remain intact; external non-member is redacted.
    assert by_sha["b" * 40].author_login == "bob"
    assert by_sha["c" * 40].author_login is None
    assert by_sha["d" * 40].author_login == "Alice Example"
    assert by_sha["e" * 40].author_login == "Bob"
    expected_bad_author = None if role == "author" else "bob"
    assert by_sha["f" * 40].author_login == expected_bad_author

    raw_commits = session.exec(
        select(RawEvent).where(
            RawEvent.repo_id == repo.id, RawEvent.event_type == "backfill.commit"
        )
    ).all()
    for ev in raw_commits:
        if ev.payload_json["sha"] == "a" * 40:
            assert ev.payload_json["author"] is None
            assert "name" not in ev.payload_json["commit"]["author"]
            assert "email" not in ev.payload_json["commit"]["author"]
            assert "alice" not in json.dumps(ev.payload_json).lower()
            expected_hash = hashlib.sha256(
                json.dumps(
                    ev.payload_json, sort_keys=True, separators=(",", ":"), default=str
                ).encode("utf-8")
            ).hexdigest()
            assert ev.payload_hash == expected_hash
        elif ev.payload_json["sha"] == "f" * 40:
            assert ev.payload_json[role] is None
            assert "name" not in ev.payload_json["commit"][role]
            assert "email" not in ev.payload_json["commit"][role]
            assert "alice" not in json.dumps(ev.payload_json).lower()
            expected_hash = hashlib.sha256(
                json.dumps(
                    ev.payload_json,
                    sort_keys=True,
                    separators=(",", ":"),
                    default=str,
                ).encode("utf-8")
            ).hexdigest()
            assert ev.payload_hash == expected_hash


def test_backfill_commit_redaction_is_tenant_isolated(session: Session) -> None:
    t1, r1, alice1, _bob1 = _seed(session, slug="iso-t1", install_id=7201, repo_gh_id=8201)
    t2, r2, _alice2, _bob2 = _seed(session, slug="iso-t2", install_id=7202, repo_gh_id=8202)
    withdraw_consent(session, t1.id, alice1.id, "ingestion")
    session.commit()

    payload = [_commit_payload("1" * 40, {"id": 9001, "login": "alice"}, message="feat: shared")]
    BackfillService(session, _CommitFakeClient(payload), tenant_id=t1.id, repo=r1).run()
    BackfillService(session, _CommitFakeClient(payload), tenant_id=t2.id, repo=r2).run()
    session.expire_all()

    c1 = session.exec(select(Commit).where(Commit.tenant_id == t1.id)).one()
    c2 = session.exec(select(Commit).where(Commit.tenant_id == t2.id)).one()
    assert c1.author_login is None
    assert c2.author_login == "alice"


def test_pg_backfill_rechecks_concurrent_withdrawal_without_holding_locks_on_fetch(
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

    db_name = f"test_bf_race_{uuid.uuid4().hex[:12]}"
    isolated_url = parent_url.set(database=db_name)
    isolated_url_str = isolated_url.render_as_string(hide_password=False)
    admin = create_engine(parent_url, isolation_level="AUTOCOMMIT", poolclass=NullPool)
    created_db = False
    eng = None
    try:
        with admin.connect() as conn:
            conn.execute(text(f'CREATE DATABASE "{db_name}"'))
            created_db = True
        monkeypatch.setattr(settings, "database_url", isolated_url_str)
        monkeypatch.setenv("DATABASE_URL", isolated_url_str)
        cfg = Config()
        cfg.set_main_option("script_location", str(Path(__file__).resolve().parents[1] / "alembic"))
        command.upgrade(cfg, "head")
        eng = create_engine(isolated_url_str, poolclass=NullPool)
        slug = f"race-{uuid.uuid4().hex[:8]}"
        with Session(eng) as s:
            tenant, repo, alice, _bob = _seed(
                s,
                slug=slug,
                install_id=730000 + uuid.uuid4().int % 9000,
                repo_gh_id=830000 + uuid.uuid4().int % 9000,
            )
            tenant_id, repo_id, alice_id = tenant.id, repo.id, alice.id

        withdrawn_during_fetch = threading.Event()
        errors: list[BaseException] = []

        def _withdraw_while_fetching(path: str) -> None:
            if not path.endswith("/commits") or path.endswith("/pulls/12/commits"):
                return
            if withdrawn_during_fetch.is_set():
                return
            # Proves backfill holds NO member/tenant lock during network paginate():
            # a separate connection can acquire the member lock and commit immediately.
            with Session(eng) as s2:
                try:
                    _, changed = withdraw_consent(s2, tenant_id, alice_id, "ingestion")
                    assert changed is True
                    s2.commit()
                    withdrawn_during_fetch.set()
                except BaseException as exc:  # pragma: no cover - surfaced below
                    errors.append(exc)
                    raise

        payload = [_commit_payload("9" * 40, {"id": 9001, "login": "alice"}, message="feat: race")]
        client = _CommitFakeClient(payload, on_paginate=_withdraw_while_fetching)
        with Session(eng) as s_bf:
            repo_row = s_bf.get(Repository, repo_id)
            assert repo_row is not None
            res = BackfillService(s_bf, client, tenant_id=tenant_id, repo=repo_row).run()
            assert res.status == "ready"

        assert not errors
        assert withdrawn_during_fetch.is_set()
        with Session(eng) as s_check:
            row = s_check.exec(
                select(Commit).where(Commit.repo_id == repo_id, Commit.sha == "9" * 40)
            ).one()
            assert row.author_login is None
            raw_ev = s_check.exec(
                select(RawEvent).where(
                    RawEvent.repo_id == repo_id, RawEvent.event_type == "backfill.commit"
                )
            ).one()
            assert raw_ev.payload_json["author"] is None
            assert "alice" not in json.dumps(raw_ev.payload_json).lower()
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


def _assert_payload_hash_matches(ev: RawEvent) -> None:
    expected = hashlib.sha256(
        json.dumps(ev.payload_json, sort_keys=True, separators=(",", ":"), default=str).encode(
            "utf-8"
        )
    ).hexdigest()
    assert ev.payload_hash == expected


@pytest.mark.parametrize("stage", ["pending", "purged"])
@pytest.mark.parametrize("mode", ["same", "other", "committer_only"])
def test_backfill_redacts_withdrawn_committers_independently(
    session: Session, stage: str, mode: str
) -> None:
    id_offset = (0 if stage == "pending" else 10) + {"same": 0, "other": 1, "committer_only": 2}[
        mode
    ]
    tenant, repo, alice, _bob = _seed(
        session,
        slug=f"committer-{stage}-{mode}",
        install_id=7900 + id_offset,
        repo_gh_id=8900 + id_offset,
    )
    withdraw_consent(session, tenant.id, alice.id, "ingestion")
    session.commit()
    if stage == "purged":
        result, _ = execute_member_purge(
            session,
            tenant_id=tenant.id,
            member_id=alice.id,
            require_withdrawn_ingestion=True,
        )
        assert result == "purged"

    alice_actor = {"id": 9001, "login": "alice"}
    bob_actor = {"id": 9002, "login": "bob"}
    if mode == "same":
        author, committer = alice_actor, alice_actor
        author_name, committer_name = "Alice Example", "Alice Example"
    elif mode == "other":
        author, committer = alice_actor, bob_actor
        author_name, committer_name = "Alice Example", "Bob"
    else:
        author, committer = bob_actor, alice_actor
        author_name, committer_name = "Bob", "Alice Example"

    item = _commit_payload(
        "c" * 40,
        author,
        name=author_name,
        email="author@example.invalid",
        message="feat: committer test",
    )
    item["committer"] = committer
    item["commit"]["committer"] = {
        "name": committer_name,
        "email": "committer@example.invalid",
        "date": "2026-10-02T01:00:00Z",
    }
    client = _CommitFakeClient([item])
    res = BackfillService(session, client, tenant_id=tenant.id, repo=repo).run()
    assert res.status == "ready"
    session.expire_all()

    row = session.exec(select(Commit).where(Commit.repo_id == repo.id)).one()
    pr = session.exec(select(PullRequest).where(PullRequest.repo_id == repo.id)).one()
    ev = session.exec(
        select(RawEvent).where(
            RawEvent.repo_id == repo.id, RawEvent.event_type == "backfill.commit"
        )
    ).one()
    raw = ev.payload_json
    _assert_payload_hash_matches(ev)
    assert pr.additions == 12
    assert pr.deletions == 3
    assert pr.changed_files == 2
    assert raw["commit"]["author"]["date"] == "2026-10-02T00:00:00Z"
    assert raw["commit"]["committer"]["date"] == "2026-10-02T01:00:00Z"

    if mode == "same":
        assert row.author_login is None
        assert raw["author"] is None
        assert raw["committer"] is None
        assert "name" not in raw["commit"]["author"]
        assert "email" not in raw["commit"]["author"]
        assert "name" not in raw["commit"]["committer"]
        assert "email" not in raw["commit"]["committer"]
        assert "Alice Example" not in str(raw)
        assert "9001" not in str(raw)
    elif mode == "other":
        assert row.author_login is None
        assert raw["author"] is None
        assert raw["committer"]["login"] == "bob"
        assert "name" not in raw["commit"]["committer"]
        assert "email" not in raw["commit"]["committer"]
        assert "Alice Example" not in str(raw)
        assert "9001" not in str(raw)
    else:
        assert row.author_login == "bob"
        assert raw["author"]["login"] == "bob"
        assert "name" not in raw["commit"]["author"]
        assert "email" not in raw["commit"]["author"]
        assert raw["committer"] is None
        assert "name" not in raw["commit"]["committer"]
        assert "email" not in raw["commit"]["committer"]
        assert "Alice Example" not in str(raw)
        assert "9001" not in str(raw)


class _MultiPrCommitClient:
    def __init__(
        self,
        repo_commits: list[dict[str, Any]],
        pr_commits_by_number: dict[int, list[dict[str, Any]]],
        *,
        on_paginate: Any = None,
    ) -> None:
        self._repo_commits = repo_commits
        self._pr_commits = pr_commits_by_number
        self._on_paginate = on_paginate

    def pull_request_size(self, full_name: str, number: int) -> dict[str, int] | None:
        return {"additions": 4, "deletions": 1, "changedFiles": 1}

    def pull_request_files(self, full_name: str, number: int) -> list[dict[str, Any]]:
        return []

    def paginate(
        self, path: str, *, params: dict[str, Any] | None = None
    ) -> Iterator[list[dict[str, Any]]]:
        if path.endswith(("/issues", "/reviews", "/comments")):
            return
        if path.endswith("/pulls"):
            yield [
                {
                    "id": 2000 + num,
                    "number": num,
                    "title": f"PR {num}",
                    "state": "open",
                    "draft": False,
                    "user": {"id": 9002, "login": "bob"},
                    "base": {"ref": "main"},
                    "head": {"sha": "a" * 40},
                    "created_at": "2026-10-01T00:00:00Z",
                    "updated_at": "2026-10-03T00:00:00Z",
                }
                for num in sorted(self._pr_commits)
            ]
            return
        if path.endswith("/commits"):
            if self._on_paginate is not None:
                self._on_paginate(path)
            for num, items in self._pr_commits.items():
                if path.endswith(f"/pulls/{num}/commits"):
                    yield items
                    return
            yield self._repo_commits


@pytest.mark.parametrize("mode", ["pr_null", "repo_null"])
def test_backfill_reconciles_partial_commit_payloads_across_repo_and_pr(
    session: Session, mode: str
) -> None:
    tenant, repo, alice, _bob = _seed(
        session,
        slug=f"reconcile-{mode}",
        install_id=8100 if mode == "pr_null" else 8101,
        repo_gh_id=9100 if mode == "pr_null" else 9101,
    )
    withdraw_consent(session, tenant.id, alice.id, "ingestion")
    session.commit()
    assert (
        execute_member_purge(
            session, tenant_id=tenant.id, member_id=alice.id, require_withdrawn_ingestion=True
        )[0]
        == "purged"
    )

    alice_actor = {"id": 9001, "login": "alice"}
    repo_item = _commit_payload("a" * 40, None if mode == "repo_null" else alice_actor)
    pr_item = _commit_payload("a" * 40, None if mode == "pr_null" else alice_actor)
    # Unrelated unlinked-author control must stay untouched.
    unlinked_ctrl = _commit_payload("e" * 40, None, name="Alice Example", email="u@example.invalid")

    client = _CommitFakeClient([repo_item, unlinked_ctrl], [pr_item, unlinked_ctrl])
    assert BackfillService(session, client, tenant_id=tenant.id, repo=repo).run().status == "ready"
    session.expire_all()

    by_sha = {c.sha: c for c in session.exec(select(Commit).where(Commit.repo_id == repo.id)).all()}
    assert by_sha["a" * 40].author_login is None
    assert by_sha["e" * 40].author_login == "Alice Example"

    raw_rows = session.exec(
        select(RawEvent).where(
            RawEvent.repo_id == repo.id, RawEvent.event_type == "backfill.commit"
        )
    ).all()
    raw_by_sha = {ev.payload_json["sha"]: ev for ev in raw_rows}
    assert "Alice Example" not in str(raw_by_sha["a" * 40].payload_json)
    assert "9001" not in str(raw_by_sha["a" * 40].payload_json)
    assert "email" not in raw_by_sha["a" * 40].payload_json["commit"]["author"]
    _assert_payload_hash_matches(raw_by_sha["a" * 40])
    assert "name" not in raw_by_sha["e" * 40].payload_json["commit"]["author"]
    assert "email" not in raw_by_sha["e" * 40].payload_json["commit"]["author"]


@pytest.mark.parametrize("first_has_id", [True, False])
def test_backfill_reconciles_same_sha_across_multiple_prs_and_repeat_sync(
    session: Session, first_has_id: bool
) -> None:
    tenant, repo, alice, _bob = _seed(
        session,
        slug=f"multipr-{first_has_id}",
        install_id=8200 if first_has_id else 8201,
        repo_gh_id=9200 if first_has_id else 9201,
    )
    withdraw_consent(session, tenant.id, alice.id, "ingestion")
    session.commit()

    alice_actor = {"id": 9001, "login": "alice"}
    linked = _commit_payload("a" * 40, alice_actor)
    partial = _commit_payload("a" * 40, None)
    pr_map = {12: [linked if first_has_id else partial], 13: [partial if first_has_id else linked]}
    client = _MultiPrCommitClient([partial], pr_map)
    assert BackfillService(session, client, tenant_id=tenant.id, repo=repo).run().status == "ready"
    session.expire_all()

    row = session.exec(select(Commit).where(Commit.repo_id == repo.id)).one()
    raw_ev = session.exec(
        select(RawEvent).where(
            RawEvent.repo_id == repo.id, RawEvent.event_type == "backfill.commit"
        )
    ).one()
    assert row.author_login is None
    assert "Alice Example" not in str(raw_ev.payload_json)
    assert "9001" not in str(raw_ev.payload_json)
    _assert_payload_hash_matches(raw_ev)

    # Repeated sync with a fresh BackfillService receiving only partial data
    # must not restore the withdrawn author_login on the Commit row.
    partial_only = _MultiPrCommitClient([partial], {12: [partial], 13: [partial]})
    assert (
        BackfillService(session, partial_only, tenant_id=tenant.id, repo=repo).run().status
        == "ready"
    )
    session.expire_all()
    row_after = session.exec(select(Commit).where(Commit.repo_id == repo.id)).one()
    assert row_after.author_login is None


def test_pg_withdrawal_racing_between_repo_and_pr_commits_reconciles_raw(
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

    db_name = f"test_bf_reconcile_{uuid.uuid4().hex[:12]}"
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
            tenant, repo, alice, _bob = _seed(s, slug="race-pr", install_id=8301, repo_gh_id=9301)
            tenant_id, repo_id, alice_id = tenant.id, repo.id, alice.id

        withdrawn_now = threading.Event()

        def _withdraw_on_pr_commits(path: str) -> None:
            if path.endswith("/pulls/12/commits") and not withdrawn_now.is_set():
                with Session(eng) as s2:
                    _, changed = withdraw_consent(s2, tenant_id, alice_id, "ingestion")
                    assert changed is True
                    s2.commit()
                    withdrawn_now.set()

        partial_repo = _commit_payload("7" * 40, None)
        linked_pr = _commit_payload("7" * 40, {"id": 9001, "login": "alice"})
        client = _MultiPrCommitClient(
            [partial_repo], {12: [linked_pr]}, on_paginate=_withdraw_on_pr_commits
        )
        with Session(eng) as s_bf:
            repo_row = s_bf.get(Repository, repo_id)
            assert repo_row is not None
            assert (
                BackfillService(s_bf, client, tenant_id=tenant_id, repo=repo_row).run().status
                == "ready"
            )

        assert withdrawn_now.is_set()
        with Session(eng) as s_check:
            row = s_check.exec(
                select(Commit).where(Commit.repo_id == repo_id, Commit.sha == "7" * 40)
            ).one()
            raw_ev = s_check.exec(
                select(RawEvent).where(
                    RawEvent.repo_id == repo_id, RawEvent.event_type == "backfill.commit"
                )
            ).one()
            assert row.author_login is None
            assert "Alice Example" not in str(raw_ev.payload_json)
            assert "9001" not in str(raw_ev.payload_json)
            _assert_payload_hash_matches(raw_ev)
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


def test_backfill_strips_signed_commit_verification_payload_and_signature(
    session: Session,
) -> None:
    tenant, repo, alice, bob = _seed(
        session, slug="signed-verification", install_id=8401, repo_gh_id=9401
    )
    grant_consent(session, tenant.id, alice.id, "ai_signal")
    grant_consent(session, tenant.id, bob.id, "ai_signal")
    session.commit()
    withdraw_consent(session, tenant.id, alice.id, "ingestion")
    session.commit()

    # Pre-seed an older raw backfill.commit event containing verification payload
    # to confirm reconciliation strips it too and refreshes payload_hash.
    stale_payload = {
        "sha": "a" * 40,
        "author": {"id": 9001, "login": "alice"},
        "commit": {
            "author": {
                "name": "Alice Example",
                "email": "alice@example.invalid",
                "date": "2026-10-02T00:00:00Z",
            },
            "verification": {
                "verified": True,
                "reason": "valid",
                "signature": "-----BEGIN PGP SIGNATURE-----\nSTALE_SIG",
                "payload": "author Alice Example <alice@example.invalid>\n\nsubject\n\nSTALE_FOOTER",
            },
        },
    }
    session.add(
        RawEvent(
            tenant_id=tenant.id,
            repo_id=repo.id,
            event_type="backfill.commit",
            payload_json=stale_payload,
            payload_hash="0" * 64,
        )
    )
    session.commit()

    item = _commit_payload(
        "a" * 40,
        {"id": 9001, "login": "alice"},
        message="feat: signed\n\nBody text\n\nCo-authored-by: Tool <tool@example.invalid>",
    )
    item["commit"]["verification"] = {
        "verified": True,
        "reason": "valid",
        "signature": "-----BEGIN PGP SIGNATURE-----\nFRESH_SIG",
        "payload": "author Alice Example <alice@example.invalid> 1720000000 +0000\n\nsubject\n\nPRIVATE_FOOTER",
    }
    client = _CommitFakeClient([item])
    assert BackfillService(session, client, tenant_id=tenant.id, repo=repo).run().status == "ready"
    session.expire_all()

    commit = session.exec(select(Commit).where(Commit.repo_id == repo.id)).one()
    assert commit.message_subject == "feat: signed"
    assert commit.ai_coauthored is True
    assert commit.committed_at is not None

    raw_rows = session.exec(
        select(RawEvent).where(
            RawEvent.repo_id == repo.id, RawEvent.event_type == "backfill.commit"
        )
    ).all()
    assert len(raw_rows) == 2
    for ev in raw_rows:
        encoded = str(ev.payload_json)
        for forbidden in (
            "PRIVATE_FOOTER",
            "STALE_FOOTER",
            "FRESH_SIG",
            "STALE_SIG",
            "Alice Example",
            "alice@example.invalid",
            "Body text",
        ):
            assert forbidden not in encoded
        verification = ev.payload_json["commit"]["verification"]
        assert verification["verified"] is True
        assert verification["reason"] == "valid"
        assert "payload" not in verification
        assert "signature" not in verification
        _assert_payload_hash_matches(ev)


@pytest.mark.parametrize("mode", ["missing", "interrupted"])
def test_partial_sync_never_restores_raw_nested_identities_across_runs(
    session: Session, mode: str
) -> None:
    tenant, repo, alice, _bob = _seed(
        session,
        slug=f"cf2-{mode}",
        install_id=8501 if mode == "missing" else 8502,
        repo_gh_id=9501 if mode == "missing" else 9502,
    )
    withdraw_consent(session, tenant.id, alice.id, "ingestion")
    session.commit()
    assert (
        execute_member_purge(
            session,
            tenant_id=tenant.id,
            member_id=alice.id,
            require_withdrawn_ingestion=True,
        )[0]
        == "purged"
    )

    sha = "a" * 40
    alice_item = _commit_payload(sha, {"id": 9001, "login": "alice"})
    alice_item["committer"] = {"id": 9001, "login": "alice"}
    alice_item["commit"]["committer"] = {
        "name": "Alice Example",
        "email": "alice-c@example.invalid",
        "date": "2026-10-02T01:00:00Z",
    }
    partial_item = _commit_payload(sha, None)
    partial_item["committer"] = None
    partial_item["commit"]["committer"] = {
        "name": "Alice Example",
        "email": "alice-c@example.invalid",
        "date": "2026-10-02T01:00:00Z",
    }

    first_client = _CommitFakeClient([alice_item], [alice_item])
    assert (
        BackfillService(session, first_client, tenant_id=tenant.id, repo=repo).run().status
        == "ready"
    )
    session.expire_all()

    seen_before_pr_fetch: list[dict[str, Any]] = []
    engine = session.get_bind()

    def _inspect_or_fail(path: str) -> None:
        if "pulls/12/commits" in path:
            # Verify persisted raw data from a separate session BEFORE PR fetch completes.
            with Session(engine) as observer:
                rows = observer.exec(
                    select(RawEvent).where(
                        RawEvent.repo_id == repo.id,
                        RawEvent.event_type == "backfill.commit",
                    )
                ).all()
                seen_before_pr_fetch.extend(ev.payload_json for ev in rows)
            if mode == "interrupted":
                raise TimeoutError("simulated PR fetch interruption")

    second_client = _CommitFakeClient(
        [partial_item],
        [alice_item if mode == "interrupted" else partial_item],
        on_paginate=_inspect_or_fail,
    )
    res = BackfillService(session, second_client, tenant_id=tenant.id, repo=repo).run()
    session.expire_all()
    if mode != "interrupted":
        assert res.status == "ready"
    else:
        assert res.status == "partial"

    assert len(seen_before_pr_fetch) >= 2
    for payload in seen_before_pr_fetch:
        assert "Alice Example" not in str(payload)
        assert "alice@example.invalid" not in str(payload)
        assert "alice-c@example.invalid" not in str(payload)

    row = session.exec(select(Commit).where(Commit.repo_id == repo.id, Commit.sha == sha)).one()
    assert row.author_login is None
    raw_rows = session.exec(
        select(RawEvent).where(
            RawEvent.repo_id == repo.id, RawEvent.event_type == "backfill.commit"
        )
    ).all()
    for ev in raw_rows:
        assert "Alice Example" not in str(ev.payload_json)
        assert "alice@example.invalid" not in str(ev.payload_json)
        assert "alice-c@example.invalid" not in str(ev.payload_json)
        assert "name" not in ev.payload_json["commit"]["author"]
        assert "email" not in ev.payload_json["commit"]["author"]
        assert "name" not in ev.payload_json["commit"]["committer"]
        assert "email" not in ev.payload_json["commit"]["committer"]
        assert ev.payload_json["commit"]["author"]["date"] == "2026-10-02T00:00:00Z"
        assert ev.payload_json["commit"]["committer"]["date"] == "2026-10-02T01:00:00Z"
        _assert_payload_hash_matches(ev)


def test_raw_commit_omits_nested_git_identity_while_keeping_unlinked_normalized_login(
    session: Session,
) -> None:
    tenant, repo, _alice, _bob = _seed(
        session, slug="cf2-unlinked-min", install_id=8503, repo_gh_id=9503
    )
    item = _commit_payload("f" * 40, None, name="Free Text", email="free@example.invalid")
    item["committer"] = {"id": 9002, "login": "bob"}
    item["commit"]["committer"] = {
        "name": "Bob Nested",
        "email": "bob@example.invalid",
        "date": "2026-10-02T01:00:00Z",
    }
    assert (
        BackfillService(session, _CommitFakeClient([item]), tenant_id=tenant.id, repo=repo)
        .run()
        .status
        == "ready"
    )
    session.expire_all()
    commit = session.exec(select(Commit).where(Commit.repo_id == repo.id)).one()
    ev = session.exec(
        select(RawEvent).where(
            RawEvent.repo_id == repo.id, RawEvent.event_type == "backfill.commit"
        )
    ).one()
    # Normalized attribution for genuine unlinked author preserved.
    assert commit.author_login == "Free Text"
    # Unnecessary nested Git name/email omitted from raw storage; top-level committer kept.
    assert "name" not in ev.payload_json["commit"]["author"]
    assert "email" not in ev.payload_json["commit"]["author"]
    assert "name" not in ev.payload_json["commit"]["committer"]
    assert "email" not in ev.payload_json["commit"]["committer"]
    assert ev.payload_json["committer"]["login"] == "bob"
    assert ev.payload_json["commit"]["author"]["date"] == "2026-10-02T00:00:00Z"
    assert ev.payload_json["commit"]["committer"]["date"] == "2026-10-02T01:00:00Z"
    _assert_payload_hash_matches(ev)


@pytest.mark.parametrize("repo_is_other", [True, False])
def test_reconciliation_preserves_distinct_trusted_actor_id_in_both_orders(
    session: Session, repo_is_other: bool
) -> None:
    tenant, repo, alice, _bob = _seed(
        session,
        slug=f"cf3-order-{repo_is_other}",
        install_id=8601 if repo_is_other else 8602,
        repo_gh_id=9601 if repo_is_other else 9602,
    )
    other = Member(tenant_id=tenant.id, github_id=9100, login="other", role="member", active=True)
    session.add(other)
    session.flush()
    grant_consent(session, tenant.id, other.id, "ingestion")
    withdraw_consent(session, tenant.id, alice.id, "ingestion")
    session.commit()
    assert (
        execute_member_purge(
            session,
            tenant_id=tenant.id,
            member_id=alice.id,
            require_withdrawn_ingestion=True,
        )[0]
        == "purged"
    )

    sha = "a" * 40
    alice_item = _commit_payload(sha, {"id": 9001, "login": "alice"})
    other_item = _commit_payload(
        sha, {"id": 9100, "login": "other"}, name="Other", email="other@example.invalid"
    )
    first = other_item if repo_is_other else alice_item
    second = alice_item if repo_is_other else other_item

    client = _CommitFakeClient([first], [second])
    assert BackfillService(session, client, tenant_id=tenant.id, repo=repo).run().status == "ready"
    session.expire_all()

    row = session.exec(select(Commit).where(Commit.repo_id == repo.id, Commit.sha == sha)).one()
    raw_rows = session.exec(
        select(RawEvent).where(
            RawEvent.repo_id == repo.id, RawEvent.event_type == "backfill.commit"
        )
    ).all()
    assert row.author_login == "other"
    assert len(raw_rows) == 1
    if repo_is_other:
        assert raw_rows[0].payload_json["author"] == {"id": 9100, "login": "other"}
    else:
        assert raw_rows[0].payload_json["author"] is None
        assert "9001" not in str(raw_rows[0].payload_json)
    _assert_payload_hash_matches(raw_rows[0])

    # Repeated run with fresh BackfillService seeing only alice(9001) must not
    # erase the previously proven distinct trusted account other(9100).
    if repo_is_other:
        assert (
            BackfillService(
                session,
                _CommitFakeClient([alice_item], [alice_item]),
                tenant_id=tenant.id,
                repo=repo,
            )
            .run()
            .status
            == "ready"
        )
        session.expire_all()
        row2 = session.exec(
            select(Commit).where(Commit.repo_id == repo.id, Commit.sha == sha)
        ).one()
        raw2 = [
            ev.payload_json
            for ev in session.exec(
                select(RawEvent).where(
                    RawEvent.repo_id == repo.id, RawEvent.event_type == "backfill.commit"
                )
            ).all()
        ]
        assert row2.author_login == "other"
        assert any(p.get("author") == {"id": 9100, "login": "other"} for p in raw2)
        assert not any(p.get("author") == {"id": 9001, "login": "alice"} for p in raw2)


def test_reconciliation_handles_author_and_committer_roles_separately(
    session: Session,
) -> None:
    tenant, repo, alice, _bob = _seed(session, slug="cf3-roles", install_id=8603, repo_gh_id=9603)
    other = Member(tenant_id=tenant.id, github_id=9100, login="other", role="member", active=True)
    session.add(other)
    session.flush()
    grant_consent(session, tenant.id, other.id, "ingestion")
    withdraw_consent(session, tenant.id, alice.id, "ingestion")
    session.commit()

    sha = "d" * 40
    repo_item = _commit_payload(sha, {"id": 9100, "login": "other"}, name="Other")
    repo_item["committer"] = None
    repo_item["commit"]["committer"] = {"name": "Alice Example", "date": "2026-10-02T01:00:00Z"}
    pr_item = _commit_payload(sha, {"id": 9001, "login": "alice"})
    pr_item["committer"] = {"id": 9001, "login": "alice"}
    pr_item["commit"]["committer"] = {"name": "Alice Example", "date": "2026-10-02T01:00:00Z"}

    client = _CommitFakeClient([repo_item], [pr_item])
    assert BackfillService(session, client, tenant_id=tenant.id, repo=repo).run().status == "ready"
    session.expire_all()

    row = session.exec(select(Commit).where(Commit.repo_id == repo.id, Commit.sha == sha)).one()
    ev = session.exec(
        select(RawEvent).where(
            RawEvent.repo_id == repo.id, RawEvent.event_type == "backfill.commit"
        )
    ).one()
    assert row.author_login == "other"
    assert ev.payload_json["author"] == {"id": 9100, "login": "other"}
    assert ev.payload_json["committer"] is None
    assert "9001" not in str(ev.payload_json)
    assert "Alice Example" not in str(ev.payload_json)
    _assert_payload_hash_matches(ev)


def test_reconciliation_bounds_sql_reads_and_chunks_sha_batches(
    session: Session,
) -> None:
    tenant, repo, alice, _bob = _seed(session, slug="cf4-scan", install_id=8701, repo_gh_id=9701)
    withdraw_consent(session, tenant.id, alice.id, "ingestion")
    session.commit()
    assert (
        execute_member_purge(
            session,
            tenant_id=tenant.id,
            member_id=alice.id,
            require_withdrawn_ingestion=True,
        )[0]
        == "purged"
    )

    for i in range(200):
        session.add(
            RawEvent(
                tenant_id=tenant.id,
                repo_id=repo.id,
                event_type="backfill.commit",
                payload_json={"sha": f"unrelated-{i}"},
                payload_hash="a" * 64,
            )
        )
    session.commit()

    # Include >100 affected SHAs to exercise chunked SQL IN batches.
    affected_shas = [f"{i:040x}" for i in range(1, 106)]
    affected_set = set(affected_shas)
    alice_items = [
        _commit_payload(sha, {"id": 9001, "login": "alice"}, message="feat: batch")
        for sha in affected_shas
    ]
    unrelated_reads: list[uuid.UUID] = []

    @event.listens_for(session, "loaded_as_persistent")
    def _track_loads(_s: Any, obj: Any) -> None:
        if isinstance(obj, RawEvent) and obj.payload_json.get("sha") not in affected_set:
            unrelated_reads.append(obj.id)

    client = _CommitFakeClient(alice_items, alice_items[:1])
    assert BackfillService(session, client, tenant_id=tenant.id, repo=repo).run().status == "ready"
    assert unrelated_reads == [], f"loaded {len(unrelated_reads)} unrelated RawEvent rows"


def test_pg_reconciliation_loads_zero_unrelated_raw_events(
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

    db_name = f"test_bf_scan_{uuid.uuid4().hex[:12]}"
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
        sha = "a" * 40
        with Session(eng) as s:
            tenant, repo, alice, _bob = _seed(s, slug="pg-scan", install_id=8702, repo_gh_id=9702)
            withdraw_consent(s, tenant.id, alice.id, "ingestion")
            s.commit()
            for i in range(50):
                s.add(
                    RawEvent(
                        tenant_id=tenant.id,
                        repo_id=repo.id,
                        event_type="backfill.commit",
                        payload_json={"sha": f"unrelated-{i}"},
                        payload_hash="a" * 64,
                    )
                )
            s.commit()
            unrelated_reads: list[uuid.UUID] = []

            @event.listens_for(s, "loaded_as_persistent")
            def _track_pg(_s: Any, obj: Any) -> None:
                if isinstance(obj, RawEvent) and obj.payload_json.get("sha") != sha:
                    unrelated_reads.append(obj.id)

            item = _commit_payload(sha, {"id": 9001, "login": "alice"})
            assert (
                BackfillService(
                    s, _CommitFakeClient([item], [item]), tenant_id=tenant.id, repo=repo
                )
                .run()
                .status
                == "ready"
            )
            assert unrelated_reads == []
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


@pytest.mark.parametrize("mode", ["conflicting", "control", "same_run", "repeat", "reverse_order"])
def test_trusted_commit_author_preserved_across_partial_syncs(session: Session, mode: str) -> None:
    id_offset = {"conflicting": 1, "control": 2, "same_run": 3, "repeat": 4, "reverse_order": 5}[
        mode
    ]
    tenant, repo, alice, _bob = _seed(
        session,
        slug=f"cf3-partial-{mode}",
        install_id=8800 + id_offset,
        repo_gh_id=9800 + id_offset,
    )
    other = Member(tenant_id=tenant.id, github_id=9100, login="other", role="member", active=True)
    session.add(other)
    session.flush()
    grant_consent(session, tenant.id, other.id, "ingestion")
    withdraw_consent(session, tenant.id, alice.id, "ingestion")
    session.commit()
    assert (
        execute_member_purge(
            session,
            tenant_id=tenant.id,
            member_id=alice.id,
            require_withdrawn_ingestion=True,
        )[0]
        == "purged"
    )

    sha = "a" * 40
    alice_item = _commit_payload(sha, {"id": 9001, "login": "alice"})
    other_item = _commit_payload(sha, {"id": 9100, "login": "other"}, name="Other")
    partial_item = _commit_payload(sha, None)

    def _run_step(repo_item: dict[str, Any], pr_item: dict[str, Any]) -> None:
        client = _CommitFakeClient([repo_item], [pr_item])
        res = BackfillService(session, client, tenant_id=tenant.id, repo=repo).run()
        session.expire_all()
        assert res.status == "ready"

    if mode == "same_run":
        _run_step(other_item, partial_item)
    elif mode == "reverse_order":
        _run_step(partial_item, other_item)
    elif mode == "repeat":
        _run_step(other_item, alice_item)
        _run_step(partial_item, alice_item)
        _run_step(partial_item, alice_item)
    elif mode == "conflicting":
        _run_step(other_item, alice_item)
        _run_step(partial_item, alice_item)
    else:
        _run_step(other_item, other_item)
        _run_step(partial_item, partial_item)

    row = session.exec(select(Commit).where(Commit.repo_id == repo.id, Commit.sha == sha)).one()
    raw_rows = session.exec(
        select(RawEvent).where(
            RawEvent.repo_id == repo.id, RawEvent.event_type == "backfill.commit"
        )
    ).all()
    assert row.author_login == "other"
    if mode in ("control", "conflicting"):
        assert any(
            ev.payload_json.get("author") == {"id": 9100, "login": "other"} for ev in raw_rows
        )
    else:
        assert all("Alice Example" not in str(ev.payload_json) for ev in raw_rows)
    for ev in raw_rows:
        _assert_payload_hash_matches(ev)


def test_first_time_unlinked_commit_keeps_git_author_name(session: Session) -> None:
    tenant, repo, _alice, _bob = _seed(
        session, slug="cf3-first-unlinked", install_id=8810, repo_gh_id=9810
    )
    sha = "b" * 40
    partial = _commit_payload(sha, None, name="Unlinked Author")
    assert (
        BackfillService(
            session, _CommitFakeClient([partial], [partial]), tenant_id=tenant.id, repo=repo
        )
        .run()
        .status
        == "ready"
    )
    session.expire_all()
    row = session.exec(select(Commit).where(Commit.repo_id == repo.id, Commit.sha == sha)).one()
    assert row.author_login == "Unlinked Author"


@pytest.mark.parametrize("mode", ["pr_only", "expired", "no_name"])
def test_existing_commit_author_preserved_when_author_id_missing(
    session: Session, mode: str
) -> None:
    id_offset = {"pr_only": 1, "expired": 2, "no_name": 3}[mode]
    tenant, repo, alice, _bob = _seed(
        session,
        slug=f"v119-{mode}",
        install_id=8900 + id_offset,
        repo_gh_id=9900 + id_offset,
    )
    other = Member(tenant_id=tenant.id, github_id=9100, login="other", role="member", active=True)
    session.add(other)
    session.flush()
    grant_consent(session, tenant.id, other.id, "ingestion")
    withdraw_consent(session, tenant.id, alice.id, "ingestion")
    session.commit()
    assert (
        execute_member_purge(
            session,
            tenant_id=tenant.id,
            member_id=alice.id,
            require_withdrawn_ingestion=True,
        )[0]
        == "purged"
    )

    sha = "a" * 40
    other = _commit_payload(sha, {"id": 9100, "login": "other"}, name="Other", message="feat: init")
    partial = _commit_payload(sha, None, message="feat: updated")

    def _run_step(repo_item: dict[str, Any], pr_item: dict[str, Any]) -> None:
        client = _CommitFakeClient([repo_item], [pr_item])
        res = BackfillService(session, client, tenant_id=tenant.id, repo=repo).run()
        session.expire_all()
        assert res.status == "ready"

    if mode == "pr_only":
        _run_step(partial, other)
        assert session.exec(select(Commit)).one().author_login == "other"
        _run_step(partial, partial)
    elif mode == "expired":
        _run_step(other, other)
        assert session.exec(select(Commit)).one().author_login == "other"
        for ev in session.exec(
            select(RawEvent).where(RawEvent.event_type == "backfill.commit")
        ).all():
            session.delete(ev)
        session.commit()
        _run_step(partial, partial)
    else:
        _run_step(other, other)
        partial["commit"]["author"] = None
        _run_step(partial, partial)

    row = session.exec(select(Commit).where(Commit.repo_id == repo.id, Commit.sha == sha)).one()
    pr = session.exec(select(PullRequest).where(PullRequest.repo_id == repo.id)).one()
    assert row.author_login == "other"
    # Non-author fields still update on partial syncs.
    assert row.message_subject == "feat: updated"
    assert row.pr_id == pr.id
    raw_rows = session.exec(
        select(RawEvent).where(
            RawEvent.repo_id == repo.id, RawEvent.event_type == "backfill.commit"
        )
    ).all()
    for ev in raw_rows:
        assert "Alice Example" not in str(ev.payload_json)
        _assert_payload_hash_matches(ev)
