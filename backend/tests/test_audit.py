import json
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlmodel import Session, select

from app.audit.backfill_anchors import run_backfill_anchors
from app.audit.service import (
    CHECKPOINT_EVERY,
    GENESIS,
    AuditIntegrityError,
    AuditService,
    entry_digest,
)
from app.auth.session import SessionData, create_session_token
from app.consents.service import (
    CONSENT_VERSION,
    SCOPE_INGESTION,
    SCOPE_PULSE,
)
from app.core.config import settings
from app.ingestion.retention import purge_member_personal_data
from app.models import (
    AuditCheckpoint,
    AuditLog,
    Consent,
    Member,
    Tenant,
)


def test_audit_chain_verifies_and_stores_only_actor_hash(session: Session) -> None:
    tenant = Tenant(slug="audit-test", name="Audit Test")
    session.add(tenant)
    session.commit()

    service = AuditService(secret="test-secret")
    entry = service.append(
        session,
        tenant_id=tenant.id,
        actor_id="alice@example.com",
        action="github.backfill",
        resource="duyendojhs/SE2026-T07/issues",
        request_payload={"repo": "duyendojhs/SE2026-T07"},
    )
    session.commit()

    assert entry.actor_hash != "alice@example.com"
    assert "alice" not in entry.actor_hash
    assert "example.com" not in entry.actor_hash
    assert session.exec(select(AuditCheckpoint)).first() is not None
    assert service.verify(session, tenant_id=tenant.id)["valid"] is True


def test_audit_tampering_is_detected(session: Session) -> None:
    tenant = Tenant(slug="tamper-test", name="Tamper Test")
    session.add(tenant)
    session.commit()
    service = AuditService(secret="test-secret")
    entry = service.append(
        session,
        tenant_id=tenant.id,
        actor_id="system:test",
        action="github.fetch",
        resource="repo",
    )
    session.commit()

    session.connection().execute(
        text("UPDATE audit_logs SET action = :action WHERE id = :id"),
        {"action": "tampered", "id": entry.id.hex},
    )
    session.commit()

    result = service.verify(session, tenant_id=tenant.id)

    assert result["valid"] is False
    assert result["reason"] == "entry hash mismatch"


def test_missing_audit_entry_breaks_the_chain(session: Session) -> None:
    tenant = Tenant(slug="delete-test", name="Delete Test")
    session.add(tenant)
    session.commit()
    service = AuditService(secret="test-secret")
    first = service.append(
        session,
        tenant_id=tenant.id,
        actor_id="system:test",
        action="first",
        resource="repo",
    )
    service.append(
        session,
        tenant_id=tenant.id,
        actor_id="system:test",
        action="second",
        resource="repo",
    )
    session.commit()

    session.connection().execute(
        text("DELETE FROM audit_logs WHERE id = :id"),
        {"id": first.id.hex},
    )
    session.commit()

    result = service.verify(session, tenant_id=tenant.id)

    assert result["valid"] is False
    assert result["reason"] in {"prev_hash mismatch", "checkpoint entry is missing"}


def test_request_hash_is_canonical_regardless_of_key_order() -> None:
    service = AuditService(secret="test-secret")
    left = service.request_hash({"b": 1, "a": {"y": 2, "x": 3}, "c": [1, 2]})
    right = service.request_hash({"c": [1, 2], "a": {"x": 3, "y": 2}, "b": 1})
    assert left == right


def _append_one(session: Session, slug: str) -> tuple[AuditService, Tenant]:
    tenant = Tenant(slug=slug, name=slug)
    session.add(tenant)
    session.commit()
    service = AuditService(secret="test-secret")
    service.append(
        session,
        tenant_id=tenant.id,
        actor_id="system:test",
        action="github.backfill",
        resource="repo",
    )
    session.commit()
    return service, tenant


