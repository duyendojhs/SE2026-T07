"""Multi-tenant installation ownership and login workspace resolution."""

from __future__ import annotations

from collections.abc import Generator
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import parse_qs, urlparse

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session, func, select

from app.audit.service import AuditService
from app.auth.oauth import GitHubOAuthError
from app.auth.service import resolve_login_workspace
from app.auth.session import decode_session_token
from app.consents.service import (
    SCOPE_AI_SIGNAL,
    SCOPE_CONTRIBUTION_MAP,
    SCOPE_INGESTION,
    grant_consent,
    withdraw_consent,
)
from app.core.config import settings
from app.ingestion.retention import purge_member_personal_data
from app.models import AuditLog, Consent, Installation, Member, Repository, Tenant

SESSION_COOKIE = "gpc_session"


def _redirect_state(response: Any) -> str:
    params = parse_qs(urlparse(response.headers["location"]).query)
    values = params.get("state")
    assert values and values[0]
    return values[0]


@dataclass
class Harness:
    client: TestClient
    session: Session
    codes: dict[str, tuple[dict[str, Any], list[dict[str, Any]]]] = field(default_factory=dict)
    installations: dict[int, dict[str, Any]] = field(default_factory=dict)
    repos: dict[int, list[dict[str, Any]]] = field(default_factory=dict)

    def add_installation(self, installation_id: int, account_login: str) -> None:
        self.installations[installation_id] = {
            "id": installation_id,
            "account": {"login": account_login},
            "suspended_at": None,
        }
        self.repos[installation_id] = [
            {
                "id": installation_id * 10,
                "full_name": f"{account_login}/repo-{installation_id}",
                "default_branch": "main",
                "private": False,
            }
        ]

    def add_code(
        self,
        code: str,
        *,
        user_id: int,
        login: str,
        listed_installation_ids: list[int],
    ) -> None:
        self.codes[code] = (
            {"id": user_id, "login": login},
            [{"id": item_id} for item_id in listed_installation_ids],
        )

    def install(self, code: str, installation_id: int, *, state: bool = True) -> Any:
        self.client.cookies.clear()
        state_value: str | None = None
        if state:
            start = self.client.get("/api/v1/auth/github/install", follow_redirects=False)
            assert start.status_code in {302, 307}
            assert self.client.cookies.get(settings.oauth_state_cookie_name)
            state_value = _redirect_state(start)
        params: dict[str, Any] = {"installation_id": installation_id, "code": code}
        if state_value is not None:
            params["state"] = state_value
        response = self.client.get(
            "/api/v1/auth/github/install/callback",
            params=params,
            follow_redirects=False,
        )
        self.session.expire_all()
        return response

    def login(self, code: str) -> Any:
        self.client.cookies.clear()
        start = self.client.get("/api/v1/auth/github/login", follow_redirects=False)
        assert start.status_code in {302, 307}
        assert self.client.cookies.get(settings.oauth_state_cookie_name)
        state_value = _redirect_state(start)
        response = self.client.get(
            "/api/v1/auth/github/callback",
            params={"code": code, "state": state_value},
            follow_redirects=False,
        )
        self.session.expire_all()
        return response

    def session_token(self) -> str | None:
        return self.client.cookies.get(SESSION_COOKIE)

    def use_session(self, token: str) -> None:
        self.client.cookies.clear()
        self.client.cookies.set(SESSION_COOKIE, token)


@pytest.fixture
def harness(
    client: TestClient, session: Session, monkeypatch: pytest.MonkeyPatch
) -> Generator[Harness, None, None]:
    harness = Harness(client=client, session=session)
    monkeypatch.setattr(settings, "github_app_slug", "se2026-t07-coach")

    class FakeOAuth:
        configured = True

        def __init__(self, *args: Any, **kwargs: Any) -> None:
            pass

        def authorize_url(self, *, state: str) -> str:
            return f"https://github.com/login/oauth/authorize?state={state}"

        def exchange_code(self, code: str, *, redirect_uri: str | None = None) -> str:
            if code not in harness.codes:
                raise GitHubOAuthError("bad code")
            return code

        def get_user(self, token: str) -> dict[str, Any]:
            return harness.codes[token][0]

        def list_user_installations(self, token: str) -> list[dict[str, Any]]:
            return harness.codes[token][1]

    class FakeAppAuth:
        configured = True

        def __init__(self, *args: Any, **kwargs: Any) -> None:
            pass

        def installation(self, installation_id: int) -> dict[str, Any]:
            return harness.installations[installation_id]

        def installation_repositories(self, installation_id: int) -> list[dict[str, Any]]:
            return harness.repos[installation_id]

        def close(self) -> None:
            pass

    monkeypatch.setattr("app.api.auth.GitHubOAuth", FakeOAuth)
    monkeypatch.setattr("app.api.auth.GitHubAppAuth", FakeAppAuth)
    yield harness


