import json
from pathlib import Path
from typing import Any

import pytest
from mocks.mock_github_client import MockGitHubClient

from app.github.allowed_endpoints import EndpointNotAllowed
from app.ingestion.normalizer import is_pull_request_payload

REPOSITORY = "/repos/example/project"


def _retrieve(client: MockGitHubClient, path: str) -> list[dict[str, Any]]:
    return [item for page in client.paginate(path) for item in page]


def test_mock_client_retrieves_all_issue_6_fixture_types_offline() -> None:
    client = MockGitHubClient()
    try:
        pull_requests = _retrieve(client, f"{REPOSITORY}/pulls")
        issues = _retrieve(client, f"{REPOSITORY}/issues")
        commits = _retrieve(client, f"{REPOSITORY}/commits")
        reviews = [
            *_retrieve(client, f"{REPOSITORY}/pulls/61/reviews"),
            *_retrieve(client, f"{REPOSITORY}/pulls/62/reviews"),
        ]

        assert {pull_request["state"] for pull_request in pull_requests} == {"open", "closed"}
        assert pull_requests[0]["updated_at"] == "2026-08-03T09:00:00Z"
        assert {review["state"] for review in reviews} == {
            "APPROVED",
            "CHANGES_REQUESTED",
            "COMMENTED",
        }
        assert any(issue["assignees"] for issue in issues)
        assert any(not issue["assignees"] for issue in issues)
        embedded_pull_request = next(issue for issue in issues if "pull_request" in issue)
        assert is_pull_request_payload(embedded_pull_request)
        assert list(client.paginate(f"{REPOSITORY}/pulls/63/reviews")) == [[]]
        assert all("author" in commit and "commit" in commit for commit in commits)
        assert all("date" in commit["commit"]["author"] for commit in commits)
        assert all("message" not in commit["commit"] for commit in commits)
        assert client.requested_paths == [
            f"{REPOSITORY}/pulls",
            f"{REPOSITORY}/issues",
            f"{REPOSITORY}/commits",
            f"{REPOSITORY}/pulls/61/reviews",
            f"{REPOSITORY}/pulls/62/reviews",
            f"{REPOSITORY}/pulls/63/reviews",
        ]
    finally:
        client.close()


def test_mock_client_uses_independent_fixture_pages_and_fails_closed() -> None:
    client = MockGitHubClient()
    try:
        first_page = next(client.paginate(f"{REPOSITORY}/issues"))
        first_page[0]["state"] = "changed-by-test"

        next_page = next(client.paginate(f"{REPOSITORY}/issues"))
        assert next_page[0]["state"] == "open"

        with pytest.raises(AssertionError, match="No offline fixture response configured"):
            list(client.paginate(f"{REPOSITORY}/collaborators"))
        with pytest.raises(AssertionError, match="No offline fixture response configured"):
            list(client.paginate(f"{REPOSITORY}/pulls/999/reviews"))

        request_count = len(client.requested_paths)
        with pytest.raises(EndpointNotAllowed):
            list(client.paginate(f"{REPOSITORY}/contents"))
        assert len(client.requested_paths) == request_count
    finally:
        client.close()