def test_checkpoint_anchor_written_and_verified(
    session: Session, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings, "audit_checkpoint_path", str(tmp_path))
    service, tenant = _append_one(session, "anchor-ok")

    anchor_file = tmp_path / f"{tenant.id}.json"
    assert anchor_file.exists()
    anchor = json.loads(anchor_file.read_text(encoding="utf-8"))
    checkpoint = session.exec(select(AuditCheckpoint)).one()
    assert anchor["hash"] == checkpoint.hash
    assert anchor["checkpoint_id"] == str(checkpoint.id)

    result = service.verify(session, tenant_id=tenant.id)
    assert result["valid"] is True
    assert result["anchor"] == "verified"


def test_anchor_tamper_and_loss_are_detected(
    session: Session, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings, "audit_checkpoint_path", str(tmp_path))
    service, tenant = _append_one(session, "anchor-tamper")
    anchor_file = tmp_path / f"{tenant.id}.json"

    anchor = json.loads(anchor_file.read_text(encoding="utf-8"))
    anchor["hash"] = "f" * 64
    anchor_file.write_text(json.dumps(anchor), encoding="utf-8")
    tampered = service.verify(session, tenant_id=tenant.id)
    assert tampered["valid"] is False
    assert tampered["reason"] == "checkpoint anchor mismatch"

    anchor_file.unlink()
    missing = service.verify(session, tenant_id=tenant.id)
    assert missing["valid"] is False
    assert missing["reason"] == "checkpoint anchor missing"


