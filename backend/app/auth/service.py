"""Tenant/member/installation provisioning keyed by verified installations."""

from __future__ import annotations

import re
import uuid
from typing import Any, cast

from sqlmodel import Session, func, select

from app.consents.service import ingestion_authorization_state, lock_member
from app.core.config import settings
from app.models import Installation, Member, Repository, Tenant


def _slugify(value: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", value.lower()).strip("-")
    return slug[:60] or "team"


def ensure_tenant(session: Session, *, slug: str, name: str | None = None) -> Tenant:
    """Return the tenant with this exact slug, creating it when absent."""

    tenant = session.exec(select(Tenant).where(Tenant.slug == slug)).first()
    if tenant is None:
        tenant = Tenant(slug=slug, name=name or settings.tenant_name)
        session.add(tenant)
        session.flush()
    return tenant


def tenant_slug_for_installation(
    session: Session, *, account_login: str, installation_id: int
) -> str:
    """Build a unique tenant slug from the account login and installation id."""

    base = f"{_slugify(account_login)}-{installation_id}"[:80]
    candidate = base
    suffix = 2
    while session.exec(select(Tenant).where(Tenant.slug == candidate)).first() is not None:
        candidate = f"{base[:70]}-{suffix}"
        suffix += 1
    return candidate


def ensure_member(
    session: Session,
    *,
    tenant_id: uuid.UUID,
    github_id: int,
    login: str,
    display_name: str | None = None,
    role_if_new: str | None = None,
) -> Member:
    """Create or refresh a member row without ever changing an existing role."""

    member = session.exec(
        select(Member).where(Member.tenant_id == tenant_id, Member.github_id == github_id)
    ).first()
    if member is None:
        member_count = session.exec(
            select(func.count()).select_from(Member).where(Member.tenant_id == tenant_id)
        ).one()
        default_role = "owner" if member_count == 0 else "member"
        member = Member(
            tenant_id=tenant_id,
            github_id=github_id,
            login=login,
            display_name=display_name,
            role=role_if_new or default_role,
        )
        session.add(member)
        session.flush()
    else:
        locked = lock_member(session, tenant_id, member.id)
        if locked is not None:
            member = locked
        if ingestion_authorization_state(session, tenant_id, member.id) != "withdrawn":
            member.login = login
            member.display_name = display_name or member.display_name
            session.add(member)
    return member


def upsert_installation(
    session: Session,
    *,
    tenant_id: uuid.UUID,
    installation_id: int,
    account_login: str,
    suspended: bool = False,
) -> Installation:
    """Insert or refresh an installation. Existing rows never change tenant."""

    installation = session.exec(
        select(Installation).where(Installation.installation_id == installation_id)
    ).first()
    if installation is None:
        installation = Installation(
            tenant_id=tenant_id,
            installation_id=installation_id,
            account_login=account_login,
            suspended=suspended,
        )
        session.add(installation)
        session.flush()
    else:
        installation.account_login = account_login
        installation.suspended = suspended
        session.add(installation)
    return installation


def provision_installation_tenant(
    session: Session,
    *,
    installation_id: int,
    account_login: str,
    suspended: bool,
    installer_user: dict[str, Any],
    repositories: list[dict[str, Any]],
) -> tuple[Tenant, Installation, Member]:
    """Provision the tenant that owns a verified installation.

    A new installation gets a fresh tenant with the installer as ``owner``.
    An existing installation stays on its original tenant; the caller is added
    as ``member`` (or keeps their existing role) so a re-install cannot hijack
    or move the workspace.
    """

    existing = session.exec(
        select(Installation).where(Installation.installation_id == installation_id)
    ).first()
    if existing is not None:
        tenant = session.get(Tenant, existing.tenant_id)
        if tenant is None or tenant.deleted_at is not None:
            raise LookupError("installation tenant is not available")
        role_if_new = "member"
    else:
        slug = tenant_slug_for_installation(
            session, account_login=account_login, installation_id=installation_id
        )
        tenant = ensure_tenant(session, slug=slug, name=account_login or slug)
        role_if_new = "owner"

    installation = upsert_installation(
        session,
        tenant_id=tenant.id,
        installation_id=installation_id,
        account_login=account_login,
        suspended=suspended,
    )
    member = ensure_member(
        session,
        tenant_id=tenant.id,
        github_id=int(installer_user["id"]),
        login=str(installer_user["login"]),
        display_name=installer_user.get("name"),
        role_if_new=role_if_new,
    )
    for repository_payload in repositories:
        upsert_repository(
            session,
            tenant_id=tenant.id,
            installation_id=installation.id,
            payload=repository_payload,
        )
    session.flush()
    return tenant, installation, member


def resolve_login_workspace(
    session: Session,
    *,
    user: dict[str, Any],
    installation_ids: list[int],
) -> tuple[Tenant, Member] | None:
    """Resolve a logged-in user to an existing installation workspace.

    Returns ``None`` when the user cannot access any active installation; the
    caller then treats the user as not authorized instead of creating a tenant.
    """

    if not installation_ids:
        return None
    installations = session.exec(
        select(Installation)
        .where(cast(Any, Installation.installation_id).in_(installation_ids))
        .order_by(cast(Any, Installation.installation_id))
    ).all()
    for installation in installations:
        if installation.suspended:
            continue
        tenant = session.get(Tenant, installation.tenant_id)
        if tenant is None or tenant.deleted_at is not None:
            continue
        member = ensure_member(
            session,
            tenant_id=tenant.id,
            github_id=int(user["id"]),
            login=str(user["login"]),
            display_name=user.get("name"),
            role_if_new="member",
        )
        session.flush()
        return tenant, member
    return None


def upsert_repository(
    session: Session,
    *,
    tenant_id: uuid.UUID,
    installation_id: uuid.UUID,
    payload: dict[str, Any],
) -> Repository:
    github_id = int(payload["id"])
    repo = session.exec(
        select(Repository).where(
            Repository.tenant_id == tenant_id,
            Repository.github_id == github_id,
        )
    ).first()
    full_name = str(payload["full_name"])
    if repo is None:
        repo = Repository(
            tenant_id=tenant_id,
            installation_id=installation_id,
            github_id=github_id,
            full_name=full_name,
            default_branch=str(payload.get("default_branch") or "main"),
            private=bool(payload.get("private")),
        )
        session.add(repo)
    else:
        repo.installation_id = installation_id
        repo.full_name = full_name
        repo.default_branch = str(payload.get("default_branch") or "main")
        repo.private = bool(payload.get("private"))
        session.add(repo)
    session.flush()
    return repo