def _tenant(session: Session, slug: str) -> Tenant:
    tenant = session.exec(select(Tenant).where(Tenant.slug == slug)).first()
    assert tenant is not None
    return tenant


def _member(session: Session, tenant: Tenant, login: str) -> Member | None:
    return session.exec(
        select(Member).where(Member.tenant_id == tenant.id, Member.login == login)
    ).first()


def test_stranger_cannot_see_workspace_and_gets_not_authorized(harness: Harness) -> None:
    harness.add_installation(5001, "acme")
    harness.add_code("alice-install", user_id=1, login="alice", listed_installation_ids=[5001])
    installed = harness.install("alice-install", 5001)
    assert installed.status_code in {302, 307}
    assert installed.headers["location"].endswith("/?installed=1")
    alice_token = harness.session_token()
    assert alice_token is not None
    alice_session = decode_session_token(alice_token)
    assert alice_session.tenant_slug == "acme-5001"
    assert alice_session.role == "owner"

    # Stranger B has no usable installation and is redirected to not-authorized.
    harness.add_code("bob-login", user_id=2, login="bob", listed_installation_ids=[])
    stranger = harness.login("bob-login")
    assert stranger.status_code in {302, 307}
    assert stranger.headers["location"].endswith("/not-authorized")
    bob_token = harness.session_token()
    assert bob_token is not None
    bob_session = decode_session_token(bob_token)
    assert bob_session.tenant_slug is None
    assert bob_session.role == "none"

    me = harness.client.get("/api/v1/me")
    assert me.status_code == 200
    assert me.json()["authorized"] is False
    assert me.json()["tenant_slug"] is None

    denied = harness.client.get("/api/v1/tenants/acme-5001/repos")
    assert denied.status_code == 403
    assert harness.session.exec(select(func.count()).select_from(Tenant)).one() == 1

    # The installation owner still sees their repositories.
    harness.use_session(alice_token)
    allowed = harness.client.get("/api/v1/tenants/acme-5001/repos")
    assert allowed.status_code == 200
    assert [repo["full_name"] for repo in allowed.json()] == ["acme/repo-5001"]
    me = harness.client.get("/api/v1/me")
    assert me.json()["authorized"] is True
    assert me.json()["role"] == "owner"


def test_forged_installation_id_is_rejected_and_audited(harness: Harness) -> None:
    harness.add_installation(5001, "acme")
    harness.add_code("alice-install", user_id=1, login="alice", listed_installation_ids=[5001])
    assert harness.install("alice-install", 5001).status_code in {302, 307}
    acme = _tenant(harness.session, "acme-5001")
    audit_before = harness.session.exec(select(func.count()).select_from(AuditLog)).one()

    # Mallory lists only a different installation but targets acme's 5001.
    harness.add_installation(6001, "mallory")
    harness.add_code("mallory-install", user_id=99, login="mallory", listed_installation_ids=[6001])
    forged = harness.install("mallory-install", 5001)
    assert forged.status_code == 403
    mallory_token = harness.session_token()
    assert mallory_token is not None
    mallory_session = decode_session_token(mallory_token)
    assert mallory_session.tenant_slug is None
    assert mallory_session.role == "none"

    assert harness.session.exec(select(func.count()).select_from(Tenant)).one() == 1
    installation = harness.session.exec(
        select(Installation).where(Installation.installation_id == 5001)
    ).one()
    assert installation.tenant_id == acme.id
    alice = _member(harness.session, acme, "alice")
    assert alice is not None and alice.role == "owner"
    assert harness.session.exec(select(func.count()).select_from(Repository)).one() == 1
    assert harness.session.exec(select(func.count()).select_from(Member)).one() == 1

    # The denial is appended to the known tenant's audit chain.
    entries = harness.session.exec(select(AuditLog).where(AuditLog.tenant_id == acme.id)).all()
    denied = [entry for entry in entries if entry.action == "installation.denied"]
    assert len(denied) == 1
    assert denied[0].resource == "installation:5001"
    assert denied[0].actor_hash == AuditService().actor_hash("github:99")
    assert AuditService().verify(harness.session, tenant_id=acme.id)["valid"] is True

    # An installation id with no local row is rejected without any audit row or tenant.
    harness.add_code("nobody-install", user_id=100, login="nobody", listed_installation_ids=[])
    before_unknown = harness.session.exec(select(func.count()).select_from(AuditLog)).one()
    unknown = harness.install("nobody-install", 777777)
    assert unknown.status_code == 403
    harness.session.expire_all()
    assert harness.session.exec(select(func.count()).select_from(Tenant)).one() == 1
    assert harness.session.exec(select(func.count()).select_from(Installation)).one() == 1
    assert harness.session.exec(select(func.count()).select_from(AuditLog)).one() == before_unknown
    assert before_unknown == audit_before + 1  # installation.denied on the existing tenant


