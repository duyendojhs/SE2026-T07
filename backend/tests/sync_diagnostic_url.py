"""Validation for disposable PostgreSQL URLs used by sync diagnostics."""

import re

from sqlalchemy.engine import URL, make_url
from sqlalchemy.exc import ArgumentError


def parse_diagnostic_database_url(raw: str) -> URL:
    """Return a URL only when it cannot be redirected outside the QA DB."""
    try:
        url = make_url(raw)
    except ArgumentError as exc:
        raise ValueError(f"invalid diagnostic database URL: {exc}") from exc
    if url.query:
        raise ValueError("refusing a diagnostic URL with query parameters")
    if url.drivername != "postgresql+psycopg" or url.host != "127.0.0.1":
        raise ValueError("refusing a database unless it uses postgresql+psycopg on 127.0.0.1")
    if not url.database or not re.fullmatch(r"se_sync_qa_[a-zA-Z0-9_]+", url.database):
        raise ValueError("refusing a database outside the se_sync_qa_* disposable namespace")
    return url
