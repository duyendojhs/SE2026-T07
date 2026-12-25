from collections.abc import Iterator
from datetime import UTC, datetime
from typing import Any

import pytest
from mocks.mock_github_client import MockGitHubClient
from sqlmodel import Session, select

import app.ingestion.backfill as backfill_module
from app.github.allowed_endpoints import BANNED_KEYS
from app.ingestion.backfill import BackfillService
from app.models import (
    AuditLog,
    Comment,
    Commit,
    Finding,
    Installation,
    Issue,
    PrFile,
    PullRequest,
    RawEvent,
    Repository,
    Review,
    Tenant,
)


class FakeGitHubClient:
    def __init__(self, *, fail_reviews: bool = False) -> None:
        self.fail_reviews = fail_reviews

    def pull_request_size(self, full_name: str, number: int) -> dict[str, object] | None:
        if number == 12:
            return {"additions": 15, "deletions": 2, "changedFiles": 2}
        return None

    def pull_request_files(self, full_name: str, number: int) -> list[dict[str, object]]:
        if number == 12:
            return [
                {"path": "backend/app/main.py", "additions": 10, "deletions": 2},
                {"path": "backend/tests/test_x.py", "additions": 5, "deletions": 0},
            ]
        return []

    def paginate(
        self, path: str, *, params: dict[str, Any] | None = None
    ) -> Iterator[list[dict[str, Any]]]:
        if path.endswith("/issues"):
            yield [
                {
                    "id": 1001,
                    "number": 7,
                    "title": "Issue",
                    "body": "private issue body",
                    "state": "open",
                    "user": {"login": "alice"},
                    "assignees": [{"login": "bob"}],
                    "labels": [{"name": "bug"}],
                    "created_at": "2026-10-01T00:00:00Z",
                    "updated_at": "2026-10-02T00:00:00Z",
                },
                {
                    # Same PR as the pulls page below (id 2001, number 12),
                    # sighted through the issues endpoint. The empty
                    # `pull_request` dict pins the key-presence check:
                    # a truthiness filter would store this as an issue.
                    "id": 2001,
                    "number": 12,
                    "title": "PR",
                    "state": "closed",
                    "pull_request": {},
                    "user": {"login": "alice"},
                    "assignees": [],
                    "labels": [],
                    "created_at": "2026-10-01T00:00:00Z",
                    "updated_at": "2026-10-03T00:00:00Z",
                },
            ]
        elif path.endswith("/pulls"):
            yield [
                {
                    "id": 2001,
                    "number": 12,
                    "title": "PR",
                    "state": "closed",
                    "merged_at": "2026-10-03T00:00:00Z",
                    "closed_at": "2026-10-03T00:00:00Z",
                    "draft": False,
                    "user": {"login": "alice"},
                    "base": {"ref": "main"},
                    "head": {"sha": "a" * 40},
                    "merge_commit_sha": "b" * 40,
                    "created_at": "2026-10-01T00:00:00Z",
                    "updated_at": "2026-10-03T00:00:00Z",
                }
            ]
        elif "/pulls/12/reviews" in path:
            if self.fail_reviews:
                raise RuntimeError("review endpoint unavailable")
            yield [
                {
                    "id": 3001,
                    "user": {"login": "reviewer"},
                    "state": "APPROVED",
                    "submitted_at": "2026-10-02T00:00:00Z",
                }
            ]
        elif "/issues/7/comments" in path:
            yield [
                {
                    "id": 4001,
                    "user": {"login": "commenter"},
                    "body": "issue comment",
                    "created_at": "2026-10-02T00:00:00Z",
                    "updated_at": "2026-10-02T00:00:00Z",
                }
            ]
        elif "/issues/12/comments" in path:
            yield [
                {
                    "id": 4002,
                    "user": {"login": "commenter"},
                    "body": "```\nreview note\n```",
                    "created_at": "2026-10-02T00:00:00Z",
                    "updated_at": "2026-10-02T00:00:00Z",
                }
            ]
        elif "/pulls/12/commits" in path or path.endswith("/commits"):
            yield [
                {
                    "sha": "c" * 40,
                    "author": {"login": "alice"},
                    "commit": {
                        "message": "feat: login\n\nbody",
                        "author": {"name": "Alice", "date": "2026-10-02T00:00:00Z"},
                    },
                }
            ]
        else:
            yield []