def test_two_installations_are_isolated_tenants_and_members_join_as_member(
    harness: Harness,
) -> None:
    harness.add_installation(6001, "acme")
    harness.add_installation(6002, "beta")
    harness.add_code("alice-install", user_id=1, login="alice", listed_installation_ids=[6001])
    harness.add_code("bob-install", user_id=2, login="bob", listed_installation_ids=[6002])
    assert harness.install("alice-install", 6001).status_code in {302, 307}
    alice_token = harness.session_token()
    assert alice_token is not None
    assert harness.install("bob-install", 6002).status_code in {302, 307}
    bob_token = harness.session_token()
    assert bob_token is not None

    acme = _tenant(harness.session, "acme-6001")
    beta = _tenant(harness.session, "beta-6002")
    assert acme.id != beta.id
    alice = _member(harness.session, acme, "alice")
    bob = _member(harness.session, beta, "bob")
    assert alice is not None and alice.role == "owner"
    assert bob is not None and bob.role == "owner"

    harness.use_session(alice_token)
    assert harness.client.get("/api/v1/tenants/acme-6001/repos").status_code == 200
    assert harness.client.get("/api/v1/tenants/beta-6002/repos").status_code == 403
    harness.use_session(bob_token)
    assert harness.client.get("/api/v1/tenants/beta-6002/repos").status_code == 200
    assert harness.client.get("/api/v1/tenants/acme-6001/repos").status_code == 403

    # Charlie's GitHub installations include acme; login joins as member.
    harness.add_code("charlie-login", user_id=3, login="charlie", listed_installation_ids=[6001])
    charlie_login = harness.login("charlie-login")
    assert charlie_login.status_code in {302, 307}
    assert charlie_login.headers["location"].endswith("/?connected=1")
    charlie_token = harness.session_token()
    assert charlie_token is not None
    charlie_session = decode_session_token(charlie_token)
    assert charlie_session.tenant_slug == "acme-6001"
    assert charlie_session.role == "member"
    assert harness.client.get("/api/v1/tenants/acme-6001/repos").status_code == 200
    assert harness.client.get("/api/v1/tenants/beta-6002/repos").status_code == 403
    charlie = _member(harness.session, acme, "charlie")
    assert charlie is not None and charlie.role == "member"
    assert harness.session.exec(select(func.count()).select_from(Tenant)).one() == 2

    # Re-installing an existing installation cannot move it or its owner role.
    harness.add_code("mallory-install", user_id=9, login="mallory", listed_installation_ids=[6001])
    reinstall = harness.install("mallory-install", 6001)
    assert reinstall.status_code in {302, 307}
    installation = harness.session.exec(
        select(Installation).where(Installation.installation_id == 6001)
    ).one()
    assert installation.tenant_id == acme.id
    mallory = _member(harness.session, acme, "mallory")
    assert mallory is not None and mallory.role == "member"
    owner = _member(harness.session, acme, "alice")
    assert owner is not None and owner.role == "owner"
    assert harness.session.exec(select(func.count()).select_from(Tenant)).one() == 2
    assert harness.session.exec(select(func.count()).select_from(Installation)).one() == 2
    assert AuditService().verify(harness.session, tenant_id=acme.id)["valid"] is True

    # Suspended installations do not resolve on login.
    beta_installation = harness.session.exec(
        select(Installation).where(Installation.installation_id == 6002)
    ).one()
    beta_installation.suspended = True
    harness.session.add(beta_installation)
    harness.session.commit()
    harness.add_code("bob-login", user_id=2, login="bob", listed_installation_ids=[6002])
    suspended = harness.login("bob-login")
    assert suspended.status_code in {302, 307}
    assert suspended.headers["location"].endswith("/not-authorized")


