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

from sqlalchemy import inspect
from sqlmodel import Session

from app.db import engine
from app.ingestion.privacy import check_withdrawal_marker_key_integrity
from app.ingestion.retention import check_legacy_withdrawal_rollout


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
        report = check_legacy_withdrawal_rollout(
            session, require_migrated=args.require_migrated
        )
        inspector = inspect(session.connection())
        tables = set(inspector.get_table_names())
        if "withdrawal_login_markers" in tables:
            marker_cols = {
                col["name"] for col in inspector.get_columns("withdrawal_login_markers")
            }
            missing_cols = sorted(
                {"key_id", "key_fingerprint", "retired_at"} - marker_cols
            )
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
    print(json.dumps(report, sort_keys=True))
    return 0 if report["status"] == "pass" else 2


if __name__ == "__main__":
    sys.exit(main())