def test_mock_client_serves_fixture_backed_comments_with_deep_independence() -> None:
    client = MockGitHubClient()
    issue_comments_path = f"{REPOSITORY}/issues/81/comments"
    pr_comments_path = f"{REPOSITORY}/issues/61/comments"
    try:
        first_issue_page = next(client.paginate(issue_comments_path))
        assert first_issue_page == [
            {
                "id": 81001,
                "user": {"login": "member-beta"},
                "created_at": "2026-10-19T10:00:00Z",
                "updated_at": "2026-10-19T10:00:00Z",
            }
        ]
        first_issue_page[0]["user"]["login"] = "mutated-author"
        first_issue_page[0]["created_at"] = "mutated-timestamp"
        first_issue_page.append({"id": -1})

        second_issue_page = next(client.paginate(issue_comments_path))
        assert second_issue_page == [
            {
                "id": 81001,
                "user": {"login": "member-beta"},
                "created_at": "2026-10-19T10:00:00Z",
                "updated_at": "2026-10-19T10:00:00Z",
            }
        ]
        assert next(client.paginate(pr_comments_path)) == [
            {
                "id": 61001,
                "user": {"login": "member-beta"},
                "created_at": "2026-08-02T13:00:00Z",
                "updated_at": "2026-08-02T13:00:00Z",
            }
        ]
        assert next(client.paginate(f"{REPOSITORY}/issues/82/comments")) == []
        assert client.requested_paths == [
            issue_comments_path,
            issue_comments_path,
            pr_comments_path,
            f"{REPOSITORY}/issues/82/comments",
        ]
        with pytest.raises(AssertionError, match="POST"):
            client._client.request("POST", issue_comments_path)

        with pytest.raises(AssertionError, match="No offline fixture response configured"):
            list(client.paginate(f"{REPOSITORY}/issues/999/comments"))
        with pytest.raises(EndpointNotAllowed):
            list(client.paginate(f"{REPOSITORY}/issues/81/events"))

        request_count = len(client.requested_paths)
        with pytest.raises(EndpointNotAllowed):
            list(client.paginate(f"{REPOSITORY}/contents"))
        assert len(client.requested_paths) == request_count
    finally:
        client.close()


def test_mock_client_serves_pr_specific_commits_and_fails_closed() -> None:
    client = MockGitHubClient()
    try:
        first_commit_page = next(client.paginate(f"{REPOSITORY}/pulls/61/commits"))
        assert [commit["sha"] for commit in first_commit_page] == ["d" * 40]
        first_commit_page[0]["commit"]["author"]["name"] = "mutated-name"
        first_commit_page[0]["author"]["login"] = "mutated-author"

        second_commit_page = next(client.paginate(f"{REPOSITORY}/pulls/61/commits"))
        assert second_commit_page[0]["commit"]["author"]["name"] == "Member Alpha"
        assert second_commit_page[0]["author"]["login"] == "member-alpha"
        assert [
            commit["sha"] for commit in next(client.paginate(f"{REPOSITORY}/pulls/62/commits"))
        ] == ["e" * 40]
        assert next(client.paginate(f"{REPOSITORY}/pulls/63/commits")) == []
        with pytest.raises(AssertionError, match="No offline fixture response configured"):
            list(client.paginate(f"{REPOSITORY}/pulls/999/commits"))
    finally:
        client.close()


def test_mock_client_loads_fixtures_from_custom_directory(tmp_path: Path) -> None:
    source = Path(__file__).parent / "mocks"
    for filename in (
        "prs_mock.json",
        "issues_mock.json",
        "commits_mock.json",
        "comments_mock.json",
    ):
        (tmp_path / filename).write_text(
            (source / filename).read_text(encoding="utf-8"),
            encoding="utf-8",
        )

    client = MockGitHubClient(tmp_path)
    try:
        assert _retrieve(client, f"{REPOSITORY}/pulls")
    finally:
        client.close()


def test_mock_client_rejects_malformed_numbered_fixture_mapping(tmp_path: Path) -> None:
    source = Path(__file__).parent / "mocks"
    for filename in (
        "prs_mock.json",
        "issues_mock.json",
        "commits_mock.json",
        "comments_mock.json",
    ):
        (tmp_path / filename).write_text(
            (source / filename).read_text(encoding="utf-8"),
            encoding="utf-8",
        )

    (tmp_path / "comments_mock.json").write_text(
        json.dumps({"comments": {"not-a-number": []}}),
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="keys must be numeric strings"):
        MockGitHubClient(tmp_path)

    (tmp_path / "comments_mock.json").write_text(
        json.dumps({"comments": {"81": [None]}}),
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="lists of objects"):
        MockGitHubClient(tmp_path)
