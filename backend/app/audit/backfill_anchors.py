"""One-time operator CLI to backfill missing audit checkpoint anchor files.

Run inside the backend container after enabling ``AUDIT_CHECKPOINT_PATH`` on an
existing workspace or recovering from a lost anchor volume:

    python -m app.audit.backfill_anchors [--tenant <slug>] [--dry-run]

The command verifies each workspace's hash chain and latest checkpoint before
writing a missing anchor file, refuses to overwrite any existing anchor, and
records an ``audit.anchor_backfilled`` audit entry in the same transaction.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Sequence
from typing import Any

from sqlmodel import Session, select

from app.audit.service import AuditService
from app.core.config import settings
from app.db import engine
from app.models import Tenant


def run_backfill_anchors(
    session: Session,
    *,
    tenant_slug: str | None = None,
    dry_run: bool = False,
) -> tuple[int, list[dict[str, Any]]]:
    """Backfill missing external checkpoint anchors for selected workspaces."""
    if not settings.audit_checkpoint_path:
        return 2, [{"status": "error", "reason": "AUDIT_CHECKPOINT_PATH is not configured"}]

    stmt = select(Tenant).where(Tenant.deleted_at == None).order_by(Tenant.slug)
    if tenant_slug:
        stmt = stmt.where(Tenant.slug == tenant_slug)
    tenants = list(session.exec(stmt).all())
    if tenant_slug and not tenants:
        return 2, [{"slug": tenant_slug, "status": "error", "reason": "tenant not found"}]

    service = AuditService()
    results: list[dict[str, Any]] = []
    exit_code = 0

    for tenant in tenants:
        item = service.backfill_missing_anchor(session, tenant_id=tenant.id, dry_run=dry_run)
        item["slug"] = tenant.slug
        if item["status"] == "backfilled":
            session.commit()
            post = service.verify(session, tenant_id=tenant.id)
            item["verified"] = post["valid"] is True and post.get("anchor") == "verified"
            item["verify_reason"] = post["reason"]
            if not item["verified"]:
                exit_code = 1
        elif item["status"] == "failed_verification":
            session.rollback()
            exit_code = 1
        results.append(item)

    return exit_code, results


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="One-time operator repair for missing audit checkpoint anchor files."
    )
    parser.add_argument(
        "--tenant",
        default=None,
        help="Optional tenant slug to repair (default: all active workspaces).",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Verify chains and report what would be backfilled without writing anchors.",
    )
    args = parser.parse_args(list(argv) if argv is not None else None)

    with Session(engine) as session:
        exit_code, results = run_backfill_anchors(
            session, tenant_slug=args.tenant, dry_run=args.dry_run
        )

    print(json.dumps({"dry_run": args.dry_run, "results": results}, indent=2))
    return exit_code


if __name__ == "__main__":
    sys.exit(main())
