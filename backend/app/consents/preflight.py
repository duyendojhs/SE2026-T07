"""CLI preflight gate for consent withdrawal rollout safety (#177).

Prints a zero-PII aggregate JSON report and exits:
- ``0`` when activation is safe (``status == "pass"``)
- ``2`` when unresolved legacy ambiguity or invalid consent rows block rollout
"""

from __future__ import annotations

import argparse
import json
import sys

from sqlmodel import Session

from app.db import engine
from app.ingestion.retention import check_legacy_withdrawal_rollout


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Check legacy ingestion withdrawal rollout readiness (zero PII)."
    )
    parser.add_argument(
        "--require-migrated",
        action="store_true",
        help="Fail if consents.purged_at or consents.legacy_unreconciled is missing.",
    )
    args = parser.parse_args(argv)
    with Session(engine) as session:
        report = check_legacy_withdrawal_rollout(
            session, require_migrated=args.require_migrated
        )
    print(json.dumps(report, sort_keys=True))
    return 0 if report["status"] == "pass" else 2


if __name__ == "__main__":
    sys.exit(main())
