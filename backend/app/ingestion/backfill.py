"""90-day metadata backfill with idempotent upserts."""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlmodel import Session, select

from app.audit.service import AuditService
from app.core.config import settings
from app.github.allowed_endpoints import strip_payload
from app.ingestion.ai_signal import ai_flag_enabled
from app.ingestion.normalizer import (
    is_pull_request_payload,
    normalize_comment,
    normalize_commit,
    normalize_issue,
    normalize_pull_request,
    normalize_review,
)
from app.ingestion.privacy import (
    WithdrawalFilter,
    canonical_payload_hash,
    load_withdrawal_filter,
    redact_payload_for_withdrawal,
)
from app.models import (
    Comment,
    Commit,
    Issue,
    PrFile,
    PullRequest,
    RawEvent,
    Repository,
    Review,
    SyncCursor,
    utcnow,
)
from app.rules.runner import execute_rules


@dataclass
class BackfillResult:
    status: str
    counts: dict[str, int] = field(default_factory=dict)
    errors: list[str] = field(default_factory=list)


class BackfillService:
    """Fetch metadata pages and persist them without content payloads."""

    def __init__(
        self,
        session: Session,
        client: Any,
        *,
        tenant_id: uuid.UUID,
        repo: Repository,
        audit: AuditService | None = None,
    ) -> None:
        self.session = session
        self.client = client
        self.tenant_id = tenant_id
        self.repo = repo
        self.audit = audit or AuditService()
        self.counts: dict[str, int] = {
            "issues": 0,
            "pull_requests": 0,
            "pr_files": 0,
            "reviews": 0,
            "comments": 0,
            "commits": 0,
            "pr_commits_linked": 0,
        }
        self.errors: list[str] = []

    def _ai_enabled(self) -> bool:
        """ADR-013 gate, evaluated fresh per locked write batch (unanimous consent (c))."""
        return ai_flag_enabled(self.session, self.tenant_id)

    def _current_withdrawal_filter(self) -> WithdrawalFilter:
        """Lock tenant members in ascending id order and reload withdrawal state."""
        return load_withdrawal_filter(
            self.session, self.tenant_id, lock_members=True
        )

    def run(self, *, days: int | None = None) -> BackfillResult:
        since = utcnow() - timedelta(days=days or settings.backfill_days)
        self.repo.sync_status = "syncing"
        self.repo.sync_error = None
        self.session.add(self.repo)
        self.session.flush()

        issue_numbers: set[int] = set()
        pr_numbers: set[int] = set()

        try:
            issue_numbers = self._ingest_issues(since)
            self.session.commit()
        except Exception as exc:  # noqa: BLE001 - isolate partial failures
            self.session.rollback()
            self.errors.append(f"issues: {type(exc).__name__}")

        try:
            pr_numbers = self._ingest_pull_requests(since)
            self.session.commit()
        except Exception as exc:  # noqa: BLE001 - isolate partial failures
            self.session.rollback()
            self.errors.append(f"pull_requests: {type(exc).__name__}")

        for number in sorted(pr_numbers):
            try:
                self._ingest_pr_files(number)
                self.session.commit()
            except Exception as exc:  # noqa: BLE001 - isolate partial failures
                self.session.rollback()
                self.errors.append(f"pr_files {number}: {type(exc).__name__}")

        for number in sorted(issue_numbers | pr_numbers):
            try:
                self._ingest_reviews(number) if number in pr_numbers else None
                self._ingest_comments(number)
                self.session.commit()
            except Exception as exc:  # noqa: BLE001 - isolate partial failures
                self.session.rollback()
                self.errors.append(f"comments/reviews {number}: {type(exc).__name__}")

        try:
            self._ingest_commits(since)
            self.session.commit()
        except Exception as exc:  # noqa: BLE001 - isolate partial failures
            self.session.rollback()
            self.errors.append(f"commits: {type(exc).__name__}")

        for number in sorted(pr_numbers):
            try:
                self._ingest_pr_commits(number)
                self.session.commit()
            except Exception as exc:  # noqa: BLE001 - isolate partial failures
                self.session.rollback()
                self.errors.append(f"pr_commits {number}: {type(exc).__name__}")

        self.repo.last_synced_at = utcnow()
        self.session.add(self.repo)
        self.session.commit()
        # Hook: recompute findings from the freshly synced facts. Rule
        # failures are isolated so a finished sync still reports its data.
        _result, rule_error = execute_rules(self.session, self.tenant_id)
        if rule_error is not None:
            self.errors.append(rule_error)
        if self.errors and any(self.counts.values()):
            self.repo.sync_status = "partial"
            self.repo.sync_error = "; ".join(self.errors)[:1000]
        elif self.errors:
            self.repo.sync_status = "error"
            self.repo.sync_error = "; ".join(self.errors)[:1000]
        else:
            self.repo.sync_status = "ready"
            self.repo.sync_error = None
        self.session.add(self.repo)
        self.session.commit()
        return BackfillResult(status=self.repo.sync_status, counts=self.counts, errors=self.errors)

    def _ingest_issues(self, since: datetime) -> set[int]:
        numbers: set[int] = set()
        for page in self.client.paginate(
            f"/repos/{self.repo.full_name}/issues",
            params={
                "state": "all",
                "since": since.isoformat(),
                "per_page": 100,
                "sort": "updated",
                "direction": "desc",
            },
        ):
            wf = self._current_withdrawal_filter()
            for item in page:
                if is_pull_request_payload(item):
                    continue
                data = normalize_issue(
                    item,
                    tenant_id=self.tenant_id,
                    repo_id=self.repo.id,
                    withdrawal_filter=wf,
                )
                self._upsert_issue(data)
                numbers.add(data["number"])
                self.counts["issues"] += 1
                self._store_raw_event("backfill.issue", item, wf=wf)
            self._audit("issues", len(page))
        self._touch_cursor("issues")
        return numbers

    def _ingest_pull_requests(self, since: datetime) -> set[int]:
        numbers: set[int] = set()
        for page in self.client.paginate(
            f"/repos/{self.repo.full_name}/pulls",
            params={
                "state": "all",
                "sort": "updated",
                "direction": "desc",
                "per_page": 100,
            },
        ):
            wf = self._current_withdrawal_filter()
            ai_on = self._ai_enabled()
            for item in page:
                updated = item.get("updated_at")
                if updated and _parse(updated) < since:
                    continue
                data = normalize_pull_request(
                    item,
                    tenant_id=self.tenant_id,
                    repo_id=self.repo.id,
                    withdrawal_filter=wf,
                )
                if not ai_on:
                    data["ai_signal"] = False
                    data["ai_signal_reason"] = None
                self._upsert_pull_request(data)
                numbers.add(data["number"])
                self.counts["pull_requests"] += 1
                self._store_raw_event("backfill.pull_request", item, wf=wf)
            self._audit("pull_requests", len(page))
        self._touch_cursor("pull_requests")
        return numbers

    def _ingest_pr_files(self, number: int) -> None:
        """Store GraphQL file metadata (path + churn) for one PR.

        Clients without GraphQL support skip silently: file paths are an
        optional enrichment (FR-26), never a sync blocker.
        """
        fetch = getattr(self.client, "pull_request_files", None)
        if fetch is None:
            return
        pr = self._get_pr(number)
        if pr is None:
            return
        files = fetch(self.repo.full_name, number)
        for item in files:
            path = str(item.get("path") or "")[:1024]
            if not path:
                continue
            data = {
                "tenant_id": self.tenant_id,
                "repo_id": self.repo.id,
                "pr_id": pr.id,
                "path": path,
                "additions": int(item.get("additions") or 0),
                "deletions": int(item.get("deletions") or 0),
            }
            _upsert(
                self.session,
                PrFile,
                PrFile.pr_id == pr.id,
                PrFile.path == path,
                data=data,
            )
            self.counts["pr_files"] += 1
        self._store_raw_event(
            "backfill.pull_request_file", {"number": number, "files": files}
        )

    def _ingest_reviews(self, number: int) -> None:
        for page in self.client.paginate(
            f"/repos/{self.repo.full_name}/pulls/{number}/reviews",
            params={"per_page": 100},
        ):
            pr = self._get_pr(number)
            if pr is None:
                return
            wf = self._current_withdrawal_filter()
            for item in page:
                data = normalize_review(
                    item,
                    tenant_id=self.tenant_id,
                    pr_id=pr.id,
                    withdrawal_filter=wf,
                )
                self._upsert_review(data)
                self.counts["reviews"] += 1
                self._store_raw_event("backfill.review", item, wf=wf)

    def _ingest_comments(self, number: int) -> None:
        for page in self.client.paginate(
            f"/repos/{self.repo.full_name}/issues/{number}/comments",
            params={"per_page": 100},
        ):
            wf = self._current_withdrawal_filter()
            for item in page:
                data = normalize_comment(
                    item,
                    tenant_id=self.tenant_id,
                    repo_id=self.repo.id,
                    parent_type="pr" if self._get_pr(number) else "issue",
                    parent_id=number,
                    withdrawal_filter=wf,
                )
                self._upsert_comment(data)
                self.counts["comments"] += 1
                self._store_raw_event("backfill.comment", item, wf=wf)

    def _ingest_commits(self, since: datetime) -> None:
        for page in self.client.paginate(
            f"/repos/{self.repo.full_name}/commits",
            params={"since": since.isoformat(), "per_page": 100},
        ):
            wf = self._current_withdrawal_filter()
            ai_on = self._ai_enabled()
            for item in page:
                data = normalize_commit(
                    item,
                    tenant_id=self.tenant_id,
                    repo_id=self.repo.id,
                    withdrawal_filter=wf,
                )
                if not ai_on:
                    data["ai_coauthored"] = False
                self._upsert_commit(data)
                if data["ai_coauthored"]:
                    self._apply_trailer_signal(data["sha"])
                self.counts["commits"] += 1
                self._store_raw_event("backfill.commit", item, wf=wf)
            self._audit("commits", len(page))
        self._touch_cursor("commits")

    def _ingest_pr_commits(self, number: int) -> None:
        """Link PR commits to their PR and backfill real PR size fields.

        Fetch size and commit pages BEFORE acquiring tenant member locks or
        mutating ``pr`` (prevents PullRequest -> Member lock-order inversions,
        including via SQLAlchemy implicit autoflush).
        """
        pr = self._get_pr(number)
        if pr is None:
            return
        pr_id = pr.id
        size: dict[str, Any] | None = None
        size_fetch = getattr(self.client, "pull_request_size", None)
        if size_fetch is not None:
            size = size_fetch(self.repo.full_name, number)
        pages = list(
            self.client.paginate(
                f"/repos/{self.repo.full_name}/pulls/{number}/commits",
                params={"per_page": 100},
            )
        )

        # Acquire tenant Member locks FIRST before mutating PullRequest or Commit.
        wf = self._current_withdrawal_filter()
        ai_on = self._ai_enabled()
        pr = self.session.exec(
            select(PullRequest)
            .where(PullRequest.id == pr_id)
            .execution_options(populate_existing=True)
        ).first()
        if pr is None:
            return
        if size:
            for size_field in ("additions", "deletions"):
                value = size.get(size_field)
                if isinstance(value, int):
                    setattr(pr, size_field, value)
            changed = size.get("changedFiles")
            if isinstance(changed, int):
                pr.changed_files = changed
            self.session.add(pr)
        linked_shas: list[str] = []
        any_trailer = False
        for page in pages:
            for item in page:
                data = normalize_commit(
                    item,
                    tenant_id=self.tenant_id,
                    repo_id=self.repo.id,
                    withdrawal_filter=wf,
                )
                data["pr_id"] = pr.id
                if data.get("ai_coauthored"):
                    any_trailer = True
                if not ai_on:
                    data["ai_coauthored"] = False
                self._upsert_commit(data)
                linked_shas.append(data["sha"])
                self.counts["pr_commits_linked"] += 1
        if any_trailer and ai_on and not pr.ai_signal:
            pr.ai_signal = True
            pr.ai_signal_reason = "trailer"
            self.session.add(pr)
        self._store_raw_event(
            "backfill.pull_request_commits",
            {"number": number, "commit_shas": linked_shas},
        )

    def _apply_trailer_signal(self, sha: str) -> None:
        """A head commit with a Co-authored-by trailer flags its PR.

        Existing bot/branch_prefix reasons win (stronger evidence);
        trailer only fills PRs with no signal yet.
        """
        pr = self.session.exec(
            select(PullRequest).where(
                PullRequest.repo_id == self.repo.id,
                PullRequest.head_sha == sha,
            )
        ).first()
        if pr is not None and not pr.ai_signal:
            pr.ai_signal = True
            pr.ai_signal_reason = "trailer"
            self.session.add(pr)
            self.session.flush()

    def _upsert_issue(self, data: dict[str, Any]) -> Issue:
        if data.get("closed_by_login") is None:
            # Keep closer attribution already recorded from a webhook; the
            # backfill issue list may omit `closed_by`.
            existing = self.session.exec(
                select(Issue).where(
                    Issue.repo_id == self.repo.id,
                    Issue.github_id == data["github_id"],
                )
            ).first()
            if existing is not None and existing.closed_by_login:
                data = {k: v for k, v in data.items() if k != "closed_by_login"}
        return _upsert(
            self.session,
            Issue,
            Issue.repo_id == self.repo.id,
            Issue.github_id == data["github_id"],
            data=data,
        )

    def _upsert_pull_request(self, data: dict[str, Any]) -> PullRequest:
        return _upsert(
            self.session,
            PullRequest,
            PullRequest.repo_id == self.repo.id,
            PullRequest.github_id == data["github_id"],
            data=data,
        )

    def _upsert_review(self, data: dict[str, Any]) -> Review:
        return _upsert(
            self.session,
            Review,
            Review.pr_id == data["pr_id"],
            Review.github_id == data["github_id"],
            data=data,
        )

    def _upsert_comment(self, data: dict[str, Any]) -> Comment:
        return _upsert(
            self.session,
            Comment,
            Comment.repo_id == self.repo.id,
            Comment.github_id == data["github_id"],
            data=data,
        )

    def _upsert_commit(self, data: dict[str, Any]) -> Commit:
        return _upsert(
            self.session,
            Commit,
            Commit.repo_id == self.repo.id,
            Commit.sha == data["sha"],
            data=data,
        )

    def _get_pr(self, number: int) -> PullRequest | None:
        return self.session.exec(
            select(PullRequest).where(
                PullRequest.repo_id == self.repo.id,
                PullRequest.number == number,
            )
        ).first()

    def _store_raw_event(
        self,
        event_type: str,
        payload: dict[str, Any],
        *,
        wf: WithdrawalFilter | None = None,
    ) -> None:
        clean, _ = strip_payload(payload)
        if wf is not None and not wf.is_empty:
            clean, _ = redact_payload_for_withdrawal(clean, wf)
        event = RawEvent(
            tenant_id=self.tenant_id,
            repo_id=self.repo.id,
            event_type=event_type,
            payload_json=clean,
            payload_hash=canonical_payload_hash(clean),
        )
        self.session.add(event)

    def _audit(self, resource: str, count: int) -> None:
        self.audit.append(
            self.session,
            tenant_id=self.tenant_id,
            actor_id="system:backfill",
            action="github.backfill",
            resource=f"{self.repo.full_name}/{resource}",
            request_payload={"resource": resource, "page_items": count},
        )

    def _touch_cursor(self, resource: str) -> None:
        cursor = self.session.exec(
            select(SyncCursor).where(
                SyncCursor.repo_id == self.repo.id,
                SyncCursor.resource == resource,
            )
        ).first()
        if cursor is None:
            cursor = SyncCursor(repo_id=self.repo.id, resource=resource)
        cursor.cursor = None
        cursor.last_synced_at = utcnow()
        self.session.add(cursor)


def _parse(value: str) -> datetime:
    parsed = datetime.fromisoformat(value)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    return parsed.astimezone(UTC)


def _upsert(session: Session, model: Any, *conditions: Any, data: dict[str, Any]) -> Any:
    existing = session.exec(select(model).where(*conditions)).first()
    if existing is None:
        existing = model(**data)
        session.add(existing)
        session.flush()
        return existing
    for key, value in data.items():
        setattr(existing, key, value)
    session.add(existing)
    session.flush()
    return existing


