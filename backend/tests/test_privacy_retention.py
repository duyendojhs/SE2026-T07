"""Adversarial end-to-end checks for metadata-only GitHub ingestion."""

from __future__ import annotations

import hashlib
import hmac
import json
import logging
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session, select

from app.core.config import settings
from app.github.allowed_endpoints import BANNED_KEYS
from app.github.app_auth import GitHubAPIError
from app.github.client import GitHubClient
from app.ingestion.backfill import BackfillService
from app.ingestion.normalizer import normalize_comment, normalize_commit
from app.models import (
    AuditLog,
    Comment,
    Commit,
    Consent,
    Installation,
    Issue,
    Member,
    PrFile,
    PullRequest,
    RawEvent,
    Repository,
    Review,
    Tenant,
)

FORBIDDEN_VALUES = (
    "INVENTED_BODY_SENTINEL_7F31",
    "INVENTED_PATCH_SENTINEL_3B92",
    "INVENTED_DIFF_SENTINEL_17C4",
    "INVENTED_DIFF_HUNK_SENTINEL_A815",
    "INVENTED_COMMENT_BODY_SENTINEL_8C26",
    "INVENTED_COMMIT_BODY_SENTINEL_9D37",
    "INVENTED_NESTED_DIFF_SENTINEL_2E48",
    "INVENTED_PRIVATE_KEY_SENTINEL_3F59",
    "INVENTED_FULL_COMMIT_MESSAGE_SENTINEL_4A60",
    "INVENTED_ACCESS_TOKEN_SENTINEL_5B71",
    "INVENTED_AUTHORIZATION_SENTINEL_6C82",
    "INVENTED_TOKEN_SENTINEL_7D93",
    "INVENTED_REFRESH_TOKEN_SENTINEL_8EA4",
    "INVENTED_CLIENT_SECRET_SENTINEL_9FB5",
    "INVENTED_PASSWORD_SENTINEL_A0C6",
    "INVENTED_SECRET_SENTINEL_B1D7",
    "INVENTED_CONTENT_SENTINEL_D3F9",
    "INVENTED_RAW_CONTENT_SENTINEL_E410",
    "ISSUE_BODY_SENTINEL_31A0",
    "ISSUE_PATCH_SENTINEL_42B1",
    "ISSUE_DIFF_SENTINEL_53C2",
    "ISSUE_HUNK_SENTINEL_64D3",
    "PR_BODY_SENTINEL_75E4",
    "REVIEW_BODY_SENTINEL_86F5",
    "COMMENT_BODY_SENTINEL_97A6",
    "COMMIT_BODY_SENTINEL_A8B7",
    "COMMIT_TRAILER_SENTINEL_B9C8",
    "FILE_PATCH_SENTINEL_C0D9",
    "NESTED_SECRET_SENTINEL_D1E0",
    "ERROR_BODY_SENTINEL_E2F1",
    "LOG_NEGATIVE_CONTROL_SENTINEL_F3A2",
)


def _keys(value: Any) -> set[str]:
    if isinstance(value, dict):
        return {str(k).casefold() for k in value} | set().union(
            *(_keys(v) for v in value.values()), set()
        )
    if isinstance(value, (list, tuple)):
        return set().union(*(_keys(v) for v in value), set())
    return set()


def _strings(value: Any) -> list[str]:
    if isinstance(value, dict):
        return [s for pair in value.items() for s in _strings(pair)]
    if isinstance(value, (list, tuple)):
        return [s for item in value for s in _strings(item)]
    return [value] if isinstance(value, str) else []


def _assert_clean(value: Any, *, allowed: tuple[str, ...] = ()) -> None:
    forbidden_keys = _keys(value) & BANNED_KEYS
    assert not forbidden_keys, f"forbidden database keys persisted: {sorted(forbidden_keys)}"
    encoded_values = "\n".join(_strings(value))
    leaked = [marker for marker in FORBIDDEN_VALUES if marker in encoded_values]
    assert not leaked, f"forbidden database sentinels persisted: {leaked}"
    assert all(marker in encoded_values for marker in allowed)


