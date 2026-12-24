"""Webhook processing & replay actor-recheck privacy tests (#177)."""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
import threading
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import OperationalError
from sqlalchemy.pool import NullPool
from sqlmodel import Session, select

from alembic import command
from app import worker
from app.consents.service import grant_consent, withdraw_consent
from app.core.config import settings
from app.ingestion.privacy import WithdrawalMarkerKeyError
from app.ingestion.processor import process_raw_event
from app.ingestion.retention import execute_member_purge
from app.models import (
    Installation,
    Issue,
    Member,
    ProcessedDelivery,
    PullRequest,
    RawEvent,
    Repository,
    Tenant,
)

_SECRET = "synthetic-webhook-proc-secret"


def _sign(raw: bytes, secret: str = _SECRET) -> str:
    return "sha256=" + hmac.new(secret.encode(), raw, hashlib.sha256).hexdigest()


def _payload_hash(payload: dict[str, Any]) -> str:
    return hashlib.sha256(
        json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str).encode("utf-8")
    ).hexdigest()


_REMAINING_ACTOR_LOCATIONS = (
    "member",
    "review.dismissed_by",
    "installation.suspended_by",
    "installation.account",
)


def _set_actor_location(payload: dict[str, Any], location: str, actor: dict[str, Any]) -> None:
    if location == "member":
        payload["member"] = actor
    elif location == "review.dismissed_by":
        payload["review"] = {"dismissed_by": actor}
    elif location == "installation.suspended_by":
        payload["installation"]["suspended_by"] = actor
    else:
        payload["installation"]["account"] = actor


def _actor_at_location(payload: dict[str, Any], location: str) -> Any:
    if location == "member":
        return payload["member"]
    if location == "review.dismissed_by":
        return payload["review"]["dismissed_by"]
    if location == "installation.suspended_by":
        return payload["installation"]["suspended_by"]
    return payload["installation"]["account"]


