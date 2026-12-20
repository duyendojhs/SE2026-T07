"""Regression tests for tenant-scoped HMAC withdrawal login markers."""

from __future__ import annotations

import asyncio
import json
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from arq import Retry
from fastapi.testclient import TestClient
from sqlalchemy import event, text
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, SQLModel, create_engine, select
from test_consents_api import _login, _seed_member, _seed_tenant

from app import worker
from app.consents import preflight
from app.consents.service import grant_consent, withdraw_consent
from app.core.config import settings
from app.ingestion.backfill import BackfillService
from app.ingestion.privacy import (
    WithdrawalMarkerKeyError,
    active_withdrawal_marker_key,
    canonical_payload_hash,
    check_withdrawal_marker_key_integrity,
    compute_login_marker_hmac,
    compute_marker_key_fingerprint,
    load_withdrawal_filter,
    redact_payload_for_withdrawal,
)
from app.ingestion.retention import execute_member_purge, run_retention
from app.models import (
    AuditLog,
    Commit,
    Consent,
    Installation,
    Member,
    RawEvent,
    Repository,
    Tenant,
    WithdrawalLoginMarker,
)

KEY_V1 = "synthetic-marker-key-v1-disposable-only"
KEY_V2 = "synthetic-marker-key-v2-disposable-only"


def _seed_ws(
    session: Session,
    *,
    slug: str,
    install_id: int,
    repo_gh_id: int,
    alice_id: int = 9001,
    alice_login: str = "alice",
) -> tuple[Tenant, Installation, Repository, Member]:
    tenant = Tenant(slug=slug, name=slug)
    session.add(tenant)
    session.flush()
    install = Installation(
        tenant_id=tenant.id,
        installation_id=install_id,
        account_login=f"{slug}-org",
    )
    session.add(install)
    session.flush()
    repo = Repository(
        tenant_id=tenant.id,
        installation_id=install.id,
        github_id=repo_gh_id,
        full_name=f"{slug}-org/repo",
        default_branch="main",
        private=False,
    )
    alice = Member(
        tenant_id=tenant.id,
        github_id=alice_id,
        login=alice_login,
        display_name="Alice Example",
        role="owner",
        active=True,
    )
    session.add_all([repo, alice])
    session.flush()
    return tenant, install, repo, alice


