import socket
from collections.abc import Generator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.engine import Engine
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, SQLModel, create_engine

from app import models  # noqa: F401  # register tables
from app.core.config import settings
from app.db import get_session
from app.main import app

_TEST_WITHDRAWAL_MARKER_SECRET = "test-only-withdrawal-marker-hmac-secret-32b"


@pytest.fixture(autouse=True)
def configure_test_withdrawal_marker_keys(monkeypatch: pytest.MonkeyPatch) -> None:
    """Inject a disposable test-only marker HMAC key ring without changing config defaults."""
    monkeypatch.setattr(
        settings,
        "withdrawal_marker_hmac_secret",
        _TEST_WITHDRAWAL_MARKER_SECRET,
    )
    monkeypatch.setattr(settings, "withdrawal_marker_key_id", "v1")
    monkeypatch.setattr(settings, "withdrawal_marker_previous_secrets", None)


@pytest.fixture(autouse=True)
def disable_sync_cooldown(monkeypatch: pytest.MonkeyPatch) -> None:
    """Cooldown is opt-in per test so back-to-back sync tests stay deterministic."""
    monkeypatch.setattr(settings, "sync_cooldown_seconds", 0)


@pytest.fixture(autouse=True)
def block_network_sockets(monkeypatch: pytest.MonkeyPatch) -> None:
    """Fail tests that try to open a real network connection."""

    original_connect = socket.socket.connect

    def reject_connection(sock: socket.socket, address: object) -> None:
        if isinstance(address, tuple) and address[0] in {"127.0.0.1", "::1", "localhost"}:
            original_connect(sock, address)
            return
        raise AssertionError("tests must not open external network connections")

    monkeypatch.setattr(socket.socket, "connect", reject_connection)


@pytest.fixture
def engine() -> Generator[Engine, None, None]:
    test_engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    SQLModel.metadata.create_all(test_engine)
    yield test_engine
    SQLModel.metadata.drop_all(test_engine)


@pytest.fixture
def session(engine: Engine) -> Generator[Session, None, None]:
    with Session(engine) as db_session:
        yield db_session


@pytest.fixture
def client(engine: Engine) -> Generator[TestClient, None, None]:
    def override_session() -> Generator[Session, None, None]:
        with Session(engine) as db_session:
            yield db_session

    app.dependency_overrides[get_session] = override_session
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()
