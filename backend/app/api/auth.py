"""GitHub OAuth, App installation callback, and current-user endpoint."""

from __future__ import annotations

import logging
from typing import Any

from fastapi import APIRouter, HTTPException, Query, Request, Response, status
from fastapi.responses import JSONResponse, RedirectResponse
from sqlmodel import select

from app.api.deps import DbSession
from app.audit.service import AuditService
from app.auth.dependencies import require_session
from app.auth.oauth import GitHubOAuth, GitHubOAuthError, GitHubOAuthNotConfigured
from app.auth.service import (
    provision_installation_tenant,
    resolve_login_workspace,
)
from app.auth.session import (
    SessionData,
    SessionError,
    clear_oauth_state_cookie,
    clear_session_cookie,
    create_oauth_state,
    create_session_token,
    generate_oauth_csrf_nonce,
    oauth_state_cookie_matches,
    set_oauth_state_cookie,
    set_session_cookie,
    validate_oauth_state,
)
from app.core.config import settings
from app.demo.seed import seed_demo_workspace
from app.github.app_auth import GitHubAPIError, GitHubAppAuth, GitHubAppNotConfigured
from app.models import Installation, Member, Tenant

router = APIRouter(prefix="/api/v1", tags=["auth"])
logger = logging.getLogger(__name__)


def _tenantless_session(user: dict[str, Any]) -> SessionData:
    return SessionData(
        github_id=int(user["id"]),
        login=str(user["login"]),
        tenant_slug=None,
        role="none",
    )


def _redacted_actor(user: dict[str, Any]) -> str:
    return f"github:{int(user['id'])}"


@router.get("/auth/github/login")
def github_login() -> RedirectResponse:
    oauth = GitHubOAuth()
    if not oauth.configured:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="GitHub OAuth is not configured",
        )
    csrf_nonce = generate_oauth_csrf_nonce()
    state = create_oauth_state(csrf_nonce)
    response = RedirectResponse(oauth.authorize_url(state=state))
    set_oauth_state_cookie(response, csrf_nonce)
    return response


def _complete_installation_callback(
    session: DbSession,
    *,
    user: dict[str, Any],
    installations: list[dict[str, Any]],
    installation_id: int,
    clear_state: bool,
) -> Response:
    owned_ids = {int(item["id"]) for item in installations if item.get("id") is not None}
    if installation_id not in owned_ids:
        existing = session.exec(
            select(Installation).where(Installation.installation_id == installation_id)
        ).first()
        if existing is not None:
            AuditService().append(
                session,
                tenant_id=existing.tenant_id,
                actor_id=_redacted_actor(user),
                action="installation.denied",
                resource=f"installation:{installation_id}",
                request_payload={"installation_id": installation_id},
            )
            session.commit()
        else:
            logger.warning(
                "installation callback denied for unlisted installation_id=%s actor_hash=%s",
                installation_id,
                AuditService().actor_hash(_redacted_actor(user)),
            )
        denied = JSONResponse(
            status_code=status.HTTP_403_FORBIDDEN,
            content={"detail": "installation is not authorized for this user"},
        )
        if clear_state:
            clear_oauth_state_cookie(denied)
        set_session_cookie(denied, create_session_token(_tenantless_session(user)))
        return denied

    app_auth = GitHubAppAuth()
    try:
        if not app_auth.configured:
            raise GitHubAppNotConfigured
        installation_payload = app_auth.installation(installation_id)
        repositories = app_auth.installation_repositories(installation_id)
    except GitHubAppNotConfigured as exc:
        raise HTTPException(status_code=503, detail="GitHub App is not configured") from exc
    except GitHubAPIError as exc:
        raise HTTPException(status_code=502, detail="GitHub App installation failed") from exc
    finally:
        app_auth.close()

    account = installation_payload.get("account") or {}
    account_login = str(account.get("login") or user["login"])
    try:
        tenant, _installation, member = provision_installation_tenant(
            session,
            installation_id=installation_id,
            account_login=account_login,
            suspended=bool(installation_payload.get("suspended_at")),
            installer_user=user,
            repositories=repositories,
        )
    except LookupError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    AuditService().append(
        session,
        tenant_id=tenant.id,
        actor_id=_redacted_actor(user),
        action="installation.connected",
        resource=f"installation:{installation_id}",
        request_payload={
            "installation_id": installation_id,
            "repositories": len(repositories),
        },
    )
    session.commit()
    response = RedirectResponse(f"{settings.frontend_url}/?installed=1")
    if clear_state:
        clear_oauth_state_cookie(response)
    set_session_cookie(
        response,
        create_session_token(
            SessionData(
                github_id=member.github_id,
                login=member.login,
                tenant_slug=tenant.slug,
                role=member.role,
            )
        ),
    )
    return response