def _assert_logs_clean(records: list[logging.LogRecord]) -> None:
    standard = {
        "name",
        "msg",
        "args",
        "levelname",
        "levelno",
        "pathname",
        "filename",
        "module",
        "exc_info",
        "exc_text",
        "stack_info",
        "lineno",
        "funcName",
        "created",
        "msecs",
        "relativeCreated",
        "thread",
        "threadName",
        "processName",
        "process",
        "taskName",
        "message",
    }
    for record in records:
        rendered = record.getMessage()
        leaked = [marker for marker in FORBIDDEN_VALUES if marker in rendered]
        assert not leaked, f"forbidden log sentinels emitted: {leaked}"
        structured = {
            "msg": record.msg,
            "args": record.args,
            "extras": {key: value for key, value in record.__dict__.items() if key not in standard},
        }
        forbidden_keys = _keys(structured) & BANNED_KEYS
        assert not forbidden_keys, f"forbidden log fields emitted: {sorted(forbidden_keys)}"
        serialized = "\n".join(_strings(structured))
        leaked = [marker for marker in FORBIDDEN_VALUES if marker in serialized]
        assert not leaked, f"forbidden log sentinels emitted: {leaked}"


def _seed(session: Session) -> tuple[Tenant, Repository]:
    tenant = Tenant(slug="privacy-adversarial", name="Privacy Adversarial")
    session.add(tenant)
    session.commit()
    installation = Installation(
        tenant_id=tenant.id, installation_id=1777, account_login="fixture-account"
    )
    session.add(installation)
    session.commit()
    repo = Repository(
        tenant_id=tenant.id,
        installation_id=installation.id,
        github_id=1888,
        full_name="fixture-account/privacy-test",
    )
    session.add(repo)
    session.commit()
    member = Member(tenant_id=tenant.id, github_id=1999, login="synthetic-author")
    session.add(member)
    session.commit()
    session.add(Consent(tenant_id=tenant.id, member_id=member.id, scope_item="ai_signal"))
    session.commit()
    return tenant, repo


