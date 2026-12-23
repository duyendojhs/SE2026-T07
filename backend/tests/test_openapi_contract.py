"""Contract gate keeping backend OpenAPI snapshot and frontend routes aligned."""

from __future__ import annotations

import json
import re
from pathlib import Path

from app.core.config import Settings
from app.main import create_app

REPO_ROOT = Path(__file__).resolve().parents[2]
SNAPSHOT_PATH = REPO_ROOT / "backend" / "openapi.snapshot.json"
FRONTEND_SRC = REPO_ROOT / "frontend" / "src"

_API_ROUTE_RE = re.compile(r"""(/api/v1/(?:\$\{[^}\s]+\}|[A-Za-z0-9_./{}-])+)""")
_PLACEHOLDER_RE = re.compile(r"\$\{[^}]+\}|\{[^}]+\}")
_PARAM_SEGMENT_RE = re.compile(r"\{[^}]+\}")


def _live_schema() -> dict[str, object]:
    return create_app(Settings(app_env="development")).openapi()


def _normalize_template(route: str) -> str:
    return _PLACEHOLDER_RE.sub("{}", route.rstrip("/"))


def _frontend_api_routes() -> set[str]:
    routes: set[str] = {"/health", "/ready"}
    for path in FRONTEND_SRC.rglob("*"):
        if path.suffix not in {".ts", ".tsx"}:
            continue
        text = path.read_text(encoding="utf-8")
        for match in _API_ROUTE_RE.finditer(text):
            raw = match.group(1).split("?", 1)[0].rstrip("`'\",);:")
            routes.add(_normalize_template(raw))
    return routes


def test_openapi_snapshot_is_up_to_date() -> None:
    expected = json.loads(SNAPSHOT_PATH.read_text(encoding="utf-8"))
    live = _live_schema()
    assert live == expected, (
        "OpenAPI schema drifted from backend/openapi.snapshot.json. "
        "Run: python scripts/ci/export_openapi.py --write "
        "and update frontend/src/shared/api/types.ts if contracts changed."
    )


def test_frontend_api_endpoints_exist_in_openapi() -> None:
    schema = _live_schema()
    raw_paths = schema["paths"]
    assert isinstance(raw_paths, dict)
    openapi_patterns = {_normalize_template(p) for p in raw_paths}
    # Guard against accidental empty scans if frontend layout moves.
    fe_routes = _frontend_api_routes()
    assert "/api/v1/me" in fe_routes
    missing = sorted(
        route
        for route in fe_routes
        if route not in openapi_patterns
        and not any(
            _PARAM_SEGMENT_RE.sub("{}", p) == route for p in raw_paths
        )
    )
    assert missing == [], (
        f"Frontend references routes missing from OpenAPI schema: {missing}"
    )
