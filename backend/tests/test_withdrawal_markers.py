"""Regression tests for tenant-scoped HMAC withdrawal login markers."""

from __future__ import annotations

from typing import Any

import pytest
from sqlalchemy import event, text
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, SQLModel, create_engine

from app.consents.service import grant_consent
from app.ingestion.privacy import compute_marker_key_fingerprint
from app.models import Member, Tenant, WithdrawalLoginMarker

KEY_V1 = "synthetic-marker-key-v1-disposable-only"

KEY_V2 = "synthetic-marker-key-v2-disposable-only"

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