@router.get("/auth/github/callback")
def github_callback(
    session: DbSession,
    request: Request,
    code: str = Query(...),
    state: str = Query(...),
    installation_id: int | None = Query(default=None),
) -> Response:
    try:
        expected_nonce = validate_oauth_state(state)
    except SessionError as exc:
        raise HTTPException(status_code=400, detail="invalid OAuth state") from exc
    cookie_nonce = request.cookies.get(settings.oauth_state_cookie_name)
    if not oauth_state_cookie_matches(cookie_nonce, expected_nonce):
        raise HTTPException(status_code=400, detail="OAuth state cookie mismatch")
    oauth = GitHubOAuth()
    try:
        token = oauth.exchange_code(code, redirect_uri=settings.github_oauth_redirect_uri)
        user = oauth.get_user(token)
        installations = oauth.list_user_installations(token)
    except GitHubOAuthNotConfigured as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except GitHubOAuthError as exc:
        raise HTTPException(status_code=502, detail="GitHub OAuth failed") from exc

    if installation_id is not None:
        return _complete_installation_callback(
            session,
            user=user,
            installations=installations,
            installation_id=installation_id,
            clear_state=True,
        )

    installation_ids = [int(item["id"]) for item in installations if item.get("id") is not None]
    workspace = resolve_login_workspace(session, user=user, installation_ids=installation_ids)
    if workspace is None:
        data = _tenantless_session(user)
        response = RedirectResponse(f"{settings.frontend_url}/not-authorized")
    else:
        tenant, member = workspace
        session.commit()
        data = SessionData(
            github_id=member.github_id,
            login=member.login,
            tenant_slug=tenant.slug,
            role=member.role,
        )
        response = RedirectResponse(f"{settings.frontend_url}/?connected=1")
    clear_oauth_state_cookie(response)
    set_session_cookie(response, create_session_token(data))
    return response


@router.get("/auth/github/install")
def github_install() -> RedirectResponse:
    if not settings.github_app_slug:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="GitHub App slug is not configured",
        )
    csrf_nonce = generate_oauth_csrf_nonce()
    state = create_oauth_state(csrf_nonce)
    response = RedirectResponse(
        f"https://github.com/apps/{settings.github_app_slug}/installations/new?state={state}"
    )
    set_oauth_state_cookie(response, csrf_nonce)
    return response


@router.get("/auth/github/install/callback")
def github_install_callback(
    session: DbSession,
    request: Request,
    installation_id: int = Query(...),
    code: str = Query(...),
    state: str | None = Query(default=None),
) -> Response:
    """Handle GitHub App installation callback.

    ``state`` is optional because direct installs from GitHub App Settings or
    Marketplace do not originate from ``/auth/github/install`` and therefore
    carry no state cookie. The OAuth ``code`` and installation ownership are
    always verified before provisioning or issuing a tenant session.
    """
    if state is not None:
        try:
            expected_nonce = validate_oauth_state(state)
        except SessionError as exc:
            raise HTTPException(status_code=400, detail="invalid OAuth state") from exc
        cookie_nonce = request.cookies.get(settings.oauth_state_cookie_name)
        if not oauth_state_cookie_matches(cookie_nonce, expected_nonce):
            raise HTTPException(status_code=400, detail="OAuth state cookie mismatch")

    oauth = GitHubOAuth()
    try:
        token = oauth.exchange_code(code)
        user = oauth.get_user(token)
        installations = oauth.list_user_installations(token)
    except GitHubOAuthNotConfigured as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except GitHubOAuthError as exc:
        raise HTTPException(status_code=502, detail="GitHub OAuth failed") from exc

    return _complete_installation_callback(
        session,
        user=user,
        installations=installations,
        installation_id=installation_id,
        clear_state=state is not None,
    )


@router.get("/auth/mode")
def auth_mode() -> dict[str, bool]:
    return {"demo_mode": settings.demo_mode}


@router.post("/auth/demo")
def demo_login(session: DbSession) -> JSONResponse:
    if not settings.demo_mode:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Not found")
    tenant, owner = seed_demo_workspace(session)
    response = JSONResponse(
        {
            "tenant_slug": tenant.slug,
            "role": owner.role,
            "demo_mode": True,
        }
    )
    set_session_cookie(
        response,
        create_session_token(
            SessionData(
                github_id=owner.github_id,
                login=owner.login,
                tenant_slug=tenant.slug,
                role=owner.role,
            )
        ),
    )
    return response


@router.post("/auth/logout")
def logout() -> RedirectResponse:
    response = RedirectResponse(settings.frontend_url)
    clear_session_cookie(response)
    return response


@router.get("/me")
def me(session: DbSession, request: Request) -> dict[str, object]:
    current = require_session(request)
    tenant: Tenant | None = None
    member: Member | None = None
    if current.tenant_slug is not None:
        tenant = session.exec(select(Tenant).where(Tenant.slug == current.tenant_slug)).first()
        if tenant is not None:
            member = session.exec(
                select(Member).where(
                    Member.tenant_id == tenant.id,
                    Member.github_id == current.github_id,
                )
            ).first()
    return {
        "github_id": current.github_id,
        "login": current.login,
        "tenant_slug": current.tenant_slug,
        "role": member.role if member else current.role,
        "member_id": str(member.id) if member else None,
        "authorized": tenant is not None,
        "demo_mode": settings.demo_mode,
    }
