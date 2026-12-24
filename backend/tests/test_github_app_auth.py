import json
from pathlib import Path

import httpx
import jwt
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient
from sqlmodel import Session, select

from app.auth.oauth import GitHubOAuth, GitHubOAuthError
from app.github.app_auth import GitHubAppAuth
from app.models import Installation


def _rsa_keypair() -> tuple[str, str]:
    private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    private_pem = private_key.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.PKCS8,
        encryption_algorithm=serialization.NoEncryption(),
    ).decode()
    public_pem = (
        private_key.public_key()
        .public_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PublicFormat.SubjectPublicKeyInfo,
        )
        .decode()
    )
    return private_pem, public_pem


def test_app_jwt_and_installation_token() -> None:
    private_pem, public_pem = _rsa_keypair()
    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request.url.path)
        assert request.headers["Authorization"].startswith("Bearer ")
        if request.url.path.endswith("/access_tokens"):
            return httpx.Response(201, json={"token": "installation-token"})
        if request.url.path.endswith("/installation/repositories"):
            return httpx.Response(
                200,
                json={"repositories": [{"id": 1, "full_name": "duyendojhs/SE2026-T07"}]},
            )
        return httpx.Response(200, json={"id": 42, "account": {"login": "duyendojhs"}})

    app_auth = GitHubAppAuth(
        app_id=123,
        private_key=private_pem,
        base_url="https://api.github.com",
        transport=httpx.MockTransport(handler),
    )
    token = app_auth.app_jwt()
    decoded = jwt.decode(token, public_pem, algorithms=["RS256"], options={"verify_aud": False})
    assert decoded["iss"] == "123"

    assert app_auth.installation_token(42) == "installation-token"
    assert app_auth.installation(42)["id"] == 42
    assert app_auth.installation_repositories(42)[0]["id"] == 1
    assert calls[0] == "/app/installations/42/access_tokens"
    app_auth.close()


def test_oauth_authorize_and_exchange() -> None:
    exchanges: list[dict[str, str]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/login/oauth/access_token":
            body = dict(item.split("=", 1) for item in request.content.decode().split("&"))
            exchanges.append(body)
            return httpx.Response(200, json={"access_token": "user-token"})
        if request.url.path == "/user":
            assert request.headers["Authorization"] == "Bearer user-token"
            return httpx.Response(200, json={"id": 1, "login": "alice"})
        return httpx.Response(404)

    oauth = GitHubOAuth(
        client_id="client-id",
        client_secret="client-secret",
        oauth_url="https://github.com/login/oauth",
        api_url="https://api.github.com",
        transport=httpx.MockTransport(handler),
    )

    assert "client_id=client-id" in oauth.authorize_url(state="state")
    token = oauth.exchange_code("code")
    user = oauth.get_user(token)

    assert user["login"] == "alice"
    assert "redirect_uri" not in exchanges[0]
    oauth.exchange_code("code", redirect_uri="https://example.test/callback")
    assert exchanges[1]["redirect_uri"] == "https%3A%2F%2Fexample.test%2Fcallback"


def test_list_user_installations_paginates_and_keeps_token_transient() -> None:
    pages: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.headers["Authorization"] == "Bearer transient-token"
        pages.append(f"{request.url.path}?{request.url.query.decode()}")
        if "page=2" in request.url.query.decode():
            return httpx.Response(
                200,
                json={"total_count": 2, "installations": [{"id": 202, "account": {"login": "b"}}]},
            )
        next_url = "https://api.github.com/user/installations?per_page=100&page=2"
        return httpx.Response(
            200,
            headers={"Link": f'<{next_url}>; rel="next"'},
            json={"total_count": 2, "installations": [{"id": 101, "account": {"login": "a"}}]},
        )

    oauth = GitHubOAuth(
        client_id="client-id",
        client_secret="client-secret",
        oauth_url="https://github.com/login/oauth",
        api_url="https://api.github.com",
        transport=httpx.MockTransport(handler),
    )

    installations = oauth.list_user_installations("transient-token")

    assert [item["id"] for item in installations] == [101, 202]
    assert len(pages) == 2
    assert "transient-token" not in repr(installations)


def test_oauth_timeout_is_reported_as_oauth_error() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("timed out", request=request)

    oauth = GitHubOAuth(
        client_id="client-id",
        client_secret="client-secret",
        oauth_url="https://github.com/login/oauth",
        api_url="https://api.github.com",
        transport=httpx.MockTransport(handler),
    )
    with pytest.raises(GitHubOAuthError):
        oauth.list_user_installations("transient-token")


def test_install_callback_persists_active_and_suspended_installation_fixtures(
    client: TestClient, session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    fixtures_path = Path(__file__).parent / "mocks" / "installations_mock.json"
    payloads = json.loads(fixtures_path.read_text(encoding="utf-8"))
    installations = {item["id"]: item for item in payloads["installations"]}
    calls: list[tuple[str, str]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append((request.method, request.url.path))
        if request.url.path.endswith("/access_tokens"):
            return httpx.Response(201, json={"token": "offline-installation-token"})
        if request.url.path == "/installation/repositories":
            return httpx.Response(200, json={"repositories": payloads["repositories"]})
        installation_id = int(request.url.path.rsplit("/", 1)[-1])
        return httpx.Response(200, json=installations[installation_id])

    private_pem, _ = _rsa_keypair()

    def fixture_app_auth() -> GitHubAppAuth:
        return GitHubAppAuth(
            app_id=123,
            private_key=private_pem,
            base_url="https://api.github.com",
            transport=httpx.MockTransport(handler),
        )

    monkeypatch.setattr("app.api.auth.GitHubAppAuth", fixture_app_auth)

    class FakeOAuth:
        def __init__(self) -> None:
            pass

        def exchange_code(self, code: str, *, redirect_uri: str | None = None) -> str:
            return "fixture-user-token"

        def get_user(self, token: str) -> dict[str, object]:
            return {"id": 42, "login": "fixture-user"}

        def list_user_installations(self, token: str) -> list[dict[str, object]]:
            return [{"id": item_id} for item_id in installations]

    monkeypatch.setattr("app.api.auth.GitHubOAuth", FakeOAuth)

    for installation_id, expected_suspended in ((4201, False), (4202, True)):
        response = client.get(
            "/api/v1/auth/github/install/callback",
            params={"installation_id": installation_id, "code": "fixture-code"},
            follow_redirects=False,
        )
        assert response.status_code in {302, 307}
        installation = session.exec(
            select(Installation).where(Installation.installation_id == installation_id)
        ).one()
        assert installation.suspended is expected_suspended

    assert calls == [
        ("GET", "/app/installations/4201"),
        ("POST", "/app/installations/4201/access_tokens"),
        ("GET", "/installation/repositories"),
        ("GET", "/app/installations/4202"),
        ("POST", "/app/installations/4202/access_tokens"),
        ("GET", "/installation/repositories"),
    ]