def test_sequential_same_timestamp_appends_stay_ordered_by_seq(
    session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    tenant = Tenant(slug="audit-ties", name="Audit Ties")
    session.add(tenant)
    session.commit()
    fixed = datetime(2026, 12, 20, 4, 58, 27, 958775, tzinfo=UTC)
    times = iter([fixed, fixed, fixed, fixed + timedelta(seconds=10)])
    monkeypatch.setattr("app.audit.service.utcnow", lambda: next(times))
    service = AuditService(secret="test-secret")

    for action in ("member.personal_data_purged", "consent.granted", "pulse.submitted"):
        entry = service.append(
            session,
            tenant_id=tenant.id,
            actor_id="system:test",
            action=action,
            resource="audit-tie",
        )
        session.commit()
        assert service.verify(session, tenant_id=tenant.id)["valid"] is True
        assert entry.seq in {1, 2, 3}

    # A strictly later append must never wedge even after timestamp ties.
    late = service.append(
        session,
        tenant_id=tenant.id,
        actor_id="system:test",
        action="late",
        resource="audit-tie",
    )
    session.commit()
    assert late.seq == 4
    rows = session.exec(
        select(AuditLog).where(AuditLog.tenant_id == tenant.id).order_by(AuditLog.seq)
    ).all()
    assert [row.seq for row in rows] == [1, 2, 3, 4]
    assert service.verify(session, tenant_id=tenant.id)["valid"] is True


def test_verify_orders_forced_descending_uuids_and_checkpoint_ties_by_seq(
    session: Session,
) -> None:
    tenant = Tenant(slug="audit-forced", name="Audit Forced")
    session.add(tenant)
    session.commit()
    service = AuditService(secret="test-secret")
    fixed = datetime(2026, 12, 20, 4, 58, 27, 958775, tzinfo=UTC)
    # Forced IDs descend as the chain advances: the old (created_at, id)
    # ordering inverted this chain and wedged all later appends.
    ids = [uuid.UUID(int=3003), uuid.UUID(int=3002), uuid.UUID(int=3001)]
    prev_hash = GENESIS
    rows: list[dict[str, object]] = []
    for index, (entry_id, action) in enumerate(
        zip(
            ids, ("member.personal_data_purged", "consent.granted", "pulse.submitted"), strict=True
        ),
        start=1,
    ):
        digest = entry_digest(
            prev_hash=prev_hash,
            timestamp=fixed,
            tenant_id=tenant.id,
            actor_hash=service.actor_hash("system:test"),
            action=action,
            resource="forced",
            request_hash=service.request_hash({}),
        )
        rows.append(
            {
                "id": entry_id,
                "tenant_id": tenant.id,
                "seq": index,
                "actor_hash": service.actor_hash("system:test"),
                "action": action,
                "resource": "forced",
                "request_hash": service.request_hash({}),
                "prev_hash": prev_hash,
                "entry_hash": digest,
                "created_at": fixed,
            }
        )
        prev_hash = digest
    session.execute(AuditLog.__table__.insert(), rows)
    # Two checkpoints share a timestamp; the higher seq must be selected.
    session.execute(
        AuditCheckpoint.__table__.insert(),
        [
            {
                "id": uuid.UUID(int=4002),
                "tenant_id": tenant.id,
                "upto_entry_id": ids[0],
                "hash": str(rows[0]["entry_hash"]),
                "created_at": fixed,
            },
            {
                "id": uuid.UUID(int=4001),
                "tenant_id": tenant.id,
                "upto_entry_id": ids[2],
                "hash": str(rows[2]["entry_hash"]),
                "created_at": fixed,
            },
        ],
    )
    session.commit()

    result = service.verify(session, tenant_id=tenant.id)
    assert result["valid"] is True
    assert result["checked_entries"] == 3
    assert result["checkpoint_id"] == str(uuid.UUID(int=4001))


def test_anchor_is_written_only_after_commit_not_on_rollback(
    session: Session, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings, "audit_checkpoint_path", str(tmp_path))
    tenant = Tenant(slug="anchor-rollback", name="Anchor Rollback")
    session.add(tenant)
    session.commit()
    service = AuditService(secret="test-secret")
    service.append(
        session,
        tenant_id=tenant.id,
        actor_id="system:test",
        action="first",
        resource="repo",
    )
    anchor_file = tmp_path / f"{tenant.id}.json"
    assert not anchor_file.exists()
    session.rollback()
    assert not anchor_file.exists()
    assert session.exec(select(AuditLog)).all() == []

    # The same session can append and commit cleanly afterwards.
    service.append(
        session,
        tenant_id=tenant.id,
        actor_id="system:test",
        action="first",
        resource="repo",
    )
    session.commit()
    assert anchor_file.exists()
    assert service.verify(session, tenant_id=tenant.id)["valid"] is True


def test_append_conflict_uses_savepoint_and_preserves_caller_work(
    session: Session, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings, "audit_checkpoint_path", str(tmp_path))
    tenant = Tenant(slug="audit-savepoint", name="Audit Savepoint")
    session.add(tenant)
    session.commit()
    service = AuditService(secret="test-secret")
    service.append(
        session,
        tenant_id=tenant.id,
        actor_id="system:test",
        action="first",
        resource="repo",
    )
    session.commit()

    # Unrelated caller work already flushed in the same transaction.
    pending = Tenant(slug="caller-work", name="Caller Work")
    session.add(pending)
    session.flush()

    # Force the next append to collide with the existing first entry
    # (prev_hash GENESIS) on every attempt.
    monkeypatch.setattr(service, "_tip", lambda _session, _tenant_id: None)
    with pytest.raises(AuditIntegrityError):
        service.append(
            session,
            tenant_id=tenant.id,
            actor_id="system:test",
            action="conflict",
            resource="repo",
        )

    # The failed append did not roll back the caller's transaction.
    still_there = session.exec(select(Tenant).where(Tenant.slug == "caller-work")).first()
    assert still_there is not None
    session.commit()
    assert service.verify(session, tenant_id=tenant.id)["valid"] is True


def _forced_chain_rows(
    service: AuditService,
    tenant_id: uuid.UUID,
    fixed: datetime,
    ids: list[uuid.UUID],
    actions: tuple[str, ...],
) -> list[dict[str, object]]:
    """Build chained rows in logical order with caller-chosen UUIDs."""
    prev_hash = GENESIS
    rows: list[dict[str, object]] = []
    for seq, (entry_id, action) in enumerate(zip(ids, actions, strict=True), start=1):
        digest = entry_digest(
            prev_hash=prev_hash,
            timestamp=fixed,
            tenant_id=tenant_id,
            actor_hash=service.actor_hash("system:test"),
            action=action,
            resource="forced",
            request_hash=service.request_hash({}),
        )
        rows.append(
            {
                "id": entry_id,
                "tenant_id": tenant_id,
                "seq": seq,
                "actor_hash": service.actor_hash("system:test"),
                "action": action,
                "resource": "forced",
                "request_hash": service.request_hash({}),
                "prev_hash": prev_hash,
                "entry_hash": digest,
                "created_at": fixed,
            }
        )
        prev_hash = digest
    return rows


def test_verify_and_append_recover_forced_2_1_3_order(
    session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    tenant = Tenant(slug="audit-213", name="Audit 213")
    session.add(tenant)
    session.commit()
    service = AuditService(secret="test-secret")
    fixed = datetime(2026, 12, 20, 4, 58, 27, 958775, tzinfo=UTC)
    actions = ("member.personal_data_purged", "consent.granted", "pulse.submitted")
    rows = _forced_chain_rows(
        service,
        tenant.id,
        fixed,
        [uuid.UUID(int=5002), uuid.UUID(int=5001), uuid.UUID(int=5003)],
        actions,
    )
    session.execute(AuditLog.__table__.insert(), rows)
    session.execute(
        AuditCheckpoint.__table__.insert(),
        [
            {
                "id": uuid.UUID(int=6001),
                "tenant_id": tenant.id,
                "upto_entry_id": rows[2]["id"],
                "hash": rows[2]["entry_hash"],
                "created_at": fixed,
            }
        ],
    )
    session.commit()

    result = service.verify(session, tenant_id=tenant.id)
    assert result["valid"] is True
    assert result["checked_entries"] == 3

    # A strictly later append (T + 10s) must not wedge on the forced tie.
    late = fixed + timedelta(seconds=10)
    monkeypatch.setattr("app.audit.service.utcnow", lambda: late)
    entry = service.append(
        session,
        tenant_id=tenant.id,
        actor_id="system:test",
        action="late",
        resource="forced",
    )
    session.commit()
    assert entry.seq == 4
    assert entry.prev_hash == rows[2]["entry_hash"]
    assert service.verify(session, tenant_id=tenant.id)["checked_entries"] == 4


def test_checkpoint_at_row_1000_anchors_true_tip_with_tied_timestamps(
    session: Session, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings, "audit_checkpoint_path", str(tmp_path))
    fixed = datetime(2026, 12, 20, 4, 58, 27, 958775, tzinfo=UTC)
    monkeypatch.setattr("app.audit.service.utcnow", lambda: fixed)
    tenant = Tenant(slug="audit-1000", name="Audit 1000")
    session.add(tenant)
    session.commit()
    service = AuditService(secret="test-secret")
    anchor_file = tmp_path / f"{tenant.id}.json"

    last: AuditLog | None = None
    for index in range(1, CHECKPOINT_EVERY + 1):
        last = service.append(
            session,
            tenant_id=tenant.id,
            actor_id="system:test",
            action=f"tick-{index}",
            resource="row",
        )
    assert last is not None and last.seq == CHECKPOINT_EVERY
    # Anchors are deferred until the caller commits.
    assert not anchor_file.exists()
    session.commit()
    assert anchor_file.exists()

    checkpoints = session.exec(
        select(AuditCheckpoint).where(AuditCheckpoint.tenant_id == tenant.id)
    ).all()
    by_seq = {entry.id: entry.seq for entry in session.exec(select(AuditLog)).all()}
    assert sorted(by_seq[cp.upto_entry_id] for cp in checkpoints) == [1, CHECKPOINT_EVERY]
    anchor = json.loads(anchor_file.read_text(encoding="utf-8"))
    tip_checkpoint = next(cp for cp in checkpoints if cp.upto_entry_id == last.id)
    assert anchor["checkpoint_id"] == str(tip_checkpoint.id)
    result = service.verify(session, tenant_id=tenant.id)
    assert result["valid"] is True
    assert result["checked_entries"] == CHECKPOINT_EVERY
    assert result["anchor"] == "verified"


def test_purge_regrant_and_pulse_flow_keeps_chain_valid(
    client: TestClient, session: Session
) -> None:
    slug = "audit-flow"
    tenant = Tenant(slug=slug, name="Audit Flow")
    session.add(tenant)
    session.commit()
    member = Member(tenant_id=tenant.id, github_id=7771, login="alice", role="member")
    session.add(member)
    session.flush()
    for scope in (SCOPE_INGESTION, SCOPE_PULSE):
        session.add(
            Consent(
                tenant_id=tenant.id,
                member_id=member.id,
                scope_item=scope,
                consent_version=CONSENT_VERSION,
            )
        )
    session.commit()
    tenant_id, member_id = tenant.id, member.id
    service = AuditService()

    counts = purge_member_personal_data(session, tenant_id=tenant_id, member_id=member_id)
    assert counts["consents_withdrawn"] == 2
    assert service.verify(session, tenant_id=tenant_id)["valid"] is True

    token = create_session_token(
        SessionData(github_id=7771, login="alice", tenant_slug=slug, role="member")
    )
    client.cookies.set("gpc_session", token)
    for scope in (SCOPE_INGESTION, SCOPE_PULSE):
        response = client.post(f"/api/v1/tenants/{slug}/me/consents", json={"scope": scope})
        assert response.status_code == 200
        assert response.json()["granted"] is True
        session.rollback()
        assert service.verify(session, tenant_id=tenant_id)["valid"] is True

    response = client.post(
        f"/api/v1/tenants/{slug}/pulse/responses",
        json={"satisfaction": 4, "learning": 4, "support": 4},
    )
    assert response.status_code == 201
    session.rollback()
    result = service.verify(session, tenant_id=tenant_id)
    assert result["valid"] is True
    rows = session.exec(
        select(AuditLog).where(AuditLog.tenant_id == tenant_id).order_by(AuditLog.seq)
    ).all()
    assert [row.action for row in rows] == [
        "member.personal_data_purged",
        "consent.granted",
        "consent.granted",
        "pulse.submitted",
    ]
    assert [row.seq for row in rows] == [1, 2, 3, 4]


def test_backfill_missing_anchor_repairs_existing_workspace_when_anchor_path_enabled_later(
    session: Session, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # 1. Existing workspace created before AUDIT_CHECKPOINT_PATH was turned on.
    monkeypatch.setattr(settings, "audit_checkpoint_path", None)
    service, tenant = _append_one(session, "upgrade-anchor")
    service.append(
        session,
        tenant_id=tenant.id,
        actor_id="system:test",
        action="github.backfill",
        resource="repo",
    )
    session.commit()
    assert service.verify(session, tenant_id=tenant.id)["valid"] is True

    # 2. Turning on AUDIT_CHECKPOINT_PATH with an empty directory fails verify.
    monkeypatch.setattr(settings, "audit_checkpoint_path", str(tmp_path))
    before = service.verify(session, tenant_id=tenant.id)
    assert before["valid"] is False
    assert before["reason"] == "checkpoint anchor missing"

    # 3. Operator repair verifies chain, writes missing anchor, and audits repair.
    repair = service.backfill_missing_anchor(session, tenant_id=tenant.id)
    session.commit()
    assert repair["status"] == "backfilled"
    anchor_file = tmp_path / f"{tenant.id}.json"
    assert anchor_file.exists()

    after = service.verify(session, tenant_id=tenant.id)
    assert after["valid"] is True
    assert after["anchor"] == "verified"
    assert after["checked_entries"] == 3

    rows = session.exec(
        select(AuditLog).where(AuditLog.tenant_id == tenant.id).order_by(AuditLog.seq)
    ).all()
    assert rows[-1].action == "audit.anchor_backfilled"

    # 4. Re-running repair is a no-op and never overwrites an existing anchor.
    second = service.backfill_missing_anchor(session, tenant_id=tenant.id)
    session.commit()
    assert second["status"] == "skipped_anchor_exists"
    assert len(session.exec(select(AuditLog).where(AuditLog.tenant_id == tenant.id)).all()) == 3

    # 5. Deleting the anchor still fails verification (verify never self-heals).
    anchor_file.unlink()
    deleted = service.verify(session, tenant_id=tenant.id)
    assert deleted["valid"] is False
    assert deleted["reason"] == "checkpoint anchor missing"


def test_backfill_missing_anchor_never_overwrites_existing_or_writes_for_tampered_chain(
    session: Session, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Case A: existing tampered anchor must not be overwritten.
    monkeypatch.setattr(settings, "audit_checkpoint_path", str(tmp_path))
    service, tenant_a = _append_one(session, "existing-anchor")
    anchor_a = tmp_path / f"{tenant_a.id}.json"
    bad_payload = json.dumps({"hash": "f" * 64})
    anchor_a.write_text(bad_payload, encoding="utf-8")

    res_a = service.backfill_missing_anchor(session, tenant_id=tenant_a.id)
    session.commit()
    assert res_a["status"] == "skipped_anchor_exists"
    assert anchor_a.read_text(encoding="utf-8") == bad_payload
    assert service.verify(session, tenant_id=tenant_a.id)["reason"] == "checkpoint anchor mismatch"

    # Case B: tampered DB chain without anchor must fail repair without writing file.
    monkeypatch.setattr(settings, "audit_checkpoint_path", None)
    service_b, tenant_b = _append_one(session, "tampered-chain")
    entry_b = session.exec(select(AuditLog).where(AuditLog.tenant_id == tenant_b.id)).one()
    session.connection().execute(
        text("UPDATE audit_logs SET action = 'tampered' WHERE id = :id"),
        {"id": entry_b.id.hex},
    )
    session.commit()

    monkeypatch.setattr(settings, "audit_checkpoint_path", str(tmp_path))
    res_b = service_b.backfill_missing_anchor(session, tenant_id=tenant_b.id)
    assert res_b["status"] == "failed_verification"
    assert res_b["reason"] == "entry hash mismatch"
    assert not (tmp_path / f"{tenant_b.id}.json").exists()


def test_backfill_missing_anchor_handles_checkpoint_boundary_and_cli_runner(
    session: Session, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("app.audit.service.CHECKPOINT_EVERY", 3)
    monkeypatch.setattr(settings, "audit_checkpoint_path", None)
    service, tenant = _append_one(session, "boundary-cli")
    service.append(
        session,
        tenant_id=tenant.id,
        actor_id="system:test",
        action="github.backfill",
        resource="repo",
    )
    session.commit()

    monkeypatch.setattr(settings, "audit_checkpoint_path", str(tmp_path))
    # Dry-run reports would_backfill without creating anchor or audit entry.
    code_dry, dry_items = run_backfill_anchors(session, tenant_slug="boundary-cli", dry_run=True)
    assert code_dry == 0
    assert dry_items[0]["status"] == "would_backfill"
    assert not (tmp_path / f"{tenant.id}.json").exists()

    # Live run appends entry #3 (which hits CHECKPOINT_EVERY=3) and publishes
    # the newest checkpoint anchor so verify() passes cleanly.
    code, items = run_backfill_anchors(session, tenant_slug="boundary-cli", dry_run=False)
    assert code == 0
    assert items[0]["status"] == "backfilled"
    assert items[0]["verified"] is True
    assert service.verify(session, tenant_id=tenant.id)["valid"] is True
    assert service.verify(session, tenant_id=tenant.id)["anchor"] == "verified"