def test_replaced_secret_under_same_key_id_fails_closed_read_and_write(
    session: Session, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    tenant, _inst, _repo, alice = _seed_ws(
        session, slug="wm-same-id", install_id=91001, repo_gh_id=92001
    )
    bob = Member(
        tenant_id=tenant.id,
        github_id=9002,
        login="bob",
        display_name="Bob Example",
        role="member",
        active=True,
    )
    session.add(bob)
    session.flush()
    grant_consent(session, tenant.id, alice.id, "ingestion")
    grant_consent(session, tenant.id, bob.id, "ingestion")
    withdraw_consent(session, tenant.id, alice.id, "ingestion")
    withdraw_consent(session, tenant.id, bob.id, "ingestion")
    session.commit()

    monkeypatch.setattr(settings, "withdrawal_marker_hmac_secret", KEY_V1)
    monkeypatch.setattr(settings, "withdrawal_marker_key_id", "v1")
    monkeypatch.setattr(settings, "withdrawal_marker_previous_secrets", None)
    assert (
        execute_member_purge(
            session,
            tenant_id=tenant.id,
            member_id=alice.id,
            require_withdrawn_ingestion=True,
        )[0]
        == "purged"
    )
    marker = session.exec(select(WithdrawalLoginMarker)).one()
    assert marker.key_fingerprint == compute_marker_key_fingerprint(KEY_V1.encode())
    assert marker.source_consent_scope == "ingestion"

    # Replace secret bytes while retaining key_id="v1".
    monkeypatch.setattr(settings, "withdrawal_marker_hmac_secret", KEY_V2)
    monkeypatch.setattr(settings, "withdrawal_marker_key_id", "v1")

    with caplog.at_level("ERROR"):
        wf = load_withdrawal_filter(session, tenant.id)
    assert wf.has_purged_withdrawn_member is True
    assert wf.is_actor_suppressed({"login": "alice"}) is True
    assert wf.is_actor_suppressed({"id": 9003, "login": "carol"}) is False
    assert KEY_V1 not in caplog.text
    assert KEY_V2 not in caplog.text

    # Write path refuses to mix a different key under existing key_id="v1".
    with pytest.raises(WithdrawalMarkerKeyError, match="key_fingerprint mismatch"):
        execute_member_purge(
            session,
            tenant_id=tenant.id,
            member_id=bob.id,
            require_withdrawn_ingestion=True,
        )
    session.expire_all()
    bob_fresh = session.exec(select(Member).where(Member.id == bob.id)).one()
    assert bob_fresh.login == "bob"
    assert bob_fresh.active is True

    # Preflight blocks cleanly with zero secrets.
    report = check_withdrawal_marker_key_integrity(session)
    assert report["status"] == "blocked"
    assert report["mismatched_key_ids"] == ["v1"]
    assert KEY_V1 not in json.dumps(report)
    assert KEY_V2 not in json.dumps(report)


def test_rotation_with_v1_and_v2_markers_and_malformed_key_rings(
    session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    tenant, _inst, _repo, alice = _seed_ws(
        session, slug="wm-rot", install_id=91002, repo_gh_id=92002
    )
    bob = Member(
        tenant_id=tenant.id,
        github_id=9002,
        login="bob",
        display_name="Bob Example",
        role="member",
        active=True,
    )
    session.add(bob)
    session.flush()
    grant_consent(session, tenant.id, alice.id, "ingestion")
    grant_consent(session, tenant.id, bob.id, "ingestion")
    withdraw_consent(session, tenant.id, alice.id, "ingestion")
    withdraw_consent(session, tenant.id, bob.id, "ingestion")
    session.commit()

    monkeypatch.setattr(settings, "withdrawal_marker_hmac_secret", KEY_V1)
    monkeypatch.setattr(settings, "withdrawal_marker_key_id", "v1")
    monkeypatch.setattr(settings, "withdrawal_marker_previous_secrets", None)
    assert (
        execute_member_purge(
            session,
            tenant_id=tenant.id,
            member_id=alice.id,
            require_withdrawn_ingestion=True,
        )[0]
        == "purged"
    )

    # Rotate v1 -> v2 while retaining v1 in previous_secrets, then purge Bob under v2.
    monkeypatch.setattr(settings, "withdrawal_marker_hmac_secret", KEY_V2)
    monkeypatch.setattr(settings, "withdrawal_marker_key_id", "v2")
    monkeypatch.setattr(
        settings, "withdrawal_marker_previous_secrets", json.dumps({"v1": KEY_V1})
    )
    assert (
        execute_member_purge(
            session,
            tenant_id=tenant.id,
            member_id=bob.id,
            require_withdrawn_ingestion=True,
        )[0]
        == "purged"
    )

    wf = load_withdrawal_filter(session, tenant.id)
    assert wf.has_purged_withdrawn_member is False
    assert wf.is_actor_suppressed({"login": "alice"}) is True
    assert wf.is_actor_suppressed({"login": "bob"}) is True
    assert wf.is_actor_suppressed({"login": "carol"}) is False
    assert check_withdrawal_marker_key_integrity(session)["status"] == "pass"

    # Re-purging Alice (placeholder login) after rotation does not mint a v2 marker.
    grant_consent(session, tenant.id, alice.id, "ingestion")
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
    alice_markers = session.exec(
        select(WithdrawalLoginMarker).where(WithdrawalLoginMarker.member_id == alice.id)
    ).all()
    assert len(alice_markers) == 1 and alice_markers[0].key_id == "v1"

    # Malformed / conflicting key rings fail closed on read and reject on write.
    for bad_prev in (
        "{not-json",
        json.dumps(["v1"]),
        json.dumps({"v2": KEY_V1}),
        json.dumps({"v1": 12345}),
        json.dumps({"v1": "short"}),
        json.dumps({"v1": f" {KEY_V1} "}),
    ):
        monkeypatch.setattr(settings, "withdrawal_marker_previous_secrets", bad_prev)
        wf_bad = load_withdrawal_filter(session, tenant.id)
        if bad_prev != "{not-json" and bad_prev != json.dumps(["v1"]):
            assert wf_bad.has_purged_withdrawn_member is True
        assert wf_bad.is_actor_suppressed({"login": "alice"}) is True
        assert check_withdrawal_marker_key_integrity(session)["status"] == "blocked"
        with pytest.raises(WithdrawalMarkerKeyError):
            active_withdrawal_marker_key()

    # Active key format boundaries.
    monkeypatch.setattr(settings, "withdrawal_marker_previous_secrets", None)
    for bad_key_id in ("", "a" * 33, "bad/id", "bad id", "bad\nid"):
        monkeypatch.setattr(settings, "withdrawal_marker_key_id", bad_key_id)
        with pytest.raises(WithdrawalMarkerKeyError):
            active_withdrawal_marker_key()
    for good_key_id in ("a" * 32, "v2.prod_2026-12"):
        monkeypatch.setattr(settings, "withdrawal_marker_key_id", good_key_id)
        kid, _ = active_withdrawal_marker_key()
        assert kid == good_key_id
    monkeypatch.setattr(settings, "withdrawal_marker_key_id", "v2")
    for bad_secret in ("", "short", f" {KEY_V2}"):
        monkeypatch.setattr(settings, "withdrawal_marker_hmac_secret", bad_secret)
        with pytest.raises(WithdrawalMarkerKeyError):
            active_withdrawal_marker_key()


def test_cross_tenant_hmac_isolation_and_retired_marker_behavior(
    session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings, "withdrawal_marker_hmac_secret", KEY_V1)
    monkeypatch.setattr(settings, "withdrawal_marker_key_id", "v1")
    monkeypatch.setattr(settings, "withdrawal_marker_previous_secrets", None)

    t1, _i1, _r1, a1 = _seed_ws(session, slug="wm-iso-1", install_id=91011, repo_gh_id=92011)
    t2, _i2, _r2, a2 = _seed_ws(session, slug="wm-iso-2", install_id=91012, repo_gh_id=92012)
    assert compute_login_marker_hmac(KEY_V1.encode(), t1.id, "alice") != compute_login_marker_hmac(
        KEY_V1.encode(), t2.id, "alice"
    )

    grant_consent(session, t1.id, a1.id, "ingestion")
    withdraw_consent(session, t1.id, a1.id, "ingestion")
    session.commit()
    execute_member_purge(session, tenant_id=t1.id, member_id=a1.id, require_withdrawn_ingestion=True)

    # Purged Alice in tenant 1 does NOT suppress login-only Alice in tenant 2.
    assert load_withdrawal_filter(session, t1.id).is_actor_suppressed({"login": "alice"}) is True
    assert load_withdrawal_filter(session, t2.id).is_actor_suppressed({"login": "alice"}) is False

    # Retired marker is ignored by integrity check while still present in table.
    marker = session.exec(select(WithdrawalLoginMarker)).one()
    marker.retired_at = datetime.now(UTC)
    session.add(marker)
    session.commit()
    monkeypatch.setattr(settings, "withdrawal_marker_hmac_secret", None)
    report = check_withdrawal_marker_key_integrity(session)
    assert report["status"] == "pass"
    assert report["active_distinct_keys"] == 0
    assert a2.login == "alice"


def test_missing_secret_returns_503_preserves_intent_and_recovers_on_retry(
    client: TestClient, session: Session, engine: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    tenant, _repo = _seed_tenant(session)
    _seed_member(session, tenant, 9001, "alice")
    _login(client, 9001, "owner")
    url = "/api/v1/tenants/consent-test/me/consents"

    async def _no_redis(*_args: Any) -> bool:
        return False

    invalidated: list[uuid.UUID] = []
    monkeypatch.setattr("app.api.consents.enqueue_member_purge", _no_redis)
    monkeypatch.setattr(
        "app.api.consents.invalidate_dashboard_cache",
        lambda tid: invalidated.append(tid),
    )
    monkeypatch.setattr(settings, "withdrawal_marker_hmac_secret", None)
    monkeypatch.setattr(settings, "withdrawal_marker_key_id", "v1")
    monkeypatch.setattr(settings, "withdrawal_marker_previous_secrets", None)

    assert client.post(url, json={"scope": "a"}).status_code == 200
    invalidated.clear()

    r1 = client.post(url + "/a/withdraw")
    assert r1.status_code == 503
    b1 = r1.json()
    assert b1["granted"] is False
    assert b1["changed"] is True
    assert b1["withdrawn_at"] is not None
    assert b1["purge"] == "pending_unavailable"
    assert b1["retryable"] is True
    assert len(invalidated) == 1

    r2 = client.post(url + "/a/withdraw")
    assert r2.status_code == 503
    b2 = r2.json()
    assert b2["changed"] is False
    assert b2["withdrawn_at"] == b1["withdrawn_at"]
    assert b2["purge"] == "pending_unavailable"
    assert b2["retryable"] is True

    with Session(engine) as s:
        c = s.exec(select(Consent)).one()
        assert c.withdrawn_at is not None and c.purged_at is None
        assert s.exec(select(Member)).one().login == "alice"
        assert len(s.exec(select(AuditLog).where(AuditLog.action == "consent.withdrawn")).all()) == 1

    monkeypatch.setattr(settings, "withdrawal_marker_hmac_secret", KEY_V1)
    r3 = client.post(url + "/a/withdraw")
    assert r3.status_code == 200
    b3 = r3.json()
    assert b3["changed"] is False
    assert b3["purge"] == "completed"
    assert b3["withdrawn_at"] == b1["withdrawn_at"]

    r4 = client.post(url + "/a/withdraw")
    assert r4.status_code == 200
    assert r4.json()["purge"] == "already_purged"

    with Session(engine) as s:
        c = s.exec(select(Consent)).one()
        m = s.exec(select(Member)).one()
        assert c.purged_at is not None
        assert m.login.startswith("withdrawn-")
        assert len(s.exec(select(WithdrawalLoginMarker)).all()) == 1
        assert len(s.exec(select(AuditLog).where(AuditLog.action == "consent.withdrawn")).all()) == 1
        assert (
            len(s.exec(select(AuditLog).where(AuditLog.action == "member.personal_data_purged")).all())
            == 1
        )


def test_worker_retry_and_retention_rollback_recovery(
    engine: Any, session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    tenant, _inst, repo, alice = _seed_ws(
        session, slug="wm-worker", install_id=91003, repo_gh_id=92003
    )
    grant_consent(session, tenant.id, alice.id, "ingestion")
    consent, _ = withdraw_consent(session, tenant.id, alice.id, "ingestion")
    assert consent is not None
    session.add(
        RawEvent(
            tenant_id=tenant.id,
            repo_id=repo.id,
            delivery_id="wm-expired-raw",
            event_type="issues",
            payload_json={"action": "opened"},
            payload_hash="h",
            received_at=datetime.now(UTC) - timedelta(days=60),
        )
    )
    session.commit()

    monkeypatch.setattr(worker, "engine", engine)
    monkeypatch.setattr(settings, "withdrawal_marker_hmac_secret", None)

    with pytest.raises(Retry):
        asyncio.run(worker.purge_member_job({}, str(tenant.id), str(alice.id), str(consent.id)))

    with pytest.raises(WithdrawalMarkerKeyError):
        run_retention(session)
    with Session(engine) as fresh:
        assert (
            fresh.exec(select(RawEvent).where(RawEvent.delivery_id == "wm-expired-raw")).first()
            is not None
        )
        assert fresh.exec(select(Member).where(Member.id == alice.id)).one().login == "alice"

    monkeypatch.setattr(settings, "withdrawal_marker_hmac_secret", KEY_V1)
    counts = run_retention(session)
    assert counts["raw_events_deleted"] == 1
    assert counts["members_purged"] == 1
    with Session(engine) as fresh:
        c = fresh.exec(select(Consent).where(Consent.id == consent.id)).one()
        assert c.purged_at is not None
        assert len(fresh.exec(select(WithdrawalLoginMarker)).all()) == 1


def test_preflight_cli_states_missing_table_unset_secret_and_mismatch(
    engine: Any, session: Session, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(preflight, "engine", engine)
    monkeypatch.setattr(settings, "withdrawal_marker_hmac_secret", None)
    monkeypatch.setattr(settings, "withdrawal_marker_key_id", "v1")
    monkeypatch.setattr(settings, "withdrawal_marker_previous_secrets", None)

    # Zero active marker rows + unset secret passes preflight.
    assert preflight.main(["--require-migrated"]) == 0
    assert json.loads(capsys.readouterr().out)["status"] == "pass"

    tenant, _inst, _repo, alice = _seed_ws(
        session, slug="wm-pf", install_id=91004, repo_gh_id=92004
    )
    grant_consent(session, tenant.id, alice.id, "ingestion")
    withdraw_consent(session, tenant.id, alice.id, "ingestion")
    session.commit()

    monkeypatch.setattr(settings, "withdrawal_marker_hmac_secret", KEY_V1)
    execute_member_purge(
        session,
        tenant_id=tenant.id,
        member_id=alice.id,
        require_withdrawn_ingestion=True,
    )
    assert preflight.main(["--require-migrated"]) == 0
    assert json.loads(capsys.readouterr().out)["status"] == "pass"

    # Unset secret with 1 active marker row blocks preflight.
    monkeypatch.setattr(settings, "withdrawal_marker_hmac_secret", None)
    assert preflight.main(["--require-migrated"]) == 2
    out_missing = capsys.readouterr().out
    assert json.loads(out_missing)["withdrawal_markers"]["missing_key_ids"] == ["v1"]

    # Mismatched secret under same key_id blocks preflight with zero secrets leaked.
    monkeypatch.setattr(settings, "withdrawal_marker_hmac_secret", KEY_V2)
    assert preflight.main(["--require-migrated"]) == 2
    out_bad = capsys.readouterr().out
    assert json.loads(out_bad)["withdrawal_markers"]["mismatched_key_ids"] == ["v1"]
    assert KEY_V1 not in out_bad and KEY_V2 not in out_bad

    # Missing table with --require-migrated blocks cleanly.
    no_wlm_engine = create_engine("sqlite://")
    SQLModel.metadata.create_all(no_wlm_engine)
    with no_wlm_engine.begin() as conn:
        conn.execute(text("DROP TABLE withdrawal_login_markers"))
    monkeypatch.setattr(preflight, "engine", no_wlm_engine)
    assert preflight.main(["--require-migrated"]) == 2
    out_drop = capsys.readouterr().out
    assert json.loads(out_drop)["withdrawal_markers"]["reason"] == "missing_table"
    no_wlm_engine.dispose()


def test_sqlite_composite_foreign_keys_checks_and_uniqueness() -> None:
    fk_engine = create_engine("sqlite://")

    @event.listens_for(fk_engine, "connect")
    def _enable_fk(dbapi_conn: Any, _rec: Any) -> None:
        cur = dbapi_conn.cursor()
        cur.execute("PRAGMA foreign_keys=ON")
        cur.close()

    SQLModel.metadata.create_all(fk_engine)
    fp = compute_marker_key_fingerprint(KEY_V1.encode())
    good_hmac = "a" * 64

    with Session(fk_engine) as s:
        t1 = Tenant(slug="t1", name="T1")
        t2 = Tenant(slug="t2", name="T2")
        s.add_all([t1, t2])
        s.flush()
        m1 = Member(tenant_id=t1.id, github_id=1, login="alice", role="owner")
        m1b = Member(tenant_id=t1.id, github_id=2, login="bob", role="member")
        m2 = Member(tenant_id=t2.id, github_id=1, login="alice", role="owner")
        s.add_all([m1, m1b, m2])
        s.flush()
        c1_ing, _ = grant_consent(s, t1.id, m1.id, "ingestion")
        c1_map, _ = grant_consent(s, t1.id, m1.id, "contribution_map")
        c1b_ing, _ = grant_consent(s, t1.id, m1b.id, "ingestion")
        c2_ing, _ = grant_consent(s, t2.id, m2.id, "ingestion")
        s.commit()

        # Valid: ingestion consent + manual purge (both NULL).
        s.add(
            WithdrawalLoginMarker(
                tenant_id=t1.id,
                member_id=m1.id,
                source_consent_id=c1_ing.id,
                source_consent_scope="ingestion",
                key_id="v1",
                key_fingerprint=fp,
                login_hmac=good_hmac,
            )
        )
        s.add(
            WithdrawalLoginMarker(
                tenant_id=t1.id,
                member_id=m1.id,
                source_consent_id=None,
                source_consent_scope=None,
                key_id="v1",
                key_fingerprint=fp,
                login_hmac="b" * 64,
            )
        )
        s.commit()

        invalid_cases = [
            ("dup_with_consent", t1.id, m1.id, c1_ing.id, "ingestion", "v1", fp, good_hmac),
            ("dup_no_consent", t1.id, m1.id, None, None, "v1", fp, "b" * 64),
            ("cross_tenant_member", t1.id, m2.id, None, None, "v1", fp, "c" * 64),
            ("cross_tenant_consent", t1.id, m1.id, c2_ing.id, "ingestion", "v1", fp, "c" * 64),
            ("wrong_member_consent", t1.id, m1.id, c1b_ing.id, "ingestion", "v1", fp, "c" * 64),
            ("wrong_scope_actual", t1.id, m1.id, c1_map.id, "contribution_map", "v1", fp, "c" * 64),
            ("wrong_scope_forged", t1.id, m1.id, c1_map.id, "ingestion", "v1", fp, "c" * 64),
            ("partial_null_scope", t1.id, m1.id, c1_ing.id, None, "v1", fp, "c" * 64),
            ("dangling_scope", t1.id, m1.id, None, "ingestion", "v1", fp, "c" * 64),
            ("bad_key_id", t1.id, m1.id, None, None, "bad key!", fp, "c" * 64),
            ("bad_hmac_upper", t1.id, m1.id, None, None, "v1", fp, "A" * 64),
            ("bad_fp_short", t1.id, m1.id, None, None, "v1", "a" * 32, "c" * 64),
        ]
        for _label, tid, mid, cid, scope, kid, kfp, hval in invalid_cases:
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
            with pytest.raises(IntegrityError), s.begin_nested():
                s.flush()
            s.rollback()
        assert s.exec(text("SELECT count(*) FROM withdrawal_login_markers")).scalar() == 2
    fk_engine.dispose()


def test_outer_numeric_commit_author_preserved_while_git_pii_minimized(
    session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Minimizing commit.author.{name,email} preserves date and outer numeric author."""
    monkeypatch.setattr(settings, "withdrawal_marker_hmac_secret", KEY_V1)
    monkeypatch.setattr(settings, "withdrawal_marker_key_id", "v1")
    monkeypatch.setattr(settings, "withdrawal_marker_previous_secrets", None)
    tenant, _inst, repo, alice = _seed_ws(
        session, slug="wm-git-min", install_id=91005, repo_gh_id=92005
    )
    bob = Member(
        tenant_id=tenant.id,
        github_id=9002,
        login="bob",
        display_name="Bob Example",
        role="member",
        active=True,
    )
    session.add(bob)
    session.flush()
    grant_consent(session, tenant.id, alice.id, "ingestion")
    withdraw_consent(session, tenant.id, alice.id, "ingestion")
    session.commit()
    execute_member_purge(
        session,
        tenant_id=tenant.id,
        member_id=alice.id,
        require_withdrawn_ingestion=True,
    )

    class _RestCommitClient:
        def paginate(
            self, path: str, params: dict[str, Any] | None = None
        ) -> list[list[dict[str, Any]]]:
            if path.endswith("/commits"):
                return [
                    [
                        {
                            "sha": "f" * 40,
                            "author": {"id": 9002, "login": "bob"},
                            "commit": {
                                "message": "feat: preserve outer bob",
                                "author": {
                                    "name": "Alice Example",
                                    "email": "alice@example.invalid",
                                    "date": "2026-12-01T12:00:00Z",
                                },
                                "committer": {
                                    "name": "Bob Example",
                                    "email": "bob@example.invalid",
                                    "date": "2026-12-01T12:05:00Z",
                                },
                            },
                        }
                    ]
                ]
            return []

        def get(
            self, path: str, params: dict[str, Any] | None = None
        ) -> dict[str, Any]:
            return {}

    res = BackfillService(
        session, _RestCommitClient(), tenant_id=tenant.id, repo=repo
    ).run()
    assert res.status == "ready"
    cm = session.exec(select(Commit).where(Commit.sha == "f" * 40)).one()
    assert cm.author_login == "bob"
    assert cm.committed_at is not None

    ev = session.exec(
        select(RawEvent).where(
            RawEvent.tenant_id == tenant.id, RawEvent.event_type == "backfill.commit"
        )
    ).one()
    blob = json.dumps(ev.payload_json).lower()
    assert "alice example" not in blob
    assert "alice@example.invalid" not in blob
    assert "bob example" not in blob
    assert "bob@example.invalid" not in blob
    assert ev.payload_json["commit"]["author"] == {"date": "2026-12-01T12:00:00Z"}
    assert ev.payload_json["commit"]["committer"] == {"date": "2026-12-01T12:05:00Z"}
    assert ev.payload_hash == canonical_payload_hash(ev.payload_json)

    wf = load_withdrawal_filter(session, tenant.id)
    _, changed = redact_payload_for_withdrawal(ev.payload_json, wf)
    assert changed is False
