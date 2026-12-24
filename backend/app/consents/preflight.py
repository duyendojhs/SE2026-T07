"""CLI preflight gate for consent withdrawal rollout safety (#177).

Prints a zero-PII aggregate JSON report and exits:
- ``0`` when activation is safe (``status == "pass"``)
- ``2`` when unresolved legacy ambiguity, invalid consent rows, or invalid
  withdrawal marker key configuration block rollout
"""

from __future__ import annotations

import argparse
import json
import sys
from typing import Any

from sqlalchemy import inspect
from sqlmodel import Session

from app.core.config import (
    INSECURE_DEV_MARKER_SECRET,
    INSECURE_DEV_SECRET,
    MIN_PROD_SECRET_LENGTH,
    Settings,
    settings,
)
from app.db import engine
from app.ingestion.privacy import check_withdrawal_marker_key_integrity
from app.ingestion.retention import check_legacy_withdrawal_rollout


def check_production_config(app_settings: Settings) -> dict[str, Any]:
    """Fail closed if production runs with default/short secrets or insecure cookies."""
    if not app_settings.is_production:
        return {"status": "pass", "errors": []}
    errors: list[str] = []
    for field_name, secret_value in (
        ("session_secret", app_settings.session_secret),
        ("audit_hmac_secret", app_settings.audit_hmac_secret),
    ):
        trimmed = secret_value.strip()
        if trimmed == INSECURE_DEV_SECRET:
            errors.append(f"default_{field_name}")
        elif len(trimmed) < MIN_PROD_SECRET_LENGTH:
            errors.append(f"short_{field_name}")
    if (app_settings.withdrawal_marker_hmac_secret or "").strip() == INSECURE_DEV_MARKER_SECRET:
        errors.append("default_withdrawal_marker_hmac_secret")
    if not app_settings.cookie_secure:
        errors.append("insecure_cookie_in_production")
    if app_settings.demo_mode:
        errors.append("demo_mode_in_production")
    return {"status": "blocked" if errors else "pass", "errors": errors}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Check legacy ingestion withdrawal rollout readiness (zero PII)."
    )
    parser.add_argument(
        "--require-migrated",
        action="store_true",
        help=(
            "Fail if consents.purged_at, consents.legacy_unreconciled, or "
            "withdrawal_login_markers is missing."
        ),
    )
    parser.add_argument(
        "--require-marker-key",
        action="store_true",
        help=(
            "Fail if WITHDRAWAL_MARKER_HMAC_SECRET is missing or invalid even "
            "when withdrawal_login_markers is empty."
        ),
    )
    args = parser.parse_args(argv)
    with Session(engine) as session:
        report = check_legacy_withdrawal_rollout(session, require_migrated=args.require_migrated)
        inspector = inspect(session.connection())
        tables = set(inspector.get_table_names())
        if "withdrawal_login_markers" in tables:
            marker_cols = {col["name"] for col in inspector.get_columns("withdrawal_login_markers")}
            missing_cols = sorted({"key_id", "key_fingerprint", "retired_at"} - marker_cols)
            if missing_cols:
                report["withdrawal_markers"] = {
                    "status": "blocked",
                    "reason": "incompatible_schema",
                    "missing_columns": missing_cols,
                }
                report["status"] = "blocked"
            else:
                marker_report = check_withdrawal_marker_key_integrity(
                    session, require_active_key=args.require_marker_key
                )
                report["withdrawal_markers"] = marker_report
                if marker_report["status"] != "pass":
                    report["status"] = "blocked"
        elif args.require_migrated:
            report["withdrawal_markers"] = {
                "status": "blocked",
                "reason": "missing_table",
            }
            report["status"] = "blocked"
    prod_report = check_production_config(settings)
    report["production_config"] = prod_report
    if prod_report["status"] != "pass":
        report["status"] = "blocked"
    print(json.dumps(report, sort_keys=True))
    return 0 if report["status"] == "pass" else 2


if __name__ == "__main__":
    sys.exit(main())