def _seed(session: Session) -> tuple[Tenant, Repository]:
    tenant = Tenant(slug="backfill-test", name="Backfill Test")
    session.add(tenant)
    session.commit()
    installation = Installation(
        tenant_id=tenant.id,
        installation_id=9001,
        account_login="duyendojhs",
    )
    session.add(installation)
    session.commit()
    repo = Repository(
        tenant_id=tenant.id,
        installation_id=installation.id,
        github_id=555,
        full_name="duyendojhs/SE2026-T07",
    )
    session.add(repo)
    session.commit()
    return tenant, repo


def test_backfill_is_idempotent_and_metadata_only(session: Session) -> None:
    tenant, repo = _seed(session)
    first = BackfillService(
        session,
        FakeGitHubClient(),
        tenant_id=tenant.id,
        repo=repo,
    ).run()

    assert first.status == "ready"
    assert first.counts == {
        "issues": 1,
        "pull_requests": 1,
        "pr_files": 2,
        "reviews": 1,
        "comments": 2,
        "commits": 1,
        "pr_commits_linked": 1,
    }
    pr_row = session.exec(select(PullRequest)).one()
    assert (pr_row.additions, pr_row.deletions, pr_row.changed_files) == (15, 2, 2)
    commit_row = session.exec(select(Commit)).one()
    assert commit_row.pr_id == pr_row.id
    assert len(session.exec(select(Issue)).all()) == 1
    assert len(session.exec(select(PullRequest)).all()) == 1
    assert len(session.exec(select(PrFile)).all()) == 2
    assert len(session.exec(select(Review)).all()) == 1
    assert len(session.exec(select(Comment)).all()) == 2
    assert len(session.exec(select(Commit)).all()) == 1

    raw_events = session.exec(select(RawEvent)).all()
    assert raw_events
    for event in raw_events:
        assert "body" not in event.payload_json
        assert "patch" not in event.payload_json

    second = BackfillService(
        session,
        FakeGitHubClient(),
        tenant_id=tenant.id,
        repo=repo,
    ).run()

    assert second.status == "ready", f"status={second.status}, errors={second.errors}"
    assert len(session.exec(select(Issue)).all()) == 1
    assert len(session.exec(select(PullRequest)).all()) == 1
    assert len(session.exec(select(PrFile)).all()) == 2
    assert len(session.exec(select(Review)).all()) == 1
    assert len(session.exec(select(Comment)).all()) == 2
    assert len(session.exec(select(Commit)).all()) == 1


def test_backfill_marks_partial_when_one_resource_fails(session: Session) -> None:
    tenant, repo = _seed(session)
    result = BackfillService(
        session,
        FakeGitHubClient(fail_reviews=True),
        tenant_id=tenant.id,
        repo=repo,
    ).run()

    assert result.status == "partial"
    assert any("review" in error for error in result.errors)
    assert len(session.exec(select(Issue)).all()) == 1


