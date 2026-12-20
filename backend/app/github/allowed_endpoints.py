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


_GIT_IDENTITY_DROP_KEYS: frozenset[str] = frozenset({"name", "email"})


def _minimize_git_identity_dict(node: dict[str, Any]) -> tuple[dict[str, Any] | None, int]:
    """Drop unsupported free-text git ``name``/``email`` fields.

    Preserves non-personal metadata (such as ``date``/``timestamp``) and
    platform handles (``username``/``login``) for withdrawal filtering.
    Collapses empty dicts to ``None``.
    """
    clean: dict[str, Any] = {}
    stripped = 0
    for sub_key, sub_val in node.items():
        if str(sub_key).lower() in _GIT_IDENTITY_DROP_KEYS:
            stripped += 1
            continue
        cleaned_sub, sub_stripped = strip_payload(sub_val)
        clean[sub_key] = cleaned_sub
        stripped += sub_stripped
    return (clean or None), stripped


def _strip_git_commit_object(value: dict[str, Any]) -> tuple[dict[str, Any], int]:
    clean: dict[str, Any] = {}
    stripped = 0
    for key, child in value.items():
        key_lower = str(key).lower()
        if key_lower in BANNED_KEYS:
            stripped += 1
            continue
        if key_lower in {"author", "committer"} and isinstance(child, dict):
            minimized, child_stripped = _minimize_git_identity_dict(child)
            clean[key] = minimized
            stripped += child_stripped
            continue
        cleaned_child, child_stripped = strip_payload(child)
        clean[key] = cleaned_child
        stripped += child_stripped
    return clean, stripped


def strip_payload(value: Any) -> tuple[Any, int]:
    """Recursively remove banned keys and minimize unsupported git identity fields."""

    if isinstance(value, dict):
        clean: dict[str, Any] = {}
        stripped = 0
        for key, child in value.items():
            key_lower = str(key).lower()
            if key_lower in BANNED_KEYS:
                stripped += 1
                continue
            if key_lower == "pusher" and isinstance(child, dict):
                minimized, child_stripped = _minimize_git_identity_dict(child)
                clean[key] = minimized
                stripped += child_stripped
                continue
            if key_lower in {"commit", "head_commit"} and isinstance(child, dict):
                cleaned_child, child_stripped = _strip_git_commit_object(child)
                clean[key] = cleaned_child
                stripped += child_stripped
                continue
            if key_lower == "commits" and isinstance(child, list):
                clean_commits: list[Any] = []
                commits_stripped = 0
                for item in child:
                    if isinstance(item, dict):
                        c_item, c_stripped = _strip_git_commit_object(item)
                        clean_commits.append(c_item)
                        commits_stripped += c_stripped
                    else:
                        c_item, c_stripped = strip_payload(item)
                        clean_commits.append(c_item)
                        commits_stripped += c_stripped
                clean[key] = clean_commits
                stripped += commits_stripped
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


def commit_subject(payload: dict[str, Any]) -> str:
    """Read commit.message transiently and keep only its first line."""

    commit = payload.get("commit") or {}
    message = commit.get("message") or ""
    return str(message).splitlines()[0][:200] if str(message) else ""


def comment_metadata(payload: dict[str, Any]) -> tuple[int, bool]:
    """Derive comment metadata without persisting the body."""

    body = str(payload.get("body") or "")
    return len(body), "```" in body
