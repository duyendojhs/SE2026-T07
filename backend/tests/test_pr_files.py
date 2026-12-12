"""GraphQL pr_files: pagination, allowlist, and no-patch guarantee (#61)."""

import json

import httpx
import pytest

from app.github.allowed_endpoints import EndpointNotAllowed, assert_allowed
from app.github.client import GitHubClient


def test_graphql_path_allowed_rest_files_path_still_banned() -> None:
    assert_allowed("/graphql")
    assert_allowed("/repos/duyendojhs/SE2026-T07/pulls/12/commits")
    with pytest.raises(EndpointNotAllowed):
        assert_allowed("/repos/duyendojhs/SE2026-T07/pulls/12/files")


def test_pull_request_files_paginates_and_strips_banned_keys() -> None:
    seen_cursors: list[object] = []

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/graphql"
        body = json.loads(request.content)
        cursor = body["variables"]["cursor"]
        seen_cursors.append(cursor)
        if cursor is None:
            nodes = [
                {"path": "a.py", "additions": 3, "deletions": 1},
                {"path": "b.py", "additions": 0, "deletions": 2, "patch": "must be stripped"},
            ]
            page_info = {"hasNextPage": True, "endCursor": "c1"}
        else:
            nodes = [{"path": "c.py", "additions": 7, "deletions": 0}]
            page_info = {"hasNextPage": False, "endCursor": "c2"}
        return httpx.Response(
            200,
            json={
                "data": {
                    "repository": {
                        "pullRequest": {
                            "files": {"nodes": nodes, "pageInfo": page_info}
                        }
                    }
                }
            },
        )

    client = GitHubClient(
        token_provider=lambda: "test-token",
        transport=httpx.MockTransport(handler),
        sleep=lambda _seconds: None,
    )
    files = client.pull_request_files("duyendojhs/SE2026-T07", 12)

    assert [f["path"] for f in files] == ["a.py", "b.py", "c.py"]
    assert all("patch" not in f for f in files)
    assert seen_cursors == [None, "c1"]
    client.close()


def test_pull_request_size_parses_graphql_scalars() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/graphql"
        return httpx.Response(
            200,
            json={
                "data": {
                    "repository": {
                        "pullRequest": {
                            "additions": 42,
                            "deletions": 7,
                            "changedFiles": 3,
                        }
                    }
                }
            },
        )

    client = GitHubClient(
        token_provider=lambda: "test-token",
        transport=httpx.MockTransport(handler),
        sleep=lambda _seconds: None,
    )
    size = client.pull_request_size("duyendojhs/SE2026-T07", 12)
    assert size == {"additions": 42, "deletions": 7, "changedFiles": 3}
    client.close()
