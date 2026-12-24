"""Tests for public-internet production hardening controls."""

from __future__ import annotations

import json
from collections.abc import Iterator

import pytest
from fastapi.middleware.cors import CORSMiddleware
from fastapi.testclient import TestClient
from sqlalchemy.engine import Engine
from sqlmodel import SQLModel, create_engine

from app.consents import preflight
from app.core.config import Settings
from app.main import app


@pytest.fixture
def migrated_engine(tmp_path) -> Iterator[Engine]:
    db_path = tmp_path / "hardening.db"
    test_engine = create_engine(f"sqlite:///{db_path}")
    SQLModel.metadata.create_all(test_engine)
    try:
        yield test_engine
    finally:
        test_engine.dispose()


def _configure_marker_secret(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        preflight.settings,
        "withdrawal_marker_hmac_secret",
        "dedicated-marker-secret-at-least-32-bytes",
    )


def _configure_prod(
    monkeypatch: pytest.MonkeyPatch,
    *,
    session_secret: str = "prod-session-secret-at-least-32-bytes-long",
    audit_secret: str = "prod-audit-secret-at-least-32-bytes-long",
    cookie_secure: bool = True,
) -> None:
    monkeypatch.setattr(preflight.settings, "app_env", "production")
    monkeypatch.setattr(preflight.settings, "session_secret", session_secret)
    monkeypatch.setattr(preflight.settings, "audit_hmac_secret", audit_secret)
    monkeypatch.setattr(preflight.settings, "cookie_secure", cookie_secure)
    _configure_marker_secret(monkeypatch)


