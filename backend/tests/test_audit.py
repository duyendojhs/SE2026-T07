import json
from pathlib import Path

import pytest
from sqlalchemy import text
from sqlmodel import Session, select

from app.audit.service import AuditService
from app.core.config import settings
from app.models import AuditCheckpoint, Tenant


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

