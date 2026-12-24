"""Rate-limit-aware GitHub REST client with an endpoint allowlist."""

from __future__ import annotations

import logging
import math
import random
import time
from collections.abc import Callable, Iterator
from datetime import UTC, datetime
from typing import Any

import httpx

from app.core.config import settings
from app.github.allowed_endpoints import assert_allowed, strip_payload
from app.github.app_auth import GitHubAPIError

log = logging.getLogger(__name__)

# Never sleep longer than this in one stretch while waiting for a quota
# reset: long syncs must stay visibly alive (and interruptible) instead
# of disappearing into a single multi-minute sleep (#132).
RATE_LIMIT_WAIT_SLICE_SECONDS = 60.0


class GitHubClient:
    """Minimal metadata-only GitHub API reader.

    The client retries only transient failures. It never sends a PAT and never
    accepts a path outside ``allowed_endpoints``.
    """

    def __init__(
        self,
        *,
        token_provider: Callable[[], str],
        base_url: str | None = None,
        transport: httpx.BaseTransport | None = None,
        sleep: Callable[[float], None] = time.sleep,
        max_retries: int = 3,
        reserve: int | None = None,
        timeout: float = 30.0,
    ) -> None:
        self.token_provider = token_provider
        self.base_url = (base_url or settings.github_api_url).rstrip("/")
        self.sleep = sleep
        self.max_retries = max_retries
        self.reserve = reserve if reserve is not None else settings.github_reserve_requests
        self.client = httpx.Client(
            base_url=self.base_url,
            timeout=timeout,
            transport=transport,
            headers={
                "Accept": "application/vnd.github+json",
                "X-GitHub-Api-Version": "2022-11-28",
                "User-Agent": "SE2026-T07-GitHub-Project-Coach",
            },
        )
        self.remaining: int | None = None
        self.reset_at: datetime | None = None

    def _apply_rate_headers(self, response: httpx.Response) -> None:
        remaining = response.headers.get("X-RateLimit-Remaining")
        reset = response.headers.get("X-RateLimit-Reset")
        if remaining is not None:
            try:
                self.remaining = int(remaining)
            except ValueError:
                self.remaining = None
        if reset is not None:
            try:
                self.reset_at = datetime.fromtimestamp(int(reset), tz=UTC)
            except ValueError:
                self.reset_at = None

    def _wait_for_reset(self) -> None:
        if self.remaining is None or self.remaining >= self.reserve:
            return
        if self.reset_at is None:
            return
        delay = max(0.0, (self.reset_at - datetime.now(UTC)).total_seconds())
        if not delay:
            return
        log.info(
            "GitHub rate-limit reserve reached (remaining=%s, reset=%s); "
            "waiting %.0fs in <=%.0fs slices",
            self.remaining,
            self.reset_at.isoformat(),
            delay,
            RATE_LIMIT_WAIT_SLICE_SECONDS,
        )
        while delay > 0:
            slice_seconds = min(delay, RATE_LIMIT_WAIT_SLICE_SECONDS)
            self.sleep(slice_seconds)
            delay -= slice_seconds

    def request(
        self,
        method: str,
        path: str,
        *,
        params: dict[str, Any] | None = None,
        etag: str | None = None,
        json_body: Any | None = None,
    ) -> httpx.Response:
        assert_allowed(path)
        headers: dict[str, str] = {}
        if etag:
            headers["If-None-Match"] = etag

        safe_to_retry = method.upper() == "GET"
        for attempt in range(self.max_retries + 1):
            self._wait_for_reset()
            headers["Authorization"] = f"Bearer {self.token_provider()}"
            try:
                response = self.client.request(
                    method,
                    path,
                    params=params,
                    headers=headers,
                    json=json_body,
                )
            except (httpx.ConnectError, httpx.TimeoutException):
                if not safe_to_retry or attempt >= self.max_retries:
                    raise
                self.sleep(min(2**attempt, 60) + random.uniform(0, 1))
                continue
            self._apply_rate_headers(response)

            if response.status_code == 304:
                return response
            if response.status_code in (401, 404):
                raise GitHubAPIError(
                    response.status_code,
                    f"GitHub request failed with status {response.status_code}",
                )
            if response.status_code in (403, 429):
                retry_after = response.headers.get("Retry-After")
                rate_limit_exhausted = response.headers.get("X-RateLimit-Remaining") == "0"
                is_rate_limited = (
                    response.status_code == 429 or bool(retry_after) or rate_limit_exhausted
                )
                if not safe_to_retry or not is_rate_limited:
                    raise GitHubAPIError(
                        response.status_code,
                        f"GitHub request failed with status {response.status_code}",
                    )
                if attempt >= self.max_retries:
                    raise GitHubAPIError(
                        response.status_code,
                        "GitHub rate limit retries exhausted",
                    )
                if retry_after:
                    try:
                        delay = float(retry_after)
                        if not math.isfinite(delay) or delay < 0:
                            raise ValueError("invalid Retry-After")
                        self.sleep(delay)
                    except ValueError:
                        self.sleep(min(2**attempt, 60) + random.uniform(0, 1))
                else:
                    self.sleep(min(2**attempt, 60) + random.uniform(0, 1))
                continue
            if response.status_code >= 500:
                if not safe_to_retry:
                    raise GitHubAPIError(
                        response.status_code,
                        f"GitHub request failed with status {response.status_code}",
                    )
                if attempt >= self.max_retries:
                    raise GitHubAPIError(
                        response.status_code,
                        "GitHub server error retries exhausted",
                    )
                self.sleep(min(2**attempt, 60) + random.uniform(0, 1))
                continue
            if response.status_code >= 400:
                raise GitHubAPIError(
                    response.status_code,
                    f"GitHub request failed with status {response.status_code}",
                )
            return response

        raise GitHubAPIError(500, "GitHub request failed after retries")

    def get_json(
        self,
        path: str,
        *,
        params: dict[str, Any] | None = None,
        etag: str | None = None,
    ) -> tuple[Any, str | None]:
        response = self.request("GET", path, params=params, etag=etag)
        if response.status_code == 304:
            return None, etag
        return response.json(), response.headers.get("ETag")

    def paginate(
        self,
        path: str,
        *,
        params: dict[str, Any] | None = None,
        etag: str | None = None,
    ) -> Iterator[list[dict[str, Any]]]:
        next_path: str | None = path
        next_params = params
        first = True
        seen: set[str] = set()
        while next_path is not None:
            # The first page is requested as a path + params. GitHub's Link
            # header for later pages is a complete URL that already carries
            # the cursor and original query params; re-sending params would
            # duplicate them and can make GitHub return the same page forever.
            response = self.request(
                "GET",
                next_path,
                params=next_params,
                etag=etag if first else None,
            )
            first = False
            next_params = None
            if response.status_code == 304:
                return
            payload = response.json()
            if isinstance(payload, dict):
                items = payload.get("items") or payload.get("repositories") or []
            else:
                items = payload
            if not isinstance(items, list):
                return
            yield [item for item in items if isinstance(item, dict)]
            following = _next_link(response.headers.get("Link"))
            if following is not None:
                if following in seen or following == next_path:
                    return
                seen.add(following)
            next_path = following

    def pull_request_files(self, full_name: str, number: int) -> list[dict[str, Any]]:
        """List PR changed files via GraphQL: path/additions/deletions only.

        The GraphQL schema exposes no patch/diff fields on files, and the
        REST `/pulls/{n}/files` endpoint stays banned. Nodes are still run
        through `strip_payload` as defense in depth.
        """
        owner, _, name = full_name.partition("/")
        query = """
        query($owner: String!, $name: String!, $number: Int!, $cursor: String) {
          repository(owner: $owner, name: $name) {
            pullRequest(number: $number) {
              files(first: 100, after: $cursor) {
                nodes { path additions deletions }
                pageInfo { hasNextPage endCursor }
              }
            }
          }
        }
        """
        files: list[dict[str, Any]] = []
        cursor: str | None = None
        while True:
            response = self.request(
                "POST",
                "/graphql",
                json_body={
                    "query": query,
                    "variables": {
                        "owner": owner,
                        "name": name,
                        "number": number,
                        "cursor": cursor,
                    },
                },
            )
            payload = response.json()
            if payload.get("errors"):
                raise GitHubAPIError(502, "GitHub GraphQL request failed")
            connection = payload["data"]["repository"]["pullRequest"]["files"]
            clean, _ = strip_payload(connection.get("nodes") or [])
            files.extend(clean)
            page_info = connection.get("pageInfo") or {}
            if not page_info.get("hasNextPage"):
                break
            cursor = page_info.get("endCursor")
        return files

    def pull_request_size(self, full_name: str, number: int) -> dict[str, Any] | None:
        """Fetch PR size (additions/deletions/changedFiles) via GraphQL.

        The pulls list endpoint omits these fields (rows backfilled from
        it carry zeros). Returns None when the query has no usable data.
        """
        owner, _, name = full_name.partition("/")
        query = """
        query($owner: String!, $name: String!, $number: Int!) {
          repository(owner: $owner, name: $name) {
            pullRequest(number: $number) {
              additions
              deletions
              changedFiles
            }
          }
        }
        """
        response = self.request(
            "POST",
            "/graphql",
            json_body={
                "query": query,
                "variables": {"owner": owner, "name": name, "number": number},
            },
        )
        payload = response.json()
        if payload.get("errors"):
            raise GitHubAPIError(502, "GitHub GraphQL request failed")
        pr = ((payload.get("data") or {}).get("repository") or {}).get("pullRequest") or {}
        clean, _ = strip_payload(pr)
        if not any(
            isinstance(clean.get(k), int) for k in ("additions", "deletions", "changedFiles")
        ):
            return None
        return clean

    def close(self) -> None:
        self.client.close()


def _next_link(link_header: str | None) -> str | None:
    if not link_header:
        return None
    for part in link_header.split(","):
        section = part.strip()
        if 'rel="next"' not in section:
            continue
        url = section.split(";", 1)[0].strip()
        if url.startswith("<") and url.endswith(">"):
            return url[1:-1]
    return None
