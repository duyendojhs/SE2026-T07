#!/usr/bin/env python3
"""Export or verify the deterministic FastAPI OpenAPI snapshot."""

from __future__ import annotations

import argparse
import difflib
import json
import os
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
BACKEND_DIR = REPO_ROOT / "backend"
SNAPSHOT_PATH = BACKEND_DIR / "openapi.snapshot.json"


def render_openapi() -> str:
    os.environ["APP_ENV"] = "development"
    if str(BACKEND_DIR) not in sys.path:
        sys.path.insert(0, str(BACKEND_DIR))
    from app.core.config import Settings
    from app.main import create_app

    schema = create_app(Settings(app_env="development")).openapi()
    return json.dumps(schema, indent=2, sort_keys=True) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Write or check backend/openapi.snapshot.json."
    )
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--write", action="store_true", help="Update snapshot file.")
    mode.add_argument(
        "--check", action="store_true", help="Fail if live schema differs from snapshot."
    )
    args = parser.parse_args(argv)

    live = render_openapi()
    if args.write:
        SNAPSHOT_PATH.write_text(live, encoding="utf-8", newline="\n")
        print(f"Wrote {SNAPSHOT_PATH.relative_to(REPO_ROOT).as_posix()}")
        return 0

    if not SNAPSHOT_PATH.exists():
        print(
            f"ERROR: {SNAPSHOT_PATH.relative_to(REPO_ROOT).as_posix()} is missing. "
            "Run: python scripts/ci/export_openapi.py --write",
            file=sys.stderr,
        )
        return 1

    expected = SNAPSHOT_PATH.read_text(encoding="utf-8")
    if live == expected:
        print("OpenAPI snapshot is up to date.")
        return 0

    diff = "".join(
        difflib.unified_diff(
            expected.splitlines(keepends=True),
            live.splitlines(keepends=True),
            fromfile="backend/openapi.snapshot.json",
            tofile="live:app.openapi()",
        )
    )
    print(diff, file=sys.stderr)
    print(
        "ERROR: OpenAPI snapshot drift detected. "
        "Run: python scripts/ci/export_openapi.py --write "
        "and update frontend/src/shared/api/types.ts if contracts changed.",
        file=sys.stderr,
    )
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