def test_profile_refresh_preserves_withdrawn_identity_and_scopes_to_tenant(
    harness: Harness,
) -> None:
    harness.add_installation(7001, "alpha")
    harness.add_installation(7002, "beta")
    harness.add_code("a-install", user_id=11, login="alice", listed_installation_ids=[7001])
    harness.add_code("b-install", user_id=11, login="alice", listed_installation_ids=[7002])
    assert harness.install("a-install", 7001).status_code in {302, 307}
    assert harness.install("b-install", 7002).status_code in {302, 307}

    alpha = _tenant(harness.session, "alpha-7001")
    beta = _tenant(harness.session, "beta-7002")
    alice_alpha = _member(harness.session, alpha, "alice")
    alice_beta = _member(harness.session, beta, "alice")
    assert alice_alpha is not None and alice_beta is not None

    # No consent history yet: profile refresh updates normally.
    res = resolve_login_workspace(
        harness.session,
        user={"id": 11, "login": "alice-renamed", "name": "Alice New"},
        installation_ids=[7001],
    )
    assert res is not None
    harness.session.commit()
    harness.session.refresh(alice_alpha)
    assert alice_alpha.login == "alice-renamed"
    assert alice_alpha.display_name == "Alice New"

    # Withdraw only contribution_map and ai_signal: profile refresh still updates.
    for scope in (SCOPE_CONTRIBUTION_MAP, SCOPE_AI_SIGNAL):
        grant_consent(harness.session, alpha.id, alice_alpha.id, scope)
        withdraw_consent(harness.session, alpha.id, alice_alpha.id, scope)
    harness.session.commit()
    assert (
        resolve_login_workspace(
            harness.session,
            user={"id": 11, "login": "alice", "name": "Alice Kept"},
            installation_ids=[7001],
        )
        is not None
    )
    harness.session.commit()
    harness.session.refresh(alice_alpha)
    assert alice_alpha.login == "alice"
    assert alice_alpha.display_name == "Alice Kept"

    # Withdraw ingestion (WITHDRAWN_PENDING_PURGE, before purge runs): must block refresh.
    grant_consent(harness.session, alpha.id, alice_alpha.id, SCOPE_INGESTION)
    withdraw_consent(harness.session, alpha.id, alice_alpha.id, SCOPE_INGESTION)
    harness.session.commit()
    assert (
        resolve_login_workspace(
            harness.session,
            user={"id": 11, "login": "alice-renamed-pending", "name": "Pending Name"},
            installation_ids=[7001],
        )
        is not None
    )
    harness.session.commit()
    harness.session.refresh(alice_alpha)
    assert alice_alpha.login == "alice"
    assert alice_alpha.display_name == "Alice Kept"

    # Now purge in tenant alpha only (WITHDRAWN_PURGED).
    purge_member_personal_data(harness.session, tenant_id=alpha.id, member_id=alice_alpha.id)
    harness.session.expire_all()
    purged_alpha = harness.session.get(Member, alice_alpha.id)
    assert purged_alpha is not None
    withdrawn_login = purged_alpha.login
    assert withdrawn_login.startswith("withdrawn-")
    assert purged_alpha.display_name is None
    assert purged_alpha.active is False

    # Repeated login refresh and installation refresh must NOT restore identity.
    for _ in range(2):
        login_res = resolve_login_workspace(
            harness.session,
            user={"id": 11, "login": "alice", "name": "Synthetic Alice"},
            installation_ids=[7001],
        )
        assert login_res is not None
        assert login_res[1].role == "owner"
        harness.session.commit()
    harness.add_code("a-reinstall", user_id=11, login="alice", listed_installation_ids=[7001])
    assert harness.install("a-reinstall", 7001).status_code in {302, 307}
    harness.session.expire_all()
    after_refresh = harness.session.get(Member, alice_alpha.id)
    assert after_refresh is not None
    assert after_refresh.login == withdrawn_login
    assert after_refresh.display_name is None
    assert after_refresh.active is False
    assert after_refresh.role == "owner"

    # Same GitHub account in tenant beta is unaffected.
    assert (
        resolve_login_workspace(
            harness.session,
            user={"id": 11, "login": "alice-beta", "name": "Alice Beta"},
            installation_ids=[7002],
        )
        is not None
    )
    harness.session.commit()
    harness.session.refresh(alice_beta)
    assert alice_beta.login == "alice-beta"
    assert alice_beta.display_name == "Alice Beta"

    # Explicit ingestion re-grant allows profile refresh again without auto-reactivation.
    grant_consent(harness.session, alpha.id, alice_alpha.id, SCOPE_INGESTION)
    harness.session.commit()
    relogin = resolve_login_workspace(
        harness.session,
        user={"id": 11, "login": "alice", "name": "Alice Returned"},
        installation_ids=[7001],
    )
    assert relogin is not None
    harness.session.commit()
    harness.session.refresh(alice_alpha)
    assert alice_alpha.login == "alice"
    assert alice_alpha.display_name == "Alice Returned"
    assert alice_alpha.active is False