def test_real_backfill_persists_metadata_only_and_emits_no_payload_logs(
    session: Session, caplog: pytest.LogCaptureFixture
) -> None:
    tenant, repo = _seed(session)
    for gh_id, login in (
        (2001, "alice"),
        (2002, "bob"),
        (2003, "reviewer"),
        (2004, "commenter"),
    ):
        m = Member(tenant_id=tenant.id, github_id=gh_id, login=login, role="member", active=True)
        session.add(m)
        session.flush()
        session.add(Consent(tenant_id=tenant.id, member_id=m.id, scope_item="ingestion"))
        session.add(Consent(tenant_id=tenant.id, member_id=m.id, scope_item="ai_signal"))
    session.commit()
    subject = "ALLOWED_SUBJECT_" + "S" * 220
    commit_message = (
        subject + "\n\nCOMMIT_BODY_SENTINEL_A8B7\n"
        "Co-authored-by: Synthetic Agent <COMMIT_TRAILER_SENTINEL_B9C8>"
    )
    responses: dict[str, Any] = {
        "/issues": [
            {
                "id": 1001,
                "number": 7,
                "title": "Kept issue title",
                "state": "open",
                "body": FORBIDDEN_VALUES[0],
                "patch": FORBIDDEN_VALUES[1],
                "diff": FORBIDDEN_VALUES[2],
                "diff_hunk": FORBIDDEN_VALUES[3],
                "Authorization": "Bearer NESTED_SECRET_SENTINEL_D1E0",
                "nested": [{"BoDy": FORBIDDEN_VALUES[4]}],
                "user": {"login": "alice"},
                "assignees": [{"login": "bob"}],
                "labels": [{"name": "bug"}],
                "created_at": "2026-10-01T00:00:00Z",
                "updated_at": "2026-10-02T00:00:00Z",
            }
        ],
        "/pulls": [
            {
                "id": 2001,
                "number": 12,
                "title": "Kept PR title",
                "state": "open",
                "body": FORBIDDEN_VALUES[4],
                "diff": FORBIDDEN_VALUES[2],
                "draft": False,
                "additions": 8,
                "deletions": 2,
                "changed_files": 1,
                "user": {"login": "alice"},
                "base": {"ref": "main"},
                "head": {"sha": "c" * 40, "ref": "feature/test"},
                "created_at": "2026-10-01T00:00:00Z",
                "updated_at": "2026-10-02T00:00:00Z",
            }
        ],
        "/pulls/12/reviews": [
            {
                "id": 3001,
                "state": "APPROVED",
                "body": FORBIDDEN_VALUES[5],
                "user": {"login": "reviewer"},
                "submitted_at": "2026-10-02T00:00:00Z",
                "diff_hunk": FORBIDDEN_VALUES[3],
            }
        ],
        "/issues/7/comments": [
            {
                "id": 4001,
                "body": "ordinary " + FORBIDDEN_VALUES[6],
                "user": {"login": "commenter"},
                "created_at": "2026-10-02T00:00:00Z",
                "updated_at": "2026-10-02T00:00:00Z",
            }
        ],
        "/issues/12/comments": [
            {
                "id": 4002,
                "body": "```py\n" + FORBIDDEN_VALUES[6] + "\n```",
                "user": {"login": "commenter"},
                "created_at": "2026-10-02T00:00:00Z",
                "updated_at": "2026-10-02T00:00:00Z",
            }
        ],
        "/commits": [
            {
                "sha": "c" * 40,
                "author": {"login": "alice"},
                "commit": {
                    "message": commit_message,
                    "author": {"name": "Alice", "date": "2026-10-02T00:00:00Z"},
                },
            }
        ],
    }

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/graphql":
            return httpx.Response(
                200,
                json={
                    "data": {
                        "repository": {
                            "pullRequest": {
                                "files": {
                                    "nodes": [
                                        {
                                            "path": "src/synthetic.py",
                                            "additions": 8,
                                            "deletions": 2,
                                            "patch": "FILE_PATCH_SENTINEL_C0D9",
                                            "DIFF": FORBIDDEN_VALUES[2],
                                            "nested": [{"comment_body": FORBIDDEN_VALUES[6]}],
                                        }
                                    ],
                                    "pageInfo": {"hasNextPage": False, "endCursor": None},
                                }
                            }
                        }
                    }
                },
            )
        for suffix, payload in responses.items():
            if request.url.path.endswith(suffix):
                return httpx.Response(200, json=payload)
        return httpx.Response(200, json=[])

    client = GitHubClient(
        token_provider=lambda: "synthetic-token",
        base_url="https://api.synthetic.invalid",
        transport=httpx.MockTransport(handler),
        sleep=lambda _delay: None,
    )
    caplog.set_level(logging.DEBUG)
    result = BackfillService(session, client, tenant_id=tenant.id, repo=repo).run()
    client.close()

    assert result.status == "ready"
    assert result.counts == {
        "issues": 1,
        "pull_requests": 1,
        "pr_files": 1,
        "reviews": 1,
        "comments": 2,
        "commits": 1,
        "pr_commits_linked": 1,
    }
    issue = session.exec(select(Issue)).one()
    pr = session.exec(select(PullRequest)).one()
    review = session.exec(select(Review)).one()
    comments = session.exec(select(Comment).order_by(Comment.github_id)).all()
    commit = session.exec(select(Commit)).one()
    files = session.exec(select(PrFile)).all()
    events = session.exec(select(RawEvent)).all()
    audits = session.exec(select(AuditLog)).all()
    rows = [issue, pr, review, *comments, commit, *files, *events, *audits]
    _assert_clean([row.model_dump(mode="json") for row in rows], allowed=(subject[:200],))
    assert (issue.title, issue.state, issue.author_login, issue.labels) == (
        "Kept issue title",
        "open",
        "alice",
        ["bug"],
    )
    assert (pr.title, pr.additions, pr.deletions, pr.changed_files) == ("Kept PR title", 8, 2, 1)
    assert (review.state, review.reviewer_login) == ("APPROVED", "reviewer")
    ordinary = next(row for row in comments if row.github_id == 4001)
    code = next(row for row in comments if row.github_id == 4002)
    assert (ordinary.body_length, ordinary.has_code_block) == (
        len("ordinary " + FORBIDDEN_VALUES[6]),
        False,
    )
    assert (code.body_length, code.has_code_block) == (
        len("```py\n" + FORBIDDEN_VALUES[6] + "\n```"),
        True,
    )
    assert commit.message_subject == subject[:200]
    assert commit.ai_coauthored is True
    assert (files[0].path, files[0].additions, files[0].deletions) == ("src/synthetic.py", 8, 2)
    assert len(events) >= 7 and len(audits) >= 3
    assert "commit_body" not in json.dumps([event.payload_json for event in events]).lower()
    assert any(
        record.name == "httpx" and record.levelno == logging.INFO for record in caplog.records
    )
    _assert_logs_clean(caplog.records)