def test_preflight_rejects_default_session_secret_in_production(
    migrated_engine: Engine,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr(preflight, "engine", migrated_engine)
    _configure_prod(
        monkeypatch,
        session_secret="dev-only-change-me-32-bytes-minimum",
    )

    rc = preflight.main(["--require-migrated", "--require-marker-key"])
    out = capsys.readouterr().out
    report = json.loads(out)

    assert rc == 2
    assert report["status"] == "blocked"
    assert "default_session_secret" in report["production_config"]["errors"]
    assert "dev-only-change-me-32-bytes-minimum" not in out


def test_preflight_rejects_short_session_secret_in_production(
    migrated_engine: Engine,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr(preflight, "engine", migrated_engine)
    _configure_prod(monkeypatch, session_secret="too-short")

    rc = preflight.main(["--require-migrated", "--require-marker-key"])
    out = capsys.readouterr().out
    report = json.loads(out)

    assert rc == 2
    assert report["status"] == "blocked"
    assert "short_session_secret" in report["production_config"]["errors"]
    assert "too-short" not in out


def test_preflight_rejects_default_audit_secret_in_production(
    migrated_engine: Engine,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr(preflight, "engine", migrated_engine)
    _configure_prod(
        monkeypatch,
        audit_secret="dev-only-change-me-32-bytes-minimum",
    )

    rc = preflight.main(["--require-migrated", "--require-marker-key"])
    out = capsys.readouterr().out
    report = json.loads(out)

    assert rc == 2
    assert report["status"] == "blocked"
    assert "default_audit_hmac_secret" in report["production_config"]["errors"]
    assert "dev-only-change-me-32-bytes-minimum" not in out


def test_preflight_rejects_short_audit_secret_in_production(
    migrated_engine: Engine,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr(preflight, "engine", migrated_engine)
    _configure_prod(monkeypatch, audit_secret="tiny")

    rc = preflight.main(["--require-migrated", "--require-marker-key"])
    out = capsys.readouterr().out
    report = json.loads(out)

    assert rc == 2
    assert report["status"] == "blocked"
    assert "short_audit_hmac_secret" in report["production_config"]["errors"]
    assert "tiny" not in out


def test_preflight_rejects_insecure_cookie_in_production(
    migrated_engine: Engine,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr(preflight, "engine", migrated_engine)
    _configure_prod(monkeypatch, cookie_secure=False)

    rc = preflight.main(["--require-migrated", "--require-marker-key"])
    report = json.loads(capsys.readouterr().out)

    assert rc == 2
    assert report["status"] == "blocked"
    assert "insecure_cookie_in_production" in report["production_config"]["errors"]


def test_preflight_allows_defaults_in_development(
    migrated_engine: Engine,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr(preflight, "engine", migrated_engine)
    monkeypatch.setattr(preflight.settings, "app_env", "development")
    monkeypatch.setattr(
        preflight.settings,
        "session_secret",
        "dev-only-change-me-32-bytes-minimum",
    )
    monkeypatch.setattr(
        preflight.settings,
        "audit_hmac_secret",
        "dev-only-change-me-32-bytes-minimum",
    )
    monkeypatch.setattr(preflight.settings, "cookie_secure", False)
    _configure_marker_secret(monkeypatch)

    rc = preflight.main(["--require-migrated", "--require-marker-key"])
    report = json.loads(capsys.readouterr().out)

    assert rc == 0
    assert report["status"] == "pass"


def test_preflight_passes_with_hardened_production_config(
    migrated_engine: Engine,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr(preflight, "engine", migrated_engine)
    _configure_prod(monkeypatch)

    rc = preflight.main(["--require-migrated", "--require-marker-key"])
    report = json.loads(capsys.readouterr().out)

    assert rc == 0
    assert report["status"] == "pass"
    assert report["production_config"]["status"] == "pass"


def test_health_exposes_git_sha(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.api import health as health_module

    monkeypatch.setattr(health_module.settings, "app_git_sha", "abc1234deadbeef")
    response = TestClient(app).get("/health")

    assert response.status_code == 200
    payload = response.json()
    assert payload["git_sha"] == "abc1234deadbeef"


def test_security_headers_present_on_responses() -> None:
    from app.main import create_app

    dev_response = TestClient(create_app(Settings(app_env="development"))).get("/health")
    assert dev_response.headers["x-content-type-options"] == "nosniff"
    assert dev_response.headers["x-frame-options"] == "DENY"
    assert dev_response.headers["referrer-policy"] == "strict-origin-when-cross-origin"
    assert "strict-transport-security" not in dev_response.headers

    prod_response = TestClient(create_app(Settings(app_env="production"))).get("/health")
    assert prod_response.headers["x-content-type-options"] == "nosniff"
    assert prod_response.headers["x-frame-options"] == "DENY"
    assert prod_response.headers["referrer-policy"] == "strict-origin-when-cross-origin"
    assert (
        prod_response.headers["strict-transport-security"] == "max-age=31536000; includeSubDomains"
    )


def test_swagger_disabled_in_production_enabled_in_dev() -> None:
    from app.main import create_app

    dev_client = TestClient(create_app(Settings(app_env="development")))
    for path in ("/docs", "/redoc", "/openapi.json"):
        assert dev_client.get(path).status_code == 200

    prod_client = TestClient(create_app(Settings(app_env="production")))
    for path in ("/docs", "/redoc", "/openapi.json"):
        assert prod_client.get(path).status_code == 404


def test_cors_allow_headers_is_explicit_allowlist() -> None:
    cors = next(m for m in app.user_middleware if m.cls is CORSMiddleware)
    allow_headers = cors.kwargs["allow_headers"]
    assert "*" not in allow_headers
    assert {"Content-Type", "Accept"}.issubset(set(allow_headers))


def test_preflight_rejects_demo_mode_in_production(
    migrated_engine: Engine,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr(preflight, "engine", migrated_engine)
    _configure_prod(monkeypatch)
    monkeypatch.setattr(preflight.settings, "demo_mode", True)

    rc = preflight.main(["--require-migrated", "--require-marker-key"])
    report = json.loads(capsys.readouterr().out)

    assert rc == 2
    assert report["status"] == "blocked"
    assert "demo_mode_in_production" in report["production_config"]["errors"]


def test_preflight_rejects_default_marker_secret_in_production(
    migrated_engine: Engine,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr(preflight, "engine", migrated_engine)
    _configure_prod(monkeypatch)
    monkeypatch.setattr(
        preflight.settings,
        "withdrawal_marker_hmac_secret",
        "dev-only-marker-secret-change-me-32b",
    )

    rc = preflight.main(["--require-migrated", "--require-marker-key"])
    out = capsys.readouterr().out
    report = json.loads(out)

    assert rc == 2
    assert report["status"] == "blocked"
    assert "default_withdrawal_marker_hmac_secret" in report["production_config"]["errors"]
    assert "dev-only-marker-secret-change-me-32b" not in out


def test_create_app_fails_closed_when_demo_mode_in_production() -> None:
    from app.main import create_app

    with pytest.raises(RuntimeError, match="DEMO_MODE"):
        create_app(Settings(app_env="production", demo_mode=True))
