"""Unit and preflight tests for withdrawal marker HMAC key validation (#177)."""

from __future__ import annotations

import json
import logging
from datetime import UTC, datetime
from typing import Any

import pytest
from sqlalchemy.engine import Engine
from sqlmodel import Session

from app.consents import preflight
from app.consents.service import grant_consent, withdraw_consent
from app.core.config import settings
from app.ingestion.privacy import (
    WithdrawalMarkerKeyError,
    active_withdrawal_marker_key,
    check_withdrawal_marker_key_integrity,
    compute_login_marker_hmac,
    compute_marker_key_fingerprint,
    is_withdrawn_placeholder_login,
    load_withdrawal_marker_key_ring,
    normalize_login_for_marker,
    verify_marker_key_fingerprint_compatibility,
)
from app.models import Consent, Member, Tenant, WithdrawalLoginMarker

KEY_V1 = "synthetic-marker-key-v1-disposable-only"
KEY_V2 = "synthetic-marker-key-v2-disposable-only"
KEY_V3 = "synthetic-marker-key-v3-disposable-only"


def _set_keys(
    monkeypatch: pytest.MonkeyPatch,
    *,
    secret: str | None = KEY_V1,
    key_id: str = "v1",
    previous: str | None = None,
) -> None:
    monkeypatch.setattr(settings, "withdrawal_marker_hmac_secret", secret)
    monkeypatch.setattr(settings, "withdrawal_marker_key_id", key_id)
    monkeypatch.setattr(settings, "withdrawal_marker_previous_secrets", previous)


def _seed_tenant_member_consent(
    session: Session, *, slug: str = "t1", github_id: int = 1, login: str = "alice"
) -> tuple[Tenant, Member, Consent]:
    tenant = Tenant(slug=slug, name=slug.upper())
    session.add(tenant)
    session.flush()
    member = Member(tenant_id=tenant.id, github_id=github_id, login=login, role="owner")
    session.add(member)
    session.flush()
    consent, _ = grant_consent(session, tenant.id, member.id, "ingestion")
    session.commit()
    return tenant, member, consent


def test_placeholder_login_detection_and_normalization() -> None:
    assert is_withdrawn_placeholder_login("withdrawn-0123456789ab") is True
    assert is_withdrawn_placeholder_login("WITHDRAWN-0123456789AB") is True
    assert is_withdrawn_placeholder_login("  withdrawn-deadbeefcafe  ") is True
    assert is_withdrawn_placeholder_login("withdrawn-user") is False
    assert is_withdrawn_placeholder_login("withdrawn-0123456789a") is False
    assert is_withdrawn_placeholder_login("withdrawn-zzzzzzzzzzzz") is False
    assert is_withdrawn_placeholder_login(None) is False
    assert is_withdrawn_placeholder_login("") is False

    assert normalize_login_for_marker("  Alice  ") == "alice"
    assert normalize_login_for_marker("withdrawn-0123456789ab") is None
    assert normalize_login_for_marker("WITHDRAWN-0123456789AB") is None
    assert normalize_login_for_marker("   ") is None
    assert normalize_login_for_marker(None) is None
    assert normalize_login_for_marker("withdrawn-user") == "withdrawn-user"


def test_hmac_tenant_isolation_and_fingerprint_domain_separation(
    session: Session,
) -> None:
    t1, _m1, _c1 = _seed_tenant_member_consent(session, slug="tenant-a", github_id=1)
    t2, _m2, _c2 = _seed_tenant_member_consent(session, slug="tenant-b", github_id=2)

    d1 = compute_login_marker_hmac(KEY_V1.encode(), t1.id, "alice")
    d2 = compute_login_marker_hmac(KEY_V1.encode(), t2.id, "alice")
    d_v2 = compute_login_marker_hmac(KEY_V2.encode(), t1.id, "alice")
    fp1 = compute_marker_key_fingerprint(KEY_V1.encode())
    fp2 = compute_marker_key_fingerprint(KEY_V2.encode())

    assert len(d1) == 64
    assert len(fp1) == 64
    assert d1 != d2
    assert d1 != d_v2
    assert d1 != fp1
    assert fp1 != fp2