def test_signed_adversarial_webhook_persists_sanitized_event_and_issue(
    client: TestClient,
    session: Session,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    tenant, _repo = _seed(session)
    installation = Installation(
        tenant_id=tenant.id, installation_id=777, account_login="fixture-account"
    )
    session.add(installation)
    session.commit()
    repo = Repository(
        tenant_id=tenant.id,
        installation_id=installation.id,
        github_id=888,
        full_name="duyendojhs/SE2026-T07",
    )
    session.add(repo)
    session.commit()
    fixture = json.loads(
        (Path(__file__).parent / "fixtures/adversarial/webhook_content.json").read_text(
            encoding="utf-8"
        )
    )
    secret = "synthetic-webhook-secret"
    raw = json.dumps(fixture["payload"]).encode()
    signature = "sha256=" + hmac.new(secret.encode(), raw, hashlib.sha256).hexdigest()
    monkeypatch.setattr(settings, "github_webhook_secret", secret)

    async def inline(_delivery: str) -> bool:
        return False

    monkeypatch.setattr("app.api.webhooks.enqueue_webhook_event", inline)
    caplog.set_level(logging.DEBUG)
    response = client.post(
        "/api/v1/webhooks/github",
        content=raw,
        headers={
            "X-GitHub-Event": fixture["event"],
            "X-GitHub-Delivery": fixture["delivery"],
            "X-Hub-Signature-256": signature,
        },
    )

    assert response.status_code == 202
    event = session.exec(select(RawEvent)).one()
    issue = session.exec(select(Issue).where(Issue.github_id == 4999)).one()
    audits = session.exec(select(AuditLog)).all()
    assert (event.event_type, event.repo_id, issue.number, issue.title) == (
        "issues",
        repo.id,
        99,
        "Synthetic privacy test",
    )
    assert any(
        record.name == "httpx" and record.levelno == logging.INFO for record in caplog.records
    )
    _assert_clean(
        [
            event.model_dump(mode="json"),
            issue.model_dump(mode="json"),
            *(row.model_dump(mode="json") for row in audits),
        ]
    )
    _assert_logs_clean(caplog.records)
    bad_signature = client.post(
        "/api/v1/webhooks/github",
        content=raw,
        headers={
            "X-GitHub-Event": fixture["event"],
            "X-GitHub-Delivery": "invalid-signature",
            "X-Hub-Signature-256": "sha256=invalid",
        },
    )
    assert bad_signature.status_code == 401
    malformed = b"{ synthetic malformed json"
    malformed_signature = (
        "sha256=" + hmac.new(secret.encode(), malformed, hashlib.sha256).hexdigest()
    )
    malformed_response = client.post(
        "/api/v1/webhooks/github",
        content=malformed,
        headers={
            "X-GitHub-Event": fixture["event"],
            "X-GitHub-Delivery": "malformed-json",
            "X-Hub-Signature-256": malformed_signature,
        },
    )
    assert malformed_response.status_code == 400
    _assert_logs_clean(caplog.records)


def test_log_privacy_detector_negative_control(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.WARNING)
    marker = "LOG_NEGATIVE_CONTROL_SENTINEL_F3A2"
    logging.getLogger("privacy.negative-control").warning(
        "synthetic payload=%s",
        {
            "body": marker,
        },
    )
    assert any(marker in record.getMessage() for record in caplog.records)
    with pytest.raises(AssertionError):
        _assert_logs_clean(caplog.records)


def test_empty_and_missing_comment_and_commit_content_derives_empty_metadata(
    session: Session,
) -> None:
    tenant, repo = _seed(session)
    comment = normalize_comment(
        {"id": 1}, tenant_id=tenant.id, repo_id=repo.id, parent_type="issue", parent_id=7
    )
    empty = normalize_comment(
        {"id": 2, "body": ""},
        tenant_id=tenant.id,
        repo_id=repo.id,
        parent_type="issue",
        parent_id=7,
    )
    assert (comment["body_length"], comment["has_code_block"]) == (0, False)
    assert (empty["body_length"], empty["has_code_block"]) == (0, False)
    for payload in (
        {"sha": "1", "commit": {}},
        {"sha": "2"},
        {"sha": "3", "commit": {"message": ""}},
    ):
        row = normalize_commit(payload, tenant_id=tenant.id, repo_id=repo.id)
        assert row["message_subject"] == ""
        assert row["ai_coauthored"] is False


def test_api_error_body_is_not_formatted_or_logged(
    caplog: pytest.LogCaptureFixture,
) -> None:
    marker = "ERROR_BODY_SENTINEL_E2F1"

    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(422, json={"message": marker, "body": marker, "patch": marker})

    client = GitHubClient(
        token_provider=lambda: "synthetic-token",
        base_url="https://api.synthetic.invalid",
        transport=httpx.MockTransport(handler),
        sleep=lambda _delay: None,
    )
    caplog.set_level(logging.DEBUG)
    with pytest.raises(GitHubAPIError) as raised:
        client.paginate("/repos/example/project/issues").__next__()
    client.close()
    assert marker not in str(raised.value)
    _assert_logs_clean(caplog.records)
