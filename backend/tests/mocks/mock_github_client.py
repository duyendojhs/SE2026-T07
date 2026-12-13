"""Fixture-backed GitHub client using the production client's offline transport."""

from __future__ import annotations

import json
import re
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import httpx

from app.github.client import GitHubClient


class MockGitHubClient:
    """Serve synthetic fixture responses through ``httpx.MockTransport``.

    The wrapper preserves the production ``GitHubClient`` interface and
    allowlist. The transport has no network fallback; an unconfigured request
    fails immediately.
    """

    _REPOSITORY_ENDPOINT = re.compile(r"^/repos/[^/]+/[^/]+/(?P<resource>pulls|issues|commits)$")
    _REVIEWS_ENDPOINT = re.compile(r"^/repos/[^/]+/[^/]+/pulls/(?P<number>\d+)/reviews$")
    _COMMENTS_ENDPOINT = re.compile(r"^/repos/[^/]+/[^/]+/issues/(?P<number>\d+)/comments$")
    _PR_COMMITS_ENDPOINT = re.compile(r"^/repos/[^/]+/[^/]+/pulls/(?P<number>\d+)/commits$")

    def __init__(self, fixtures_dir: Path | None = None) -> None:
        directory = fixtures_dir or Path(__file__).parent
        self._pull_requests = self._load_list(directory / "prs_mock.json", "pull_requests")
        self._reviews = self._load_reviews(directory / "prs_mock.json")
        self._issues = self._load_list(directory / "issues_mock.json", "issues")
        self._commits = self._load_list(directory / "commits_mock.json", "commits")
        self._pr_commits = self._load_numbered_lists(
            directory / "commits_mock.json", "pull_request_commits"
        )
        self._comments = self._load_numbered_lists(directory / "comments_mock.json", "comments")
        self.requested_paths: list[str] = []

        def handler(request: httpx.Request) -> httpx.Response:
            path = request.url.path
            self.requested_paths.append(path)
            if request.method != "GET":
                raise AssertionError(
                    f"No offline fixture response configured for {request.method} {path}"
                )

            endpoint_match = (
                self._REVIEWS_ENDPOINT.fullmatch(path)
                or self._COMMENTS_ENDPOINT.fullmatch(path)
                or self._PR_COMMITS_ENDPOINT.fullmatch(path)
            )
            if endpoint_match:
                number = endpoint_match.group("number")
                records_by_number = (
                    self._reviews
                    if self._REVIEWS_ENDPOINT.fullmatch(path)
                    else self._comments
                    if self._COMMENTS_ENDPOINT.fullmatch(path)
                    else self._pr_commits
                )
                if number not in records_by_number:
                    raise AssertionError(
                        f"No offline fixture response configured for {request.method} {path}"
                    )
                records = records_by_number[number]
            else:
                endpoint_match = self._REPOSITORY_ENDPOINT.fullmatch(path)
                if endpoint_match is None:
                    raise AssertionError(
                        f"No offline fixture response configured for {request.method} {path}"
                    )
                resource = endpoint_match.group("resource")
                records = {
                    "pulls": self._pull_requests,
                    "issues": self._issues,
                    "commits": self._commits,
                }[resource]

            return httpx.Response(200, json=records)

        self._client = GitHubClient(
            token_provider=lambda: "offline-fixture-token",
            base_url="https://api.github.com",
            transport=httpx.MockTransport(handler),
            sleep=lambda _: None,
            max_retries=0,
        )

    @staticmethod
    def _read_json(path: Path) -> dict[str, Any]:
        payload = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(payload, dict):
            raise TypeError(f"Fixture root must be a JSON object: {path.name}")
        return payload

    @classmethod
    def _load_list(cls, path: Path, key: str) -> list[dict[str, Any]]:
        items = cls._read_json(path).get(key)
        if not isinstance(items, list) or any(not isinstance(item, dict) for item in items):
            raise ValueError(f"Fixture '{path.name}' must contain a list of objects at '{key}'")
        return items

    @classmethod
    def _load_reviews(cls, path: Path) -> dict[str, list[dict[str, Any]]]:
        return cls._load_numbered_lists(path, "reviews")

    @classmethod
    def _load_numbered_lists(cls, path: Path, key: str) -> dict[str, list[dict[str, Any]]]:
        records = cls._read_json(path).get(key)
        if not isinstance(records, dict):
            raise TypeError(f"Fixture '{path.name}' must contain a {key} object")
        if any(not isinstance(number, str) or not number.isdecimal() for number in records):
            raise ValueError(f"Fixture '{path.name}' {key} keys must be numeric strings")
        if any(
            not isinstance(items, list) or any(not isinstance(item, dict) for item in items)
            for items in records.values()
        ):
            raise ValueError(f"Fixture '{path.name}' {key} must map numbers to lists of objects")
        return records

    def paginate(
        self,
        path: str,
        *,
        params: dict[str, Any] | None = None,
        etag: str | None = None,
    ) -> Iterator[list[dict[str, Any]]]:
        """Yield fixture pages using the same pagination API as ``GitHubClient``."""

        yield from self._client.paginate(path, params=params, etag=etag)

    def close(self) -> None:
        """Close the underlying in-memory HTTP client."""

        self._client.close()