def test_valid_and_rotated_key_ring(monkeypatch: pytest.MonkeyPatch) -> None:
    _set_keys(monkeypatch, secret=KEY_V1, key_id="v1", previous=None)
    assert active_withdrawal_marker_key() == ("v1", KEY_V1.encode("utf-8"))
    assert load_withdrawal_marker_key_ring() == {"v1": KEY_V1.encode("utf-8")}

    _set_keys(
        monkeypatch,
        secret=KEY_V2,
        key_id="v2",
        previous=json.dumps({"v1": KEY_V1}),
    )
    assert active_withdrawal_marker_key() == ("v2", KEY_V2.encode("utf-8"))
    assert load_withdrawal_marker_key_ring() == {
        "v1": KEY_V1.encode("utf-8"),
        "v2": KEY_V2.encode("utf-8"),
    }


@pytest.mark.parametrize(
    ("secret", "key_id", "previous", "expected_error"),
    [
        (None, "v1", None, None),
        ("", "v1", None, "current_secret_empty"),
        (f" {KEY_V1}", "v1", None, "current_secret_whitespace"),
        (f"{KEY_V1}\n", "v1", None, "current_secret_whitespace"),
        ("too-short", "v1", None, "current_secret_too_short"),
        (KEY_V1, "bad key!", None, "current_key_id_invalid"),
        (KEY_V1, "v1\n", None, "current_key_id_invalid"),
        (KEY_V1, "v1", "not-json", "previous_secrets_invalid_json"),
        (KEY_V1, "v1", "[]", "previous_secrets_not_object"),
        (KEY_V1, "v1", json.dumps({"bad id": KEY_V2}), "previous_key_id_invalid"),
        (KEY_V1, "v1", json.dumps({"v0\n": KEY_V2}), "previous_key_id_invalid"),
        (KEY_V1, "v1", json.dumps({"v1": KEY_V2}), "duplicate_key_id"),
        (
            KEY_V2,
            "v2",
            '{"v1":"' + KEY_V1 + '","v1":"' + KEY_V3 + '"}',
            "duplicate_key_id",
        ),
        (KEY_V2, "v2", json.dumps({"v1": 123}), "previous_secret_invalid_type"),
        (KEY_V2, "v2", json.dumps({"v1": f" {KEY_V1}"}), "previous_secret_whitespace"),
        (KEY_V2, "v2", json.dumps({"v1": "short"}), "previous_secret_too_short"),
        (KEY_V2, "v2", json.dumps({KEY_V1: "v1"}), "previous_key_id_invalid"),
        (
            KEY_V2,
            "v2",
            json.dumps({"SYNTHETIC-CANARY-REV": "v1"}),
            "previous_secret_too_short",
        ),
        (
            KEY_V2,
            "v2",
            json.dumps({"SYNTHETIC-CANARY-REV": " v1"}),
            "previous_secret_whitespace",
        ),
        (KEY_V2, "v2", r'{"v1":"\ud800"}', "previous_secret_invalid_encoding"),
        (KEY_V2, "v2", r'{"\ud800":"' + KEY_V1 + '"}', "previous_key_id_invalid"),
        ("bad-\ud800-secret-16b", "v1", None, "current_secret_invalid_encoding"),
        (
            KEY_V2,
            "v2",
            json.dumps({"v1": [{"nested": KEY_V1}]}),
            "previous_secret_invalid_type",
        ),
    ],
)
def test_invalid_key_configurations_fail_closed_without_secret_leaks(
    session: Session,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    secret: str | None,
    key_id: str,
    previous: str | None,
    expected_error: str | None,
) -> None:
    _set_keys(monkeypatch, secret=secret, key_id=key_id, previous=previous)
    caplog.set_level(logging.ERROR)

    with pytest.raises(WithdrawalMarkerKeyError) as exc_info:
        active_withdrawal_marker_key()

    ring = load_withdrawal_marker_key_ring()
    report = check_withdrawal_marker_key_integrity(session, require_active_key=True)
    assert report["status"] == "blocked"
    assert report["active_key_configured"] is False
    if expected_error is not None:
        assert expected_error in report["key_ring_errors"]
        assert report["key_ring_error_count"] >= 1
    if expected_error == "duplicate_key_id":
        assert "v1" not in ring

    combined_output = (
        json.dumps(report) + "\n" + str(exc_info.value) + "\n" + caplog.text
    )
    for sensitive in (
        KEY_V1,
        KEY_V2,
        KEY_V3,
        "SYNTHETIC-CANARY-REV",
        "too-short",
        "bad-\ud800-secret-16b",
        "\\ud800",
    ):
        assert sensitive not in combined_output
    assert "v1" not in json.dumps(report["key_ring_errors"])


