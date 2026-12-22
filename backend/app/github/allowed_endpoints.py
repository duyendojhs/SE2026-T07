"""Endpoint and field allowlists for the metadata-only GitHub client."""

from __future__ import annotations

import re
from typing import Any
from urllib.parse import urlsplit

# Pagination Link headers from GitHub use the numeric `/repositories/{id}/...`
# form instead of `/repos/{owner}/{repo}/...`. Both forms are allowlisted;
# banned patterns below are checked first, so `/pulls/{n}/files` stays banned
# in either form.
_REPO_PREFIXES = (r"/repos/[^/]+/[^/]+", r"/repositories/[^/]+")
_ALLOWED_PATTERNS = tuple(
    re.compile(pattern)
    for prefix in _REPO_PREFIXES
    for pattern in (
        rf"^{prefix}$",
        rf"^{prefix}/issues$",
        rf"^{prefix}/issues/\d+/comments$",
        rf"^{prefix}/pulls$",
        rf"^{prefix}/pulls/\d+/reviews$",
        rf"^{prefix}/pulls/\d+/commits$",
        rf"^{prefix}/commits$",
        rf"^{prefix}/collaborators$",
    )
) + (
    re.compile(r"^/graphql$"),
    re.compile(r"^/installation/repositories$"),
    re.compile(r"^/app/installations/\d+$"),
    re.compile(r"^/user$"),
    re.compile(r"^/user/installations$"),
)

_BANNED_PATTERNS = (
    re.compile(r"/contents(?:/|$)"),
    re.compile(r"/git/blobs(?:/|$)"),
    re.compile(r"/compare(?:/|$)"),
    re.compile(r"/pulls/\d+/files$"),
    re.compile(r"/actions(?:/|$)"),
)

BANNED_KEYS = {
    "patch",
    "diff",
    "diff_hunk",
    "blob",
    "content",
    "raw_content",
    "file_content",
    "encoded_content",
    "body",
    "body_html",
    "body_text",
    "comment_body",
    "commit_body",
    "message",
    "authorization",
    "token",
    "access_token",
    "refresh_token",
    "private_key",
    "client_secret",
    "password",
    "secret",
}


class EndpointNotAllowed(ValueError):
    """Raised when a caller tries to access a non-allowlisted GitHub endpoint."""


def endpoint_path(path_or_url: str) -> str:
    """Return a path without query/fragment for allowlist checks."""

    parts = urlsplit(path_or_url)
    return parts.path or path_or_url.split("?", 1)[0]


def assert_allowed(path_or_url: str) -> None:
    """Reject content, diff, blob, and other non-metadata endpoints."""

    path = endpoint_path(path_or_url)
    if any(pattern.search(path) for pattern in _BANNED_PATTERNS):
        raise EndpointNotAllowed(f"endpoint is not metadata-only: {path}")
    if not any(pattern.match(path) for pattern in _ALLOWED_PATTERNS):
        raise EndpointNotAllowed(f"endpoint is not allowlisted: {path}")


def is_allowed(path_or_url: str) -> bool:
    try:
        assert_allowed(path_or_url)
    except EndpointNotAllowed:
        return False
    return True


def strip_payload(value: Any) -> tuple[Any, int]:
    """Recursively remove banned keys and return (clean_value, stripped_count)."""

    if isinstance(value, dict):
        clean: dict[str, Any] = {}
        stripped = 0
        for key, child in value.items():
            if str(key).lower() in BANNED_KEYS:
                stripped += 1
                continue
            cleaned_child, child_stripped = strip_payload(child)
            clean[key] = cleaned_child
            stripped += child_stripped
        return clean, stripped
    if isinstance(value, list):
        clean_list: list[Any] = []
        stripped = 0
        for child in value:
            cleaned_child, child_stripped = strip_payload(child)
            clean_list.append(cleaned_child)
            stripped += child_stripped
        return clean_list, stripped
    return value, 0


def strip_commit_verification(payload: dict[str, Any]) -> dict[str, Any]:
    """Remove signed-commit ``verification.payload`` and ``signature`` fields.

    Prevents PGP/SSH verification blobs (which embed author/committer names,
    emails, commit bodies, and footers) from entering raw storage while
    preserving non-sensitive flags such as ``verified`` and ``reason``.
    """
    commit = payload.get("commit")
    if not isinstance(commit, dict):
        return payload
    verification = commit.get("verification")
    if not isinstance(verification, dict):
        return payload
    cleaned_verification = {
        key: child
        for key, child in verification.items()
        if str(key).lower() not in ("payload", "signature")
    }
    if len(cleaned_verification) == len(verification):
        return payload
    cleaned = dict(payload)
    commit_copy = dict(commit)
    commit_copy["verification"] = cleaned_verification
    cleaned["commit"] = commit_copy
    return cleaned


def strip_raw_commit_metadata(payload: dict[str, Any]) -> dict[str, Any]:
    """Minimize raw commit metadata before persistence and hashing.

    Drops ``commit.verification.payload`` / ``signature`` and unnecessary nested
    Git ``commit.author.{name,email}`` / ``commit.committer.{name,email}`` copies
    while preserving timestamps (``date``), top-level GitHub actor objects for
    unrelated/non-withdrawn accounts, and verification flags. Normalized rows
    derive unlinked author attribution before this helper runs.
    """
    cleaned = strip_commit_verification(payload)
    commit = cleaned.get("commit")
    if not isinstance(commit, dict):
        return cleaned
    commit_copy: dict[str, Any] | None = None
    for role in ("author", "committer"):
        nested = commit.get(role)
        if not isinstance(nested, dict):
            continue
        minimized = {
            key: child
            for key, child in nested.items()
            if str(key).lower() not in ("name", "email")
        }
        if len(minimized) != len(nested):
            if commit_copy is None:
                commit_copy = dict(commit)
            commit_copy[role] = minimized
    if commit_copy is None:
        return cleaned
    out = dict(cleaned)
    out["commit"] = commit_copy
    return out


def commit_subject(payload: dict[str, Any]) -> str:
    """Read commit.message transiently and keep only its first line."""

    commit = payload.get("commit") or {}
    message = commit.get("message") or ""
    return str(message).splitlines()[0][:200] if str(message) else ""


def comment_metadata(payload: dict[str, Any]) -> tuple[int, bool]:
    """Derive comment metadata without persisting the body."""

    body = str(payload.get("body") or "")
    return len(body), "```" in body
