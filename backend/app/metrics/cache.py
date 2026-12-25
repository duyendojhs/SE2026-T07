"""Small Redis JSON cache for dashboard/progress payloads (#146).

Best-effort only: any Redis error is treated as a cache miss so the
dashboard stays available when Redis is down. TTL defaults to 300s.
"""

from __future__ import annotations

import json
import uuid
from enum import IntEnum
from typing import Any

import redis

from app.core.config import settings

CACHE_TTL_SECONDS = 300
_SOCKET_TIMEOUT = 0.5


class WeekWindow(IntEnum):
    """Windows the dashboard and progress offer, in weeks. Each has its own cache key."""

    FOUR = 4
    EIGHT = 8
    TWENTY_TWO = 22


def get_client() -> Any:
    """Create a short-timeout Redis client. Tests monkeypatch this."""
    return redis.Redis.from_url(
        settings.redis_url,
        socket_connect_timeout=_SOCKET_TIMEOUT,
        socket_timeout=_SOCKET_TIMEOUT,
    )


def dashboard_key(tenant_id: uuid.UUID | str, weeks: int = WeekWindow.EIGHT) -> str:
    # The version changes with the payload, so an older cached value is never served.
    return f"gpc:dashboard:v3:{tenant_id}:{int(weeks)}"


def progress_key(tenant_id: uuid.UUID | str, weeks: int = WeekWindow.FOUR) -> str:
    return f"gpc:progress:v2:{tenant_id}:{int(weeks)}"


def get_cached_json(key: str) -> dict[str, Any] | None:
    """Return the cached JSON object or None on miss/any Redis failure."""
    try:
        raw = get_client().get(key)
        if raw is None:
            return None
        if isinstance(raw, bytes):
            raw = raw.decode("utf-8")
        value = json.loads(raw)
    except Exception:  # noqa: BLE001 - cache must never break the request
        return None
    return value if isinstance(value, dict) else None


def set_cached_json(key: str, value: dict[str, Any], *, ttl: int = CACHE_TTL_SECONDS) -> bool:
    try:
        get_client().set(key, json.dumps(value, default=str), ex=ttl)
    except Exception:  # noqa: BLE001 - cache failures are misses
        return False
    return True


def invalidate_dashboard_cache(tenant_id: uuid.UUID | str) -> None:
    """Drop every dashboard and progress window of one tenant (best-effort)."""
    keys = [key(tenant_id, weeks) for key in (dashboard_key, progress_key) for weeks in WeekWindow]
    try:
        get_client().delete(*keys)
    except Exception:  # noqa: BLE001 - invalidation is best-effort
        return