def test_inactive_member_without_withdrawal_still_refreshes_profile(
    harness: Harness,
) -> None:
    harness.add_installation(7003, "gamma")
    harness.add_code("g-install", user_id=12, login="carol", listed_installation_ids=[7003])
    assert harness.install("g-install", 7003).status_code in {302, 307}
    gamma = _tenant(harness.session, "gamma-7003")
    carol = _member(harness.session, gamma, "carol")
    assert carol is not None
    carol.active = False
    harness.session.add(carol)
    harness.session.commit()

    assert (
        resolve_login_workspace(
            harness.session,
            user={"id": 12, "login": "carol-new", "name": "Carol Updated"},
            installation_ids=[7003],
        )
        is not None
    )
    harness.session.commit()
    harness.session.refresh(carol)
    assert carol.login == "carol-new"
    assert carol.display_name == "Carol Updated"
    assert carol.active is False


def test_oauth_callback_with_installation_id_provisions_empty_db(
    harness: Harness,
) -> None:
    harness.add_installation(8101, "newteam")
    harness.add_code(
        "first-install",
        user_id=21,
        login="alice",
        listed_installation_ids=[8101],
    )
    harness.client.cookies.clear()
    start = harness.client.get("/api/v1/auth/github/login", follow_redirects=False)
    assert start.status_code in {302, 307}
    assert harness.client.cookies.get(settings.oauth_state_cookie_name)
    state_value = _redirect_state(start)

    response = harness.client.get(
        "/api/v1/auth/github/callback",
        params={
            "code": "first-install",
            "state": state_value,
            "installation_id": 8101,
            "setup_action": "install",
        },
        follow_redirects=False,
    )
    harness.session.expire_all()
    assert response.status_code in {302, 307}
    assert response.headers["location"].endswith("/?installed=1")

    token = harness.session_token()
    assert token is not None
    session_data = decode_session_token(token)
    assert session_data.tenant_slug == "newteam-8101"
    assert session_data.role == "owner"

    tenant = _tenant(harness.session, "newteam-8101")
    owner = _member(harness.session, tenant, "alice")
    assert owner is not None and owner.role == "owner"
    repos = harness.session.exec(select(Repository).where(Repository.tenant_id == tenant.id)).all()
    assert [repo.full_name for repo in repos] == ["newteam/repo-8101"]
    audit = harness.session.exec(
        select(AuditLog).where(
            AuditLog.tenant_id == tenant.id,
            AuditLog.action == "installation.connected",
        )
    ).first()
    assert audit is not None
    assert harness.client.cookies.get(settings.oauth_state_cookie_name) in {None, ""}