def test_backfill_with_fixture_mock_reaches_ready_and_counts_comments(
    session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Exercise the complete offline mock-to-database backfill path.

    The fixture inventory is three issues (81–83), three pull requests (61–63),
    three reviews, two comments (one issue and one PR), three repository
    commits, and two PR-linked commits (PRs 61 and 62). PR 63 has an explicit
    empty commit mapping. The 365-day window is evaluated relative to a fixed
    UTC reference time so all dated fixtures remain in the observation window.
    """
    tenant, repo = _seed(session)
    from app.consents.service import grant_consent
    from app.models import Member

    beta = Member(
        tenant_id=tenant.id,
        github_id=9102,
        login="member-beta",
        role="member",
        active=True,
    )
    session.add(beta)
    session.flush()
    grant_consent(session, tenant.id, beta.id, "ingestion")
    session.commit()
    monkeypatch.setattr(
        backfill_module,
        "utcnow",
        lambda: datetime(2026, 12, 12, tzinfo=UTC),
    )
    client = MockGitHubClient()
    try:
        result = BackfillService(
            session,
            client,
            tenant_id=tenant.id,
            repo=repo,
        ).run(days=365)
        second_result = BackfillService(
            session,
            client,
            tenant_id=tenant.id,
            repo=repo,
        ).run(days=365)
    finally:
        client.close()

    session.refresh(repo)
    assert result.status == "ready", f"status={result.status}, errors={result.errors}"
    assert result.errors == []
    assert repo.sync_status == "ready"
    assert repo.sync_error is None
    assert second_result.status == "ready"
    assert second_result.errors == []
    assert second_result.counts == result.counts
    assert result.counts == {
        "issues": 3,
        "pull_requests": 3,
        "pr_files": 0,
        "reviews": 3,
        "comments": 2,
        "commits": 3,
        "pr_commits_linked": 2,
    }
    assert len(session.exec(select(Issue)).all()) == 3
    pull_requests = session.exec(select(PullRequest)).all()
    assert len(pull_requests) == 3

    comments = session.exec(select(Comment).order_by(Comment.github_id)).all()
    assert [(item.github_id, item.parent_type, item.parent_id) for item in comments] == [
        (61001, "pr", 61),
        (81001, "issue", 81),
    ]
    assert all(item.tenant_id == tenant.id and item.repo_id == repo.id for item in comments)
    assert all(item.author_login == "member-beta" for item in comments)
    assert all(item.body_length == 0 and not item.has_code_block for item in comments)

    commits = session.exec(select(Commit)).all()
    assert len(commits) == 5
    pull_request_numbers = {item.id: item.number for item in pull_requests}
    assert {
        (commit.sha, pull_request_numbers[commit.pr_id])
        for commit in commits
        if commit.pr_id is not None
    } == {("d" * 40, 61), ("e" * 40, 62)}
    raw_events = session.exec(select(RawEvent)).all()
    assert any(event.event_type == "backfill.comment" for event in raw_events)

    def nested_keys(value: object) -> set[str]:
        if isinstance(value, dict):
            return {str(key).lower() for key in value} | set().union(
                *(nested_keys(child) for child in value.values())
            )
        if isinstance(value, list):
            return set().union(*(nested_keys(child) for child in value))
        return set()

    for event in raw_events:
        assert BANNED_KEYS.isdisjoint(nested_keys(event.payload_json))

    assert {
        f"/repos/{repo.full_name}/issues/{number}/comments" for number in (61, 62, 63, 81, 82, 83)
    }.issubset(client.requested_paths)
    assert {f"/repos/{repo.full_name}/pulls/{number}/commits" for number in (61, 62, 63)}.issubset(
        client.requested_paths
    )


def test_backfill_runs_rules_and_audits_findings(session: Session) -> None:
    tenant, repo = _seed(session)
    result = BackfillService(session, FakeGitHubClient(), tenant_id=tenant.id, repo=repo).run()

    assert result.status == "ready", result.errors
    audits = session.exec(
        select(AuditLog).where(
            AuditLog.tenant_id == tenant.id, AuditLog.action == "rules.evaluated"
        )
    ).all()
    assert len(audits) == 1
    # Running findings are persisted under the same tenant and stay person-free.
    for row in session.exec(select(Finding).where(Finding.tenant_id == tenant.id)).all():
        assert row.tenant_id == tenant.id
        assert "alice" not in repr(row.evidence_json)


def test_backfill_rule_failure_is_isolated_from_synced_data(
    session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    tenant, repo = _seed(session)

    def explode(session: Session, tenant_id: object, **kwargs: object) -> None:
        raise RuntimeError("rules boom")

    monkeypatch.setattr("app.rules.runner.run_rules_for_tenant", explode)
    result = BackfillService(session, FakeGitHubClient(), tenant_id=tenant.id, repo=repo).run()

    assert result.status == "partial"
    assert any("rules: RuntimeError" in error for error in result.errors)
    assert len(session.exec(select(Issue)).all()) == 1
    assert len(session.exec(select(PullRequest)).all()) == 1
    assert session.exec(select(Finding)).all() == []
    session.refresh(repo)
    assert repo.sync_error is not None and "rules: RuntimeError" in repo.sync_error


def test_backfill_timeout_records_partial_result_instead_of_stuck_sync(
    session: Session,
) -> None:
    tenant, repo = _seed(session)

    class TimeoutIssues(FakeGitHubClient):
        def paginate(
            self, path: str, *, params: dict[str, Any] | None = None
        ) -> Iterator[list[dict[str, Any]]]:
            if path.endswith("/issues"):
                raise TimeoutError("synthetic request timeout")
            yield from super().paginate(path, params=params)

    result = BackfillService(session, TimeoutIssues(), tenant_id=tenant.id, repo=repo).run()

    assert result.status == "partial"
    assert "issues: TimeoutError" in result.errors
    session.refresh(repo)
    assert repo.sync_status == "partial"
    assert repo.sync_error == "issues: TimeoutError"


def test_process_interruption_after_committed_page_leaves_syncing_state(
    session: Session,
) -> None:
    tenant, repo = _seed(session)

    class InterruptedAfterIssuePage(FakeGitHubClient):
        def paginate(
            self, path: str, *, params: dict[str, Any] | None = None
        ) -> Iterator[list[dict[str, Any]]]:
            if path.endswith("/issues"):
                yield [
                    {
                        "id": 81001,
                        "number": 81,
                        "title": "Synthetic interrupted sync",
                        "state": "open",
                        "created_at": "2026-10-01T00:00:00Z",
                        "updated_at": "2026-10-02T00:00:00Z",
                    }
                ]
                raise KeyboardInterrupt("synthetic process interruption")
            yield from super().paginate(path, params=params)

    with pytest.raises(KeyboardInterrupt, match="synthetic process interruption"):
        BackfillService(
            session,
            InterruptedAfterIssuePage(),
            tenant_id=tenant.id,
            repo=repo,
        ).run()

    # Simulate a fresh process/session after the interrupted run: discard any
    # identity-map state before checking what the page commit actually persisted.
    session.rollback()
    session.refresh(repo)
    assert repo.sync_status == "syncing"
    assert repo.sync_started_at is not None
    assert session.exec(select(Issue)).one().number == 81


def test_process_interruption_after_ingestion_before_terminal_status_leaves_syncing(
    session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    tenant, repo = _seed(session)

    def interrupt_after_ingestion(*args: object, **kwargs: object) -> None:
        raise KeyboardInterrupt("synthetic process interruption before terminal status")

    monkeypatch.setattr(backfill_module, "execute_rules", interrupt_after_ingestion)

    with pytest.raises(
        KeyboardInterrupt,
        match="synthetic process interruption before terminal status",
    ):
        BackfillService(session, FakeGitHubClient(), tenant_id=tenant.id, repo=repo).run()

    # Read only the durable state left by the committed ingestion phases.
    session.rollback()
    session.refresh(repo)
    assert repo.sync_status == "syncing"
    assert repo.last_synced_at is not None
    assert session.exec(select(Issue)).one().number == 7


class IssuePages(FakeGitHubClient):
    def __init__(self, *pages: list[dict[str, Any]]) -> None:
        super().__init__()
        self.pages = pages

    def paginate(
        self, path: str, *, params: dict[str, Any] | None = None
    ) -> Iterator[list[dict[str, Any]]]:
        if path.endswith("/issues"):
            yield from self.pages


def test_title_handles_survive_only_committed_pages(session: Session) -> None:
    tenant, repo = _seed(session)
    a = {"id": 1, "number": 1, "title": "First"}
    b = {"id": 2, "number": 2, "title": "Second"}

    def sync(*pages: list[dict[str, Any]]) -> backfill_module.BackfillResult:
        return BackfillService(session, IssuePages(*pages), tenant_id=tenant.id, repo=repo).run()

    assert sync([a, b]).issue_title_undo_handles == []
    changed = dict(a, title="Changed")
    second = dict(b, title="Changed too")
    partial = sync([changed], [second, {"number": 3}])
    assert partial.status == "partial"
    first, other = session.exec(select(Issue).order_by(Issue.number)).all()
    assert partial.issue_title_undo_handles == [
        {"issue_id": str(first.id), "issue_number": 1, "sync_id": str(first.title_change_sync_id)}
    ]
    assert (first.title, first.previous_title) == ("Changed", "First")
    assert (other.title, other.previous_title, other.title_change_sync_id) == ("Second", None, None)
    token = first.title_change_sync_id
    retry = sync([changed, second])
    assert retry.status == "ready"
    assert [h["issue_number"] for h in retry.issue_title_undo_handles] == [2]
    invalid = sync([{"id": 1, "number": 1, "state": "closed"}, {"id": 3, "number": 3}])
    assert invalid.issue_title_undo_handles == []
    assert invalid.status == "partial"
    assert len(session.exec(select(Issue)).all()) == 2
    assert (first.title, first.state, first.title_change_sync_id) == ("Changed", "closed", token)
    for event in session.exec(select(RawEvent)):
        assert "title" not in event.payload_json
        assert event.payload_hash == backfill_module._payload_hash(event.payload_json)


def test_webhook_invalidates_undo_only_on_real_title_change(session: Session) -> None:
    from app.ingestion.processor import process_raw_event

    tenant, repo = _seed(session)
    item = {"id": 1, "number": 1, "title": "Old"}
    for title in ("Old", "New"):
        BackfillService(
            session, IssuePages([dict(item, title=title)]), tenant_id=tenant.id, repo=repo
        ).run()
    issue = session.exec(select(Issue)).one()
    token = issue.title_change_sync_id
    assert token is not None
    for value in ("New", None, " ", "Latest"):
        payload = {"action": "edited", "issue": dict(item, title=value)}
        event = RawEvent(
            tenant_id=tenant.id,
            repo_id=repo.id,
            event_type="issues",
            payload_json=payload,
            payload_hash=backfill_module._payload_hash(payload),
        )
        assert process_raw_event(session, event) == "issue_upserted"
        session.commit()
        if value != "Latest":
            assert (issue.title, issue.previous_title, issue.title_change_sync_id) == (
                "New",
                "Old",
                token,
            )
    assert (issue.title, issue.previous_title, issue.title_change_sync_id) == ("Latest", None, None)


def test_backfill_resync_removes_stale_pr_files(session: Session) -> None:
    tenant, repo = _seed(session)

    class ChangingFilesClient(FakeGitHubClient):
        def __init__(self, file_paths: list[str]) -> None:
            super().__init__()
            self.file_paths = file_paths

        def pull_request_files(self, full_name: str, number: int) -> list[dict[str, object]]:
            if number == 12:
                return [{"path": path, "additions": 5, "deletions": 1} for path in self.file_paths]
            return []

    BackfillService(
        session,
        ChangingFilesClient(["backend/app/main.py", "backend/app/removed.py"]),
        tenant_id=tenant.id,
        repo=repo,
    ).run()
    before = sorted(f.path for f in session.exec(select(PrFile)).all())
    assert before == ["backend/app/main.py", "backend/app/removed.py"]

    BackfillService(
        session,
        ChangingFilesClient(["backend/app/main.py", "backend/app/added.py"]),
        tenant_id=tenant.id,
        repo=repo,
    ).run()
    after = sorted(f.path for f in session.exec(select(PrFile)).all())
    assert after == ["backend/app/added.py", "backend/app/main.py"]