def test_preflight_checks_active_mismatched_and_historical_retired_keys(
    session: Session,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    tenant, member, consent = _seed_tenant_member_consent(session)
    fp_v1 = compute_marker_key_fingerprint(KEY_V1.encode())
    fp_v2 = compute_marker_key_fingerprint(KEY_V2.encode())
    fp_old = compute_marker_key_fingerprint(KEY_V3.encode())

    # Active marker with v1 and retired historical marker with v0.
    session.add_all(
        [
            WithdrawalLoginMarker(
                tenant_id=tenant.id,
                member_id=member.id,
                source_consent_id=consent.id,
                source_consent_scope="ingestion",
                key_id="v1",
                key_fingerprint=fp_v1,
                login_hmac=compute_login_marker_hmac(KEY_V1.encode(), tenant.id, "alice"),
            ),
            WithdrawalLoginMarker(
                tenant_id=tenant.id,
                member_id=member.id,
                source_consent_id=None,
                source_consent_scope=None,
                key_id="v0",
                key_fingerprint=fp_old,
                login_hmac=compute_login_marker_hmac(KEY_V3.encode(), tenant.id, "alice"),
                retired_at=datetime.now(UTC),
            ),
        ]
    )
    session.commit()

    # Retired v0 dropped from key ring does not block preflight, while active v1+v2 pass.
    _set_keys(
        monkeypatch,
        secret=KEY_V2,
        key_id="v2",
        previous=json.dumps({"v1": KEY_V1}),
    )
    ok_report = check_withdrawal_marker_key_integrity(session, require_active_key=True)
    assert ok_report["status"] == "pass"
    assert ok_report["active_key_configured"] is True
    assert ok_report["active_distinct_keys"] == 1
    assert ok_report["retired_distinct_keys"] == 1
    assert ok_report["missing_key_ids"] == []
    assert ok_report["mismatched_key_ids"] == []

    # Reusing active key_id v1 with wrong bytes fails compatibility and preflight.
    caplog.set_level(logging.ERROR)
    with pytest.raises(WithdrawalMarkerKeyError, match="mismatch"):
        verify_marker_key_fingerprint_compatibility(
            session, key_id="v1", key_fingerprint=fp_v2
        )
    # Reusing retired historical key_id v0 with different bytes is also rejected.
    with pytest.raises(WithdrawalMarkerKeyError, match="mismatch"):
        verify_marker_key_fingerprint_compatibility(
            session, key_id="v0", key_fingerprint=fp_v2
        )
    # Matching fingerprint passes compatibility check.
    verify_marker_key_fingerprint_compatibility(
        session, key_id="v1", key_fingerprint=fp_v1
    )

    _set_keys(monkeypatch, secret=KEY_V2, key_id="v1", previous=None)
    mismatch_report = check_withdrawal_marker_key_integrity(session)
    assert mismatch_report["status"] == "blocked"
    assert mismatch_report["mismatched_key_ids"] == ["v1"]

    # Reusing retired historical key_id v0 with wrong bytes also blocks preflight.
    _set_keys(
        monkeypatch,
        secret=KEY_V2,
        key_id="v0",
        previous=json.dumps({"v1": KEY_V1}),
    )
    retired_mismatch = check_withdrawal_marker_key_integrity(session)
    assert retired_mismatch["status"] == "blocked"
    assert retired_mismatch["mismatched_key_ids"] == ["v0"]

    # Missing active key v1 blocks preflight even without require_active_key.
    _set_keys(monkeypatch, secret=KEY_V2, key_id="v2", previous=None)
    missing_report = check_withdrawal_marker_key_integrity(session)
    assert missing_report["status"] == "blocked"
    assert missing_report["missing_key_ids"] == ["v1"]

    combined = json.dumps(mismatch_report) + json.dumps(missing_report) + caplog.text
    for sensitive in (KEY_V1, KEY_V2, KEY_V3):
        assert sensitive not in combined


def test_preflight_cli_with_legacy_data_and_missing_marker_table(
    engine: Engine,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr(preflight, "engine", engine)
    _set_keys(monkeypatch, secret=KEY_V1, key_id="v1", previous=None)

    with Session(engine) as s:
        tenant, member, _consent = _seed_tenant_member_consent(s)
        withdrawn, _ = withdraw_consent(s, tenant.id, member.id, "ingestion")
        assert withdrawn is not None
        withdrawn_id = withdrawn.id
        withdrawn.legacy_unreconciled = True
        s.add(withdrawn)
        s.commit()

    # Valid marker keys do NOT mask unresolved legacy withdrawal blockers.
    rc = preflight.main(["--require-migrated"])
    out = json.loads(capsys.readouterr().out)
    assert rc == 2
    assert out["status"] == "blocked"
    assert out["blockers"]["legacy_unreconciled_rows"] == 1
    assert out["withdrawal_markers"]["status"] == "pass"
    assert KEY_V1 not in json.dumps(out)

    # Clear legacy flag -> CLI passes.
    with Session(engine) as s:
        row = s.get(Consent, withdrawn_id)
        assert row is not None
        row.legacy_unreconciled = False
        s.add(row)
        s.commit()
    rc_ok = preflight.main(["--require-migrated"])
    out_ok = json.loads(capsys.readouterr().out)
    assert rc_ok == 0
    assert out_ok["status"] == "pass"
    assert out_ok["withdrawal_markers"]["status"] == "pass"

    # Drop withdrawal_login_markers -> --require-migrated blocks on missing_table.
    with engine.begin() as conn:
        conn.exec_driver_sql("DROP TABLE withdrawal_login_markers")
    rc_missing = preflight.main(["--require-migrated"])
    out_missing = json.loads(capsys.readouterr().out)
    assert rc_missing == 2
    assert out_missing["status"] == "blocked"
    assert out_missing["withdrawal_markers"]["reason"] == "missing_table"

    # Incompatible draft table missing key_fingerprint/retired_at blocks cleanly.
    with engine.begin() as conn:
        conn.exec_driver_sql(
            "CREATE TABLE withdrawal_login_markers (id TEXT PRIMARY KEY, key_id TEXT NOT NULL)"
        )
    rc_incompat = preflight.main(["--require-migrated"])
    out_incompat = json.loads(capsys.readouterr().out)
    assert rc_incompat == 2
    assert out_incompat["status"] == "blocked"
    assert out_incompat["withdrawal_markers"]["reason"] == "incompatible_schema"
    assert out_incompat["withdrawal_markers"]["missing_columns"] == [
        "key_fingerprint",
        "retired_at",
    ]


def test_preflight_cli_preserves_empty_schema_without_marker_secret(
    engine: Engine,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Preserves #180/#194 empty-table preflight while keeping require_active_key strict."""
    monkeypatch.setattr(preflight, "engine", engine)
    _set_keys(monkeypatch, secret=None, key_id="v1", previous=None)

    rc = preflight.main(["--require-migrated"])
    out = json.loads(capsys.readouterr().out)
    assert rc == 0
    assert out["status"] == "pass"
    assert out["withdrawal_markers"]["active_key_configured"] is False
    assert out["withdrawal_markers"]["active_distinct_keys"] == 0

    with Session(engine) as s:
        strict: dict[str, Any] = check_withdrawal_marker_key_integrity(
            s, require_active_key=True
        )
        assert strict["status"] == "blocked"


def test_shared_secret_reuse_rejected_without_secret_leaks(
    session: Session,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.ERROR)
    for shared_value in (settings.audit_hmac_secret, settings.session_secret):
        _set_keys(monkeypatch, secret=shared_value, key_id="v1", previous=None)
        with pytest.raises(WithdrawalMarkerKeyError):
            active_withdrawal_marker_key()
        report = check_withdrawal_marker_key_integrity(session, require_active_key=True)
        assert report["status"] == "blocked"
        assert "current_secret_reuses_shared_secret" in report["key_ring_errors"]
        assert shared_value not in json.dumps(report) + caplog.text

    _set_keys(
        monkeypatch,
        secret=KEY_V2,
        key_id="v2",
        previous=json.dumps({"v1": settings.audit_hmac_secret}),
    )
    prev_report = check_withdrawal_marker_key_integrity(session)
    assert prev_report["status"] == "blocked"
    assert "previous_secret_reuses_shared_secret" in prev_report["key_ring_errors"]
    assert settings.audit_hmac_secret not in json.dumps(prev_report) + caplog.text


def test_backend_preflight_and_worker_startup_enforce_marker_key_on_empty_table(
    engine: Engine,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    caplog: pytest.LogCaptureFixture,
) -> None:
    import asyncio

    from app import worker as worker_module

    monkeypatch.setattr(preflight, "engine", engine)
    monkeypatch.setattr(worker_module, "engine", engine)
    assert worker_module.WorkerSettings.on_startup is worker_module.verify_worker_marker_key_startup

    # Empty table + missing key: --require-marker-key blocks both backend and worker.
    _set_keys(monkeypatch, secret=None, key_id="v1", previous=None)
    rc_missing = preflight.main(["--require-migrated", "--require-marker-key"])
    out_missing = json.loads(capsys.readouterr().out)
    assert rc_missing == 2
    assert out_missing["status"] == "blocked"
    assert out_missing["withdrawal_markers"]["active_key_configured"] is False
    assert out_missing["withdrawal_markers"]["active_key_fingerprint"] is None
    with pytest.raises(WithdrawalMarkerKeyError, match="active_key_missing"):
        asyncio.run(worker_module.verify_worker_marker_key_startup({}))

    # Empty table + valid dedicated key: both pass with matching non-secret fingerprint.
    _set_keys(monkeypatch, secret=KEY_V1, key_id="v1", previous=None)
    caplog.set_level(logging.INFO)
    rc_ok = preflight.main(["--require-migrated", "--require-marker-key"])
    out_ok = json.loads(capsys.readouterr().out)
    assert rc_ok == 0
    assert out_ok["status"] == "pass"
    wm = out_ok["withdrawal_markers"]
    expected_fp = compute_marker_key_fingerprint(KEY_V1.encode())
    assert wm["active_key_id"] == "v1"
    assert wm["active_key_fingerprint"] == expected_fp
    assert KEY_V1 not in json.dumps(out_ok)

    asyncio.run(worker_module.verify_worker_marker_key_startup({}))
    assert expected_fp in caplog.text
    assert KEY_V1 not in caplog.text

    # Seed an active marker under KEY_V1, then boot worker with a diverged secret KEY_V2.
    with Session(engine) as s:
        tenant, member, consent = _seed_tenant_member_consent(s, slug="parity-t")
        s.add(
            WithdrawalLoginMarker(
                tenant_id=tenant.id,
                member_id=member.id,
                source_consent_id=consent.id,
                source_consent_scope="ingestion",
                key_id="v1",
                key_fingerprint=expected_fp,
                login_hmac=compute_login_marker_hmac(KEY_V1.encode(), tenant.id, "alice"),
            )
        )
        s.commit()

    _set_keys(monkeypatch, secret=KEY_V2, key_id="v1", previous=None)
    with pytest.raises(WithdrawalMarkerKeyError, match="mismatched_marker_key_fingerprints"):
        asyncio.run(worker_module.verify_worker_marker_key_startup({}))
    assert KEY_V2 not in caplog.text


def test_withdraw_commits_independently_when_inline_purge_lacks_marker_key(
    client: Any,
    session: Session,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from sqlmodel import select

    from app.auth.session import SessionData, create_session_token
    from app.models import AuditLog

    tenant, member, _consent = _seed_tenant_member_consent(
        session, slug="withdraw-indep", github_id=8801, login="alice"
    )
    token = create_session_token(
        SessionData(
            github_id=8801,
            login="alice",
            tenant_slug=tenant.slug,
            role="owner",
        )
    )
    client.cookies.set(settings.session_cookie_name, token)

    async def redis_down(*args: Any, **kwargs: Any) -> bool:
        return False

    monkeypatch.setattr("app.api.consents.enqueue_member_purge", redis_down)
    _set_keys(monkeypatch, secret=None, key_id="v1", previous=None)

    resp = client.post(f"/api/v1/tenants/{tenant.slug}/me/consents/a/withdraw")
    assert resp.status_code == 200
    body = resp.json()
    assert body["granted"] is False
    assert body["changed"] is True
    assert body["withdrawn_at"] is not None
    assert body["purge"] == "pending_unavailable"

    session.expire_all()
    m_after = session.get(Member, member.id)
    assert m_after is not None and m_after.login == "alice"
    consent_rows = session.exec(
        select(Consent).where(Consent.member_id == member.id)
    ).all()
    assert len(consent_rows) == 1
    assert consent_rows[0].withdrawn_at is not None
    assert consent_rows[0].purged_at is None
    assert session.exec(select(WithdrawalLoginMarker)).all() == []
    assert (
        len(
            session.exec(
                select(AuditLog).where(
                    AuditLog.tenant_id == tenant.id,
                    AuditLog.action == "consent.withdrawn",
                )
            ).all()
        )
        == 1
    )


@pytest.mark.parametrize(
    ("previous", "expected_code"),
    [
        (json.dumps({"SYNTHETIC-CANARY-REV": "v1"}), "previous_secret_too_short"),
        (json.dumps({"SYNTHETIC-CANARY-REV": " v1"}), "previous_secret_whitespace"),
        (r'{"v1":"\ud800"}', "previous_secret_invalid_encoding"),
    ],
)
def test_preflight_cli_invalid_previous_secrets_blocked_without_leak_or_traceback(
    engine: Engine,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    caplog: pytest.LogCaptureFixture,
    previous: str,
    expected_code: str,
) -> None:
    monkeypatch.setattr(preflight, "engine", engine)
    _set_keys(monkeypatch, secret=KEY_V2, key_id="v2", previous=previous)
    caplog.set_level(logging.ERROR)

    rc = preflight.main(["--require-migrated"])
    captured = capsys.readouterr()
    assert rc == 2
    assert "Traceback" not in captured.err
    payload = json.loads(captured.out)
    assert payload["status"] == "blocked"
    wm = payload["withdrawal_markers"]
    assert wm["status"] == "blocked"
    assert wm["key_ring_error_count"] == 1
    assert wm["key_ring_errors"] == [expected_code]

    combined = captured.out + "\n" + captured.err + "\n" + caplog.text
    for canary in ("SYNTHETIC-CANARY-REV", KEY_V2, "\ud800"):
        assert canary not in combined
