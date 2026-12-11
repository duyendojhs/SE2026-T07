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


def test_mock_client_loads_fixtures_from_custom_directory(tmp_path: Path) -> None:
    source = Path(__file__).parent / "mocks"
    for filename in ("prs_mock.json", "issues_mock.json", "commits_mock.json"):
        (tmp_path / filename).write_text(
            (source / filename).read_text(encoding="utf-8"),
            encoding="utf-8",
        )

    client = MockGitHubClient(tmp_path)
    try:
        assert _retrieve(client, f"{REPOSITORY}/pulls")
    finally:
        client.close()