def _seed(
    session: Session,
    *,
    slug: str,
    install_id: int,
    repo_gh_id: int,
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


async def _queued(_delivery_id: str) -> bool:
    return True


async def _noop_rules(*args: Any, **kwargs: Any) -> bool:
    return True


@pytest.mark.parametrize("stage", ["pending", "purged"])
def test_queued_webhook_received_before_withdrawal_is_redacted_by_worker(
    client: TestClient,
    session: Session,
    engine: Any,
    monkeypatch: pytest.MonkeyPatch,
    stage: str,
) -> None:
    offset = 0 if stage == "pending" else 1
    tenant, repo, alice, _bob = _seed(
        session,
        slug=f"wh-q-recheck-{stage}",
        install_id=7500 + offset,
        repo_gh_id=7600 + offset,
    )
    monkeypatch.setattr(settings, "github_webhook_secret", _SECRET)
    monkeypatch.setattr("app.api.webhooks.enqueue_webhook_event", _queued)
    monkeypatch.setattr(worker, "engine", engine)
    monkeypatch.setattr(worker, "enqueue_tenant_rules", _noop_rules)

    alice_id = {"id": 9001, "login": "alice"}
    bob_id = {"id": 9002, "login": "bob"}
    delivery_id = f"wh-pre-withdraw-{stage}"
    payload = {
        "action": "closed",
        "installation": {"id": 7500 + offset},
        "repository": {"id": 7600 + offset},
        "sender": alice_id,
        "issue": {
            "id": 1001,
            "number": 7,
            "title": "Pre-withdrawal close",
            "state": "closed",
            "user": alice_id,
            "closed_by": alice_id,
            "assignees": [alice_id, bob_id],
            "created_at": "2026-10-01T00:00:00Z",
            "updated_at": "2026-10-02T00:00:00Z",
        },
    }
    raw = json.dumps(payload).encode()
    res = client.post(
        "/api/v1/webhooks/github",
        content=raw,
        headers={
            "X-GitHub-Event": "issues",
            "X-GitHub-Delivery": delivery_id,
            "X-Hub-Signature-256": _sign(raw),
        },
    )
    assert res.status_code == 202

    # Delivery deduplication still applies.
    dup = client.post(
        "/api/v1/webhooks/github",
        content=raw,
        headers={
            "X-GitHub-Event": "issues",
            "X-GitHub-Delivery": delivery_id,
            "X-Hub-Signature-256": _sign(raw),
        },
    )
    assert dup.status_code == 202
    assert dup.json() == {"status": "duplicate"}

    # Withdraw AFTER webhook intake but BEFORE worker executes.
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

    outcome = asyncio.run(worker.process_webhook_event({}, delivery_id))
    assert outcome == "issue_upserted"
    # Second call is a no-op because processed_at is already set.
    assert asyncio.run(worker.process_webhook_event({}, delivery_id)) == "already_processed"

    session.expire_all()
    iss = session.exec(select(Issue).where(Issue.repo_id == repo.id)).one()
    assert iss.state == "closed"
    assert iss.author_login is None
    assert iss.closed_by_login is None
    assert iss.assignee_logins == ["bob"]

    ev = session.exec(select(RawEvent).where(RawEvent.delivery_id == delivery_id)).one()
    assert ev.processed_at is not None
    assert "alice" not in json.dumps(ev.payload_json).lower()
    assert ev.payload_json["issue"]["closed_by"] == {}
    assert ev.payload_hash == _payload_hash(ev.payload_json)
    assert session.get(ProcessedDelivery, delivery_id) is not None


@pytest.mark.parametrize("stage", ["pending", "purged"])
@pytest.mark.parametrize("identity", ["github-id", "login-fallback"])
@pytest.mark.parametrize("location", _REMAINING_ACTOR_LOCATIONS)
def test_worker_replay_redacts_each_remaining_actor_location(
    client: TestClient,
    session: Session,
    engine: Any,
    monkeypatch: pytest.MonkeyPatch,
    stage: str,
    identity: str,
    location: str,
) -> None:
    tenant, _repo, alice, _bob = _seed(
        session,
        slug=f"wh-replay-single-{location.replace('.', '-')}-{stage}-{identity}",
        install_id=8700,
        repo_gh_id=8800,
    )
    monkeypatch.setattr(settings, "github_webhook_secret", _SECRET)
    monkeypatch.setattr("app.api.webhooks.enqueue_webhook_event", _queued)
    monkeypatch.setattr(worker, "engine", engine)
    monkeypatch.setattr(worker, "enqueue_tenant_rules", _noop_rules)

    actor: dict[str, Any] = (
        {"id": 9001, "login": "alice"} if identity == "github-id" else {"login": "alice"}
    )
    if location == "installation.account":
        actor["type"] = "User"
    organization = {"id": 9001, "login": "alice", "type": "Organization"}
    payload: dict[str, Any] = {
        "action": "opened",
        "installation": {"id": 8700, "account": organization},
        "repository": {"id": 8800},
        "sender": {"id": 9002, "login": "bob"},
        "issue": {
            "id": 1001,
            "number": 7,
            "title": "Replay keeps title",
            "state": "open",
            "created_at": "2026-10-01T00:00:00Z",
            "updated_at": "2026-10-02T00:00:00Z",
        },
    }
    _set_actor_location(payload, location, actor)
    raw = json.dumps(payload).encode("utf-8")
    delivery_id = f"wh-replay-single-{location.replace('.', '-')}-{stage}-{identity}"

    invalid_signature = client.post(
        "/api/v1/webhooks/github",
        content=raw,
        headers={
            "X-GitHub-Event": "issues",
            "X-GitHub-Delivery": delivery_id,
            "X-Hub-Signature-256": _sign(b"{}"),
        },
    )
    assert invalid_signature.status_code == 401
    accepted = client.post(
        "/api/v1/webhooks/github",
        content=raw,
        headers={
            "X-GitHub-Event": "issues",
            "X-GitHub-Delivery": delivery_id,
            "X-Hub-Signature-256": _sign(raw),
        },
    )
    assert accepted.status_code == 202

    ev = session.exec(select(RawEvent).where(RawEvent.delivery_id == delivery_id)).one()
    assert _actor_at_location(ev.payload_json, location) == actor
    assert ev.payload_json["sender"] == {"id": 9002, "login": "bob"}
    assert ev.payload_json["installation"]["id"] == 8700
    if location != "member":
        assert "member" not in ev.payload_json
    if location != "review.dismissed_by":
        assert "review" not in ev.payload_json
    if location != "installation.suspended_by":
        assert "suspended_by" not in ev.payload_json["installation"]
    if location != "installation.account":
        assert ev.payload_json["installation"]["account"] == organization
    assert ev.processed_at is None
    assert ev.payload_hash == _payload_hash(ev.payload_json)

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

    assert asyncio.run(worker.process_webhook_event({}, delivery_id)) == "issue_upserted"
    session.expire_all()
    ev = session.exec(select(RawEvent).where(RawEvent.delivery_id == delivery_id)).one()
    assert _actor_at_location(ev.payload_json, location) is None
    assert ev.payload_json["sender"] == {"id": 9002, "login": "bob"}
    assert ev.payload_json["installation"]["id"] == 8700
    if location != "member":
        assert "member" not in ev.payload_json
    if location != "review.dismissed_by":
        assert "review" not in ev.payload_json
    if location != "installation.suspended_by":
        assert "suspended_by" not in ev.payload_json["installation"]
    if location != "installation.account":
        assert ev.payload_json["installation"]["account"] == organization
    assert ev.processed_at is not None
    assert ev.payload_hash == _payload_hash(ev.payload_json)
    assert session.get(ProcessedDelivery, delivery_id) is not None


def test_replay_partial_updates_preserve_omitted_and_clear_redacted_actors(
    session: Session,
) -> None:
    tenant, repo, alice, _bob = _seed(
        session, slug="wh-replay-partial", install_id=7701, repo_gh_id=7801
    )
    bob_id = {"id": 9002, "login": "bob"}
    alice_id = {"id": 9001, "login": "alice"}

    # Seed existing issue closed by Alice, authored by Bob, assigned to Bob.
    existing = Issue(
        tenant_id=tenant.id,
        repo_id=repo.id,
        github_id=1001,
        number=7,
        title="Existing",
        state="closed",
        author_login="bob",
        closed_by_login="alice",
        assignee_logins=["bob"],
        created_at=datetime(2026, 10, 1, tzinfo=UTC),
        updated_at=datetime(2026, 10, 1, tzinfo=UTC),
    )
    existing_pr = PullRequest(
        tenant_id=tenant.id,
        repo_id=repo.id,
        github_id=2001,
        number=8,
        title="Existing PR",
        state="open",
        author_login="bob",
        created_at=datetime(2026, 10, 1, tzinfo=UTC),
        updated_at=datetime(2026, 10, 1, tzinfo=UTC),
    )
    session.add_all([existing, existing_pr])
    session.commit()

    # Withdraw Alice (pending) and replay a pre-withdrawal labeled event that
    # omits `user` and `assignees`, carries Alice in `closed_by`, and a partial
    # PR event that omits `user` plus an explicit PR close by Alice.
    withdraw_consent(session, tenant.id, alice.id, "ingestion")
    session.commit()

    labeled_payload = {
        "action": "labeled",
        "sender": bob_id,
        "issue": {
            "id": 1001,
            "number": 7,
            "title": "Labeled",
            "state": "closed",
            "closed_by": alice_id,
            "labels": [{"name": "bug"}],
            "created_at": "2026-10-01T00:00:00Z",
            "updated_at": "2026-10-02T00:00:00Z",
        },
    }
    labeled_ev = RawEvent(
        tenant_id=tenant.id,
        repo_id=repo.id,
        delivery_id="replay-labeled",
        event_type="issues",
        payload_json=labeled_payload,
        payload_hash=_payload_hash(labeled_payload),
    )
    pr_partial_payload = {
        "action": "labeled",
        "sender": bob_id,
        "pull_request": {
            "id": 2001,
            "number": 8,
            "title": "Updated PR",
            "state": "open",
            "requested_reviewers": [alice_id, bob_id],
            "created_at": "2026-10-01T00:00:00Z",
            "updated_at": "2026-10-02T00:00:00Z",
        },
    }
    pr_ev = RawEvent(
        tenant_id=tenant.id,
        repo_id=repo.id,
        delivery_id="replay-pr-partial",
        event_type="pull_request",
        payload_json=pr_partial_payload,
        payload_hash=_payload_hash(pr_partial_payload),
    )
    session.add_all([labeled_ev, pr_ev])
    session.commit()

    assert process_raw_event(session, labeled_ev) == "issue_upserted"
    assert process_raw_event(session, pr_ev) == "pull_request_upserted"
    session.commit()
    session.expire_all()

    iss = session.exec(select(Issue).where(Issue.github_id == 1001)).one()
    # Omitted user/assignees preserve Bob; redacted closed_by clears Alice.
    assert iss.author_login == "bob"
    assert iss.assignee_logins == ["bob"]
    assert iss.closed_by_login is None
    assert iss.title == "Labeled"

    pr = session.exec(select(PullRequest).where(PullRequest.github_id == 2001)).one()
    assert pr.author_login == "bob"
    assert pr.title == "Updated PR"

    reloaded_labeled = session.exec(
        select(RawEvent).where(RawEvent.delivery_id == "replay-labeled")
    ).one()
    reloaded_pr = session.exec(
        select(RawEvent).where(RawEvent.delivery_id == "replay-pr-partial")
    ).one()
    assert "alice" not in json.dumps(reloaded_labeled.payload_json).lower()
    assert reloaded_labeled.payload_hash == _payload_hash(reloaded_labeled.payload_json)
    assert "alice" not in json.dumps(reloaded_pr.payload_json).lower()
    assert reloaded_pr.payload_json["pull_request"]["requested_reviewers"] == [bob_id]
    assert reloaded_pr.payload_hash == _payload_hash(reloaded_pr.payload_json)


def test_replay_preserves_id_precedence_regrant_tenant_isolation_and_fails_closed(
    session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    t1, r1, alice1, _bob1 = _seed(session, slug="wh-rp-t1", install_id=7901, repo_gh_id=7951)
    t2, r2, _alice2, _bob2 = _seed(session, slug="wh-rp-t2", install_id=7902, repo_gh_id=7952)
    other_alice = Member(
        tenant_id=t1.id, github_id=9100, login="alice-alt", role="member", active=True
    )
    session.add(other_alice)
    session.flush()
    grant_consent(session, t1.id, other_alice.id, "ingestion")

    v1_secret = "synthetic-replay-marker-v1-secret-32b"
    monkeypatch.setattr(settings, "withdrawal_marker_key_id", "v1")
    monkeypatch.setattr(settings, "withdrawal_marker_hmac_secret", v1_secret)
    monkeypatch.setattr(settings, "withdrawal_marker_previous_secrets", None)

    withdraw_consent(session, t1.id, alice1.id, "ingestion")
    session.commit()
    assert (
        execute_member_purge(
            session, tenant_id=t1.id, member_id=alice1.id, require_withdrawn_ingestion=True
        )[0]
        == "purged"
    )

    # Distinct external ID 9100 reusing login "alice" -> preserved.
    ext_payload = {
        "action": "opened",
        "sender": {"id": 9100, "login": "alice"},
        "issue": {
            "id": 1101,
            "number": 1,
            "title": "External",
            "state": "open",
            "user": {"id": 9100, "login": "alice"},
            "assignees": [{"id": 9100, "login": "alice"}, {"id": 9001, "login": "alice"}],
            "created_at": "2026-10-01T00:00:00Z",
            "updated_at": "2026-10-01T00:00:00Z",
        },
    }
    ext_ev = RawEvent(
        tenant_id=t1.id,
        repo_id=r1.id,
        delivery_id="rp-ext",
        event_type="issues",
        payload_json=ext_payload,
        payload_hash=_payload_hash(ext_payload),
    )
    t2_payload = {
        "action": "opened",
        "sender": {"id": 9001, "login": "alice"},
        "issue": {
            "id": 1102,
            "number": 1,
            "title": "Other tenant",
            "state": "open",
            "user": {"id": 9001, "login": "alice"},
            "created_at": "2026-10-01T00:00:00Z",
            "updated_at": "2026-10-01T00:00:00Z",
        },
    }
    t2_ev = RawEvent(
        tenant_id=t2.id,
        repo_id=r2.id,
        delivery_id="rp-t2",
        event_type="issues",
        payload_json=t2_payload,
        payload_hash=_payload_hash(t2_payload),
    )
    session.add_all([ext_ev, t2_ev])
    session.commit()

    assert process_raw_event(session, ext_ev) == "issue_upserted"
    assert process_raw_event(session, t2_ev) == "issue_upserted"
    session.commit()
    session.expire_all()

    ext_row = session.exec(select(Issue).where(Issue.github_id == 1101)).one()
    assert ext_row.author_login == "alice"
    assert ext_row.assignee_logins == ["alice"]
    assert session.exec(select(Issue).where(Issue.github_id == 1102)).one().author_login == "alice"

    # Drop v1 marker key while active marker exists -> login-only replay fails closed.
    monkeypatch.setattr(settings, "withdrawal_marker_key_id", "v2")
    monkeypatch.setattr(
        settings, "withdrawal_marker_hmac_secret", "synthetic-replay-marker-v2-secret-32b"
    )
    login_only_payload = {
        "action": "opened",
        "sender": {"login": "alice"},
        "issue": {
            "id": 1103,
            "number": 2,
            "title": "Login only",
            "state": "open",
            "user": {"login": "alice"},
            "created_at": "2026-10-01T00:00:00Z",
            "updated_at": "2026-10-01T00:00:00Z",
        },
    }
    login_ev = RawEvent(
        tenant_id=t1.id,
        repo_id=r1.id,
        delivery_id="rp-key-fail",
        event_type="issues",
        payload_json=login_only_payload,
        payload_hash=_payload_hash(login_only_payload),
    )
    session.add(login_ev)
    session.commit()
    ev_id = login_ev.id

    with pytest.raises(WithdrawalMarkerKeyError):
        process_raw_event(session, login_ev)
    session.expire_all()
    assert session.get(RawEvent, ev_id).processed_at is None  # type: ignore[union-attr]
    assert session.exec(select(Issue).where(Issue.github_id == 1103)).first() is None

    # Legitimate re-grant allows processing future events without redacting Alice.
    monkeypatch.setattr(
        settings, "withdrawal_marker_previous_secrets", json.dumps({"v1": v1_secret})
    )
    grant_consent(session, t1.id, alice1.id, "ingestion")
    session.commit()
    reloaded = session.get(RawEvent, ev_id)
    assert reloaded is not None
    assert process_raw_event(session, reloaded) == "issue_upserted"
    session.commit()
    session.expire_all()
    assert session.exec(select(Issue).where(Issue.github_id == 1103)).one().author_login == "alice"


def test_pg_webhook_withdrawal_race_during_queued_processing(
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

    db_name = f"test_wh_race_{uuid.uuid4().hex[:12]}"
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
                s, slug="wh-pg-race", install_id=7981, repo_gh_id=7991
            )
            tenant_id, repo_id, alice_id = tenant.id, repo.id, alice.id
            payload = {
                "action": "closed",
                "sender": {"id": 9001, "login": "alice"},
                "issue": {
                    "id": 1201,
                    "number": 9,
                    "title": "Race issue",
                    "state": "closed",
                    "user": {"id": 9001, "login": "alice"},
                    "closed_by": {"id": 9001, "login": "alice"},
                    "assignees": [{"id": 9001, "login": "alice"}, {"id": 9002, "login": "bob"}],
                    "created_at": "2026-10-01T00:00:00Z",
                    "updated_at": "2026-10-02T00:00:00Z",
                },
            }
            ev = RawEvent(
                tenant_id=tenant_id,
                repo_id=repo_id,
                delivery_id="wh-pg-race-1",
                event_type="issues",
                payload_json=payload,
                payload_hash=_payload_hash(payload),
            )
            s.add(ev)
            s.commit()
            ev_id = ev.id

        # Hold an uncommitted withdrawal open on conn1 while processor starts
        # on conn2, verify real PostgreSQL blocking via pg_blocking_pids, then
        # commit the withdrawal and verify processor re-reads fresh state.
        wd_locked = threading.Event()
        release_wd = threading.Event()
        proc_pid_box: list[int] = []
        proc_pid_ready = threading.Event()
        errors: list[BaseException] = []

        def _withdraw_holding_lock() -> None:
            try:
                with Session(eng) as s1:
                    _, changed = withdraw_consent(s1, tenant_id, alice_id, "ingestion")
                    assert changed is True
                    wd_locked.set()
                    assert release_wd.wait(timeout=10)
                    s1.commit()
            except BaseException as exc:  # noqa: BLE001
                errors.append(exc)

        def _process_overlapping() -> None:
            try:
                assert wd_locked.wait(timeout=10)
                with Session(eng) as s2:
                    pid = s2.exec(text("SELECT pg_backend_pid()")).scalar_one()  # type: ignore[call-overload]
                    proc_pid_box.append(int(pid))
                    proc_pid_ready.set()
                    row = s2.get(RawEvent, ev_id)
                    assert row is not None
                    assert process_raw_event(s2, row) == "issue_upserted"
                    s2.commit()
            except BaseException as exc:  # noqa: BLE001
                errors.append(exc)

        t1 = threading.Thread(target=_withdraw_holding_lock)
        t2 = threading.Thread(target=_process_overlapping)
        t1.start()
        t2.start()
        assert proc_pid_ready.wait(timeout=10)
        saw_block = False
        with Session(eng) as obs:
            for _ in range(50):
                blocking = obs.exec(
                    text("SELECT pg_blocking_pids(:pid)"),
                    params={"pid": proc_pid_box[0]},
                ).scalar_one()
                if blocking:
                    saw_block = True
                    break
                threading.Event().wait(0.05)
        release_wd.set()
        t1.join(timeout=15)
        t2.join(timeout=15)
        assert not errors, errors
        assert saw_block, "Expected processor to wait on withdrawal lock"

        with Session(eng) as s_check:
            iss = s_check.exec(select(Issue).where(Issue.github_id == 1201)).one()
            assert iss.author_login is None
            assert iss.closed_by_login is None
            assert iss.assignee_logins == ["bob"]
            raw_ev = s_check.get(RawEvent, ev_id)
            assert raw_ev is not None
            assert raw_ev.processed_at is not None
            assert "alice" not in json.dumps(raw_ev.payload_json).lower()
            assert raw_ev.payload_hash == _payload_hash(raw_ev.payload_json)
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
