"""Regression tests for tenant-scoped HMAC withdrawal login markers."""

from __future__ import annotations

import json
from typing import Any

import pytest
from sqlalchemy import event, text
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, SQLModel, create_engine, select

from app.consents.service import grant_consent, withdraw_consent
from app.core.config import settings
from app.ingestion.backfill import BackfillService
from app.ingestion.privacy import (
    canonical_payload_hash,
    compute_marker_key_fingerprint,
    load_withdrawal_filter,
    redact_payload_for_withdrawal,
)
from app.ingestion.retention import execute_member_purge
from app.models import (
    Commit,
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