def test_oauth_callback_rejects_unauthorized_installation_id(
    harness: Harness,
) -> None:
    harness.add_installation(8102, "victim")
    harness.add_code(
        "attacker-install",
        user_id=22,
        login="mallory",
        listed_installation_ids=[],
    )
    harness.client.cookies.clear()
    start = harness.client.get("/api/v1/auth/github/login", follow_redirects=False)
    assert start.status_code in {302, 307}
    assert harness.client.cookies.get(settings.oauth_state_cookie_name)
    state_value = _redirect_state(start)

    response = harness.client.get(
        "/api/v1/auth/github/callback",
        params={
            "code": "attacker-install",
            "state": state_value,
            "installation_id": 8102,
            "setup_action": "install",
        },
        follow_redirects=False,
    )
    harness.session.expire_all()
    assert response.status_code == 403
    assert harness.session.exec(select(func.count()).select_from(Tenant)).one() == 0
    assert harness.session.exec(select(func.count()).select_from(Member)).one() == 0
    token = harness.session_token()
    assert token is not None
    session_data = decode_session_token(token)
    assert session_data.tenant_slug is None
    assert session_data.role == "none"
    assert harness.client.cookies.get(settings.oauth_state_cookie_name) in {None, ""}


def test_oauth_callback_with_installation_id_respects_withdrawal_and_regrant(
    harness: Harness,
) -> None:
    for installation_id, slug in ((7101, "alpha"), (7102, "beta")):
        harness.add_installation(installation_id, slug)
        harness.add_code(
            f"install-{slug}",
            user_id=31,
            login="alice",
            listed_installation_ids=[installation_id],
        )
        assert harness.install(f"install-{slug}", installation_id).status_code in {
            302,
            307,
        }

    session = harness.session
    alpha = _tenant(session, "alpha-7101")
    beta = _tenant(session, "beta-7102")
    alpha_member = _member(session, alpha, "alice")
    beta_member = _member(session, beta, "alice")
    assert alpha_member is not None and beta_member is not None

    alpha_member_id = alpha_member.id
    beta_member_id = beta_member.id
    grant_consent(session, alpha.id, alpha_member_id, SCOPE_INGESTION)
    withdraw_consent(session, alpha.id, alpha_member_id, SCOPE_INGESTION)
    session.commit()

    for phase in ("pending", "purged", "granted"):
        if phase == "purged":
            purge_member_personal_data(session, tenant_id=alpha.id, member_id=alpha_member_id)
            session.commit()
        elif phase == "granted":
            grant_consent(session, alpha.id, alpha_member_id, SCOPE_INGESTION)
            session.commit()

        session.expire_all()
        before_member = session.get(Member, alpha_member_id)
        assert before_member is not None
        before = (
            before_member.login,
            before_member.display_name,
            before_member.active,
            before_member.role,
        )
        if phase == "purged":
            assert before[0].startswith("withdrawn-")

        harness.add_code(
            f"cb-{phase}",
            user_id=31,
            login="alice-new",
            listed_installation_ids=[7101],
        )
        harness.client.cookies.clear()
        start = harness.client.get("/api/v1/auth/github/login", follow_redirects=False)
        assert start.status_code in {302, 307}
        assert harness.client.cookies.get(settings.oauth_state_cookie_name)
        state_value = _redirect_state(start)

        response = harness.client.get(
            "/api/v1/auth/github/callback",
            params={
                "state": state_value,
                "code": f"cb-{phase}",
                "installation_id": 7101,
                "setup_action": "install",
            },
            follow_redirects=False,
        )
        assert response.status_code in {302, 307}

        session.expire_all()
        after_member = session.get(Member, alpha_member_id)
        other_member = session.get(Member, beta_member_id)
        assert after_member is not None and other_member is not None
        assert other_member.login == "alice"

        token = harness.session_token()
        assert token is not None
        session_data = decode_session_token(token)
        assert session_data.tenant_slug == "alpha-7101"
        assert session_data.role == after_member.role
        assert session_data.login == after_member.login

        if phase != "granted":
            assert (
                after_member.login,
                after_member.display_name,
                after_member.active,
                after_member.role,
            ) == before
            consents = session.exec(
                select(Consent).where(
                    Consent.tenant_id == alpha.id,
                    Consent.member_id == alpha_member_id,
                )
            ).all()
            assert consents and all(c.withdrawn_at is not None for c in consents)
        else:
            assert after_member.login == "alice-new"
            assert after_member.active is False
            active_consents = session.exec(
                select(Consent).where(
                    Consent.tenant_id == alpha.id,
                    Consent.member_id == alpha_member_id,
                    Consent.scope_item == SCOPE_INGESTION,
                    Consent.withdrawn_at == None,
                )
            ).all()
            assert len(active_consents) == 1
