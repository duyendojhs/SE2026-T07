"""90-day metadata backfill with idempotent upserts."""

from __future__ import annotations

import hashlib
import json
import logging
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any, cast

from sqlmodel import Session, select

from app.audit.service import AuditService
from app.core.config import settings
from app.github.allowed_endpoints import strip_payload, strip_raw_commit_metadata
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
    WithdrawalActorFilter,
    extract_github_user_id,
    is_bot_or_org_actor,
    load_withdrawal_actor_filter,
    redact_commit_roles,
    redact_issue_actors,
    redact_pull_request_actors,
    redact_user_actor,
)
from app.ingestion.sync_lock import (
    SyncOwnershipLostError,
    complete_sync_ownership,
    renew_sync_heartbeat,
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

logger = logging.getLogger(__name__)
_RECONCILE_SHA_CHUNK_SIZE = 100


@dataclass
class BackfillResult:
    status: str
    counts: dict[str, int] = field(default_factory=dict)
    errors: list[str] = field(default_factory=list)
    issue_title_undo_handles: list[dict[str, str | int]] = field(default_factory=list)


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
        owner_token: uuid.UUID | None = None,
    ) -> None:
        self.session = session
        self.client = client
        self.tenant_id = tenant_id
        self.repo = repo
        self.audit = audit or AuditService()
        self.owner_token = owner_token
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
        self._handles: dict[uuid.UUID, dict[str, str | int]] = {}
        self._ai_flag: bool | None = None
        # Lightweight per-run SHA -> role maps so partial payloads cannot
        # restore withdrawn actors and conflicting trusted IDs are preserved
        # without buffering extra full payloads in memory.
        self._withdrawn_commit_roles: dict[str, set[str]] = {}
        self._allowed_commit_roles: dict[str, set[str]] = {}

    def _ai_enabled(self) -> bool:
        """ADR-013 gate, evaluated once per run (unanimous consent (c))."""
        if self._ai_flag is None:
            self._ai_flag = ai_flag_enabled(self.session, self.tenant_id)
        return self._ai_flag

    def _assert_ownership(self, *, last_synced_at: datetime | None = None) -> None:
        if self.owner_token is None:
            return
        renew_sync_heartbeat(
            self.session,
            tenant_id=self.tenant_id,
            repo_id=self.repo.id,
            owner_token=self.owner_token,
            now=utcnow(),
            last_synced_at=last_synced_at,
        )

    def _commit_owned(self, *, last_synced_at: datetime | None = None) -> None:
        self._assert_ownership(last_synced_at=last_synced_at)
        self.session.commit()

    def run(self, *, days: int | None = None) -> BackfillResult:
        self._handles.clear()
        since = utcnow() - timedelta(days=days or settings.backfill_days)
        if self.owner_token is None:
            self.owner_token = uuid.uuid4()
            started_now = utcnow()
            self.repo.sync_status = "syncing"
            self.repo.sync_started_at = started_now
            self.repo.sync_heartbeat_at = started_now
            self.repo.sync_owner_token = self.owner_token
            self.repo.sync_error = None
            self.session.add(self.repo)
            self.session.flush()
            self.session.commit()

        issue_numbers: set[int] = set()
        pr_numbers: set[int] = set()

        try:
            issue_numbers = self._ingest_issues(since)
            self._commit_owned()
        except SyncOwnershipLostError:
            raise
        except Exception as exc:  # noqa: BLE001 - isolate partial failures
            self.session.rollback()
            self.errors.append(f"issues: {type(exc).__name__}")

        try:
            pr_numbers = self._ingest_pull_requests(since)
            self._commit_owned()
        except SyncOwnershipLostError:
            raise
        except Exception as exc:  # noqa: BLE001 - isolate partial failures
            self.session.rollback()
            self.errors.append(f"pull_requests: {type(exc).__name__}")

        for number in sorted(pr_numbers):
            try:
                self._ingest_pr_files(number)
                self._commit_owned()
            except SyncOwnershipLostError:
                raise
            except Exception as exc:  # noqa: BLE001 - isolate partial failures
                self.session.rollback()
                self.errors.append(f"pr_files {number}: {type(exc).__name__}")

        for number in sorted(issue_numbers | pr_numbers):
            try:
                self._ingest_reviews(number) if number in pr_numbers else None
                self._ingest_comments(number)
                self._commit_owned()
            except SyncOwnershipLostError:
                raise
            except Exception as exc:  # noqa: BLE001 - isolate partial failures
                self.session.rollback()
                self.errors.append(f"comments/reviews {number}: {type(exc).__name__}")

        try:
            self._ingest_commits(since)
            self._commit_owned()
        except SyncOwnershipLostError:
            raise
        except Exception as exc:  # noqa: BLE001 - isolate partial failures
            self.session.rollback()
            self.errors.append(f"commits: {type(exc).__name__}")

        for number in sorted(pr_numbers):
            try:
                self._ingest_pr_commits(number)
                self._commit_owned()
            except SyncOwnershipLostError:
                raise
            except Exception as exc:  # noqa: BLE001 - isolate partial failures
                self.session.rollback()
                self.errors.append(f"pr_commits {number}: {type(exc).__name__}")

        # Keep sync ownership (`sync_started_at`, `sync_heartbeat_at`, `sync_owner_token`)
        # held throughout rule recomputation while recording `last_synced_at` (#347).
        self._commit_owned(last_synced_at=utcnow())
        # Hook: recompute findings from the freshly synced facts. Rule
        # failures are isolated so a finished sync still reports its data.
        _result, rule_error = execute_rules(self.session, self.tenant_id)
        if rule_error is not None:
            self.errors.append(rule_error)
        if self.errors and any(self.counts.values()):
            terminal_status = "partial"
            terminal_error: str | None = "; ".join(self.errors)[:1000]
        elif self.errors:
            terminal_status = "error"
            terminal_error = "; ".join(self.errors)[:1000]
        else:
            terminal_status = "ready"
            terminal_error = None
        complete_sync_ownership(
            self.session,
            tenant_id=self.tenant_id,
            repo_id=self.repo.id,
            owner_token=self.owner_token,
            status=terminal_status,
            sync_error=terminal_error,
            last_synced_at=utcnow(),
        )
        self.session.refresh(self.repo)
        return BackfillResult(
            status=terminal_status,
            counts=self.counts,
            errors=self.errors,
            issue_title_undo_handles=list(self._handles.values()),
        )

    def _ingest_issues(self, since: datetime) -> set[int]:
        sync_id = uuid.uuid4()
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
            issue_items = [item for item in page if not is_pull_request_payload(item)]
            github_ids, has_missing_id = _collect_issue_actors(issue_items)
            actor_filter = load_withdrawal_actor_filter(
                self.session,
                self.tenant_id,
                github_ids,
                include_login_fallback=has_missing_id,
            )
            pending: dict[uuid.UUID, dict[str, str | int]] = {}
            page_count = 0
            for item in issue_items:
                safe_item, redacted_fields = redact_issue_actors(item, actor_filter)
                data = normalize_issue(safe_item, tenant_id=self.tenant_id, repo_id=self.repo.id)
                if "title" not in data:
                    self.errors.append(f"issue {data['number']}: invalid title")
                issue = self._upsert_issue(
                    data, sync_id=sync_id, closed_by_redacted="closed_by" in redacted_fields
                )
                self._store_raw_event(
                    "backfill.issue", {k: v for k, v in safe_item.items() if k != "title"}
                )
                if issue is None:
                    continue
                if issue.title_change_sync_id == sync_id:
                    pending[issue.id] = {
                        "issue_id": str(issue.id),
                        "issue_number": issue.number,
                        "sync_id": str(sync_id),
                    }
                numbers.add(data["number"])
                page_count += 1
            self._audit("issues", len(page))
            # Commit per page to bound memory and release privacy locks before
            # the next network pagination fetch.
            self._commit_owned()
            self._handles.update(pending)
            self.counts["issues"] += page_count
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
            page_items = [
                item
                for item in page
                if not ((updated := item.get("updated_at")) and _parse(updated) < since)
            ]
            github_ids, has_missing_id = _collect_pull_request_actors(page_items)
            actor_filter = load_withdrawal_actor_filter(
                self.session,
                self.tenant_id,
                github_ids,
                include_login_fallback=has_missing_id,
            )
            for item in page_items:
                safe_item = redact_pull_request_actors(item, actor_filter)
                data = normalize_pull_request(
                    safe_item, tenant_id=self.tenant_id, repo_id=self.repo.id
                )
                if not self._ai_enabled():
                    data["ai_signal"] = False
                    data["ai_signal_reason"] = None
                self._upsert_pull_request(data)
                numbers.add(data["number"])
                self.counts["pull_requests"] += 1
                self._store_raw_event("backfill.pull_request", safe_item)
            self._audit("pull_requests", len(page))
            # Commit per page to bound memory and release privacy locks before
            # the next network pagination fetch.
            self._commit_owned()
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
        seen_paths: set[str] = set()
        for item in files:
            path = str(item.get("path") or "")[:1024]
            if not path:
                continue
            seen_paths.add(path)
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
        existing_files = self.session.exec(
            select(PrFile).where(
                PrFile.tenant_id == self.tenant_id,
                PrFile.pr_id == pr.id,
            )
        ).all()
        for existing in existing_files:
            if existing.path not in seen_paths:
                self.session.delete(existing)
        self._store_raw_event("backfill.pull_request_file", {"number": number, "files": files})

    def _ingest_reviews(self, number: int) -> None:
        for page in self.client.paginate(
            f"/repos/{self.repo.full_name}/pulls/{number}/reviews",
            params={"per_page": 100},
        ):
            pr = self._get_pr(number)
            if pr is None:
                return
            github_ids, has_missing_id = _collect_user_actors(page)
            actor_filter = load_withdrawal_actor_filter(
                self.session,
                self.tenant_id,
                github_ids,
                include_login_fallback=has_missing_id,
            )
            for item in page:
                safe_item = redact_user_actor(item, actor_filter)
                data = normalize_review(safe_item, tenant_id=self.tenant_id, pr_id=pr.id)
                self._upsert_review(data)
                self.counts["reviews"] += 1
                self._store_raw_event("backfill.review", safe_item)
            # Commit per page to release privacy locks before the next
            # pagination fetch and before fetching comments for this PR.
            self._commit_owned()

    def _ingest_comments(self, number: int) -> None:
        for page in self.client.paginate(
            f"/repos/{self.repo.full_name}/issues/{number}/comments",
            params={"per_page": 100},
        ):
            parent_type = "pr" if self._get_pr(number) else "issue"
            github_ids, has_missing_id = _collect_user_actors(page)
            actor_filter = load_withdrawal_actor_filter(
                self.session,
                self.tenant_id,
                github_ids,
                include_login_fallback=has_missing_id,
            )
            for item in page:
                safe_item = redact_user_actor(item, actor_filter)
                data = normalize_comment(
                    safe_item,
                    tenant_id=self.tenant_id,
                    repo_id=self.repo.id,
                    parent_type=parent_type,
                    parent_id=number,
                )
                self._upsert_comment(data)
                self.counts["comments"] += 1
                self._store_raw_event("backfill.comment", safe_item)
            # Commit per page to release privacy locks before the next
            # pagination fetch and before syncing the next issue/PR number.
            self._commit_owned()

    def _apply_commit_redaction(
        self, item: dict[str, Any], actor_filter: WithdrawalActorFilter
    ) -> tuple[dict[str, Any], str, set[str]]:
        sha = str(item.get("sha") or "")[:64]
        blocked_ids = actor_filter.blocked_github_ids
        proven_withdrawn: set[str] = set()
        proven_allowed: set[str] = set()
        login_withdrawn: set[str] = set()
        for role in ("author", "committer"):
            actor = item.get(role)
            gh_id = extract_github_user_id(actor)
            if gh_id is not None:
                if gh_id in blocked_ids:
                    proven_withdrawn.add(role)
                else:
                    proven_allowed.add(role)
            elif actor_filter.is_actor_withdrawn(actor):
                # Prospective redaction only: never feed untrusted-ID login
                # matches into historical reconciliation or commit clearing.
                login_withdrawn.add(role)
        if sha and proven_allowed:
            self._allowed_commit_roles.setdefault(sha, set()).update(proven_allowed)
        if sha and proven_withdrawn:
            self._withdrawn_commit_roles.setdefault(sha, set()).update(proven_withdrawn)
        effective: set[str] = set(proven_withdrawn) | login_withdrawn
        if sha:
            prior_withdrawn = self._withdrawn_commit_roles.get(sha, set())
            prior_allowed = self._allowed_commit_roles.get(sha, set())
            for role in prior_withdrawn:
                if extract_github_user_id(item.get(role)) is None and role not in prior_allowed:
                    effective.add(role)
            contradictions = proven_withdrawn & prior_allowed
            if contradictions:
                logger.warning(
                    "contradictory commit actor IDs detected (sha_prefix=%s, roles=%s)",
                    sha[:12],
                    ",".join(sorted(contradictions)),
                )
        return redact_commit_roles(item, effective), sha, proven_withdrawn

    def _reconcile_withdrawn_commit_records(
        self, sha_roles: dict[str, set[str]], blocked_ids: set[int]
    ) -> None:
        if not sha_roles:
            return
        all_shas = sorted(sha_roles)
        changed = False
        sha_json_expr = cast(Any, RawEvent.payload_json)["sha"].as_string()
        for offset in range(0, len(all_shas), _RECONCILE_SHA_CHUNK_SIZE):
            chunk = all_shas[offset : offset + _RECONCILE_SHA_CHUNK_SIZE]
            raw_events = self.session.exec(
                select(RawEvent)
                .where(
                    RawEvent.tenant_id == self.tenant_id,
                    RawEvent.repo_id == self.repo.id,
                    RawEvent.event_type == "backfill.commit",
                    sha_json_expr.in_(chunk),
                )
                .order_by(cast(Any, RawEvent.id))
            ).all()
            for raw_ev in raw_events:
                payload = raw_ev.payload_json or {}
                ev_sha = str(payload.get("sha") or "")[:64]
                roles = sha_roles.get(ev_sha)
                if not roles:
                    continue
                redact_for_row: set[str] = set()
                allowed_for_sha = self._allowed_commit_roles.get(ev_sha, set())
                for role in roles:
                    ev_id = extract_github_user_id(payload.get(role))
                    if ev_id is None:
                        if role not in allowed_for_sha:
                            redact_for_row.add(role)
                    elif ev_id in blocked_ids:
                        redact_for_row.add(role)
                    else:
                        self._allowed_commit_roles.setdefault(ev_sha, set()).add(role)
                        logger.warning(
                            "preserving distinct commit actor ID during reconciliation "
                            "(sha_prefix=%s, role=%s)",
                            ev_sha[:12],
                            role,
                        )
                redacted = strip_raw_commit_metadata(redact_commit_roles(payload, redact_for_row))
                if redacted != payload:
                    raw_ev.payload_json = redacted
                    raw_ev.payload_hash = _payload_hash(redacted)
                    self.session.add(raw_ev)
                    changed = True
        if changed:
            self.session.flush()

        author_shas = sorted(
            sha
            for sha, roles in sha_roles.items()
            if "author" in roles and "author" not in self._allowed_commit_roles.get(sha, set())
        )
        commit_changed = False
        for offset in range(0, len(author_shas), _RECONCILE_SHA_CHUNK_SIZE):
            chunk = author_shas[offset : offset + _RECONCILE_SHA_CHUNK_SIZE]
            commits = self.session.exec(
                select(Commit).where(
                    Commit.tenant_id == self.tenant_id,
                    Commit.repo_id == self.repo.id,
                    cast(Any, Commit.sha).in_(chunk),
                )
            ).all()
            for commit_row in commits:
                if commit_row.author_login is not None:
                    commit_row.author_login = None
                    self.session.add(commit_row)
                    commit_changed = True
        if commit_changed:
            self.session.flush()

    def _collect_proven_withdrawn(
        self, pages: list[list[dict[str, Any]]], blocked_ids: set[int]
    ) -> dict[str, set[str]]:
        proven_map: dict[str, set[str]] = {}
        for page in pages:
            for item in page:
                sha = str(item.get("sha") or "")[:64]
                if not sha:
                    continue
                for role in ("author", "committer"):
                    gh_id = extract_github_user_id(item.get(role))
                    if gh_id is None:
                        continue
                    if gh_id in blocked_ids:
                        proven_map.setdefault(sha, set()).add(role)
                    else:
                        self._allowed_commit_roles.setdefault(sha, set()).add(role)
        return proven_map

    def _ingest_commits(self, since: datetime) -> None:
        # Materialize all pages before acquiring tenant/member locks so no
        # database locks are held across network pagination calls.
        pages = [
            list(page)
            for page in self.client.paginate(
                f"/repos/{self.repo.full_name}/commits",
                params={"since": since.isoformat(), "per_page": 100},
            )
        ]
        actor_ids, has_missing_id = _collect_commit_actors(pages)
        actor_filter = load_withdrawal_actor_filter(
            self.session,
            self.tenant_id,
            actor_ids,
            include_login_fallback=has_missing_id,
        )
        blocked_ids = set(actor_filter.blocked_github_ids)
        newly_proven = self._collect_proven_withdrawn(pages, blocked_ids)
        # Reconcile persisted history first so conflicting trusted IDs from
        # prior runs are recorded before _upsert_commit writes this batch.
        self._reconcile_withdrawn_commit_records(newly_proven, blocked_ids)
        for page in pages:
            for item in page:
                has_trusted_author = extract_github_user_id(item.get("author")) is not None
                safe_item, sha, proven_roles = self._apply_commit_redaction(item, actor_filter)
                data = normalize_commit(safe_item, tenant_id=self.tenant_id, repo_id=self.repo.id)
                if not self._ai_enabled():
                    data["ai_coauthored"] = False
                self._upsert_commit(
                    data,
                    has_trusted_author_id=has_trusted_author,
                    author_redacted="author" in proven_roles,
                    sha=sha,
                )
                if data["ai_coauthored"]:
                    self._apply_trailer_signal(data["sha"])
                self.counts["commits"] += 1
                self._store_raw_event("backfill.commit", safe_item)
            self._audit("commits", len(page))
        self._touch_cursor("commits")

    def _ingest_pr_commits(self, number: int) -> None:
        """Link PR commits to their PR and backfill real PR size fields.

        Commit metrics must come from these original PR commits, not the
        single squash commit left on the default branch (#101). The
        ADR-013 gate applies exactly as in `_ingest_commits`.
        """
        pr = self._get_pr(number)
        if pr is None:
            return
        size_fetch = getattr(self.client, "pull_request_size", None)
        size = size_fetch(self.repo.full_name, number) if size_fetch is not None else None
        pages = [
            list(page)
            for page in self.client.paginate(
                f"/repos/{self.repo.full_name}/pulls/{number}/commits",
                params={"per_page": 100},
            )
        ]
        actor_ids, has_missing_id = _collect_commit_actors(pages)
        actor_filter = load_withdrawal_actor_filter(
            self.session,
            self.tenant_id,
            actor_ids,
            include_login_fallback=has_missing_id,
        )
        blocked_ids = set(actor_filter.blocked_github_ids)
        newly_proven = self._collect_proven_withdrawn(pages, blocked_ids)
        self._reconcile_withdrawn_commit_records(newly_proven, blocked_ids)
        if size:
            for size_field in ("additions", "deletions"):
                value = size.get(size_field)
                if isinstance(value, int):
                    setattr(pr, size_field, value)
            changed = size.get("changedFiles")
            if isinstance(changed, int):
                pr.changed_files = changed
            self.session.add(pr)
            self.session.flush()
        linked_shas: list[str] = []
        any_trailer = False
        for page in pages:
            for item in page:
                has_trusted_author = extract_github_user_id(item.get("author")) is not None
                safe_item, sha, proven_roles = self._apply_commit_redaction(item, actor_filter)
                data = normalize_commit(safe_item, tenant_id=self.tenant_id, repo_id=self.repo.id)
                data["pr_id"] = pr.id
                if data.get("ai_coauthored"):
                    any_trailer = True
                if not self._ai_enabled():
                    data["ai_coauthored"] = False
                self._upsert_commit(
                    data,
                    has_trusted_author_id=has_trusted_author,
                    author_redacted="author" in proven_roles,
                    sha=sha,
                )
                linked_shas.append(data["sha"])
                self.counts["pr_commits_linked"] += 1
        if any_trailer and self._ai_enabled() and not pr.ai_signal:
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

    def _upsert_issue(
        self,
        data: dict[str, Any],
        *,
        sync_id: uuid.UUID | None = None,
        closed_by_redacted: bool = False,
    ) -> Issue | None:
        issue = self.session.exec(
            select(Issue)
            .where(Issue.repo_id == self.repo.id, Issue.github_id == data["github_id"])
            .with_for_update()
            .execution_options(populate_existing=True)
        ).first()
        if issue is None:
            if "title" not in data:
                return None
            issue = Issue(**data)
            self.session.add(issue)
        else:
            if "title" in data and data["title"] != issue.title:
                issue.previous_title = issue.title
                issue.title_change_sync_id = sync_id or uuid.uuid4()
            for key, value in data.items():
                # Preserve webhook attribution on omission, but honor privacy redaction.
                if key == "closed_by_login" and value is None and not closed_by_redacted:
                    continue
                setattr(issue, key, value)
        self.session.flush()
        return issue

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

    def _upsert_commit(
        self,
        data: dict[str, Any],
        *,
        has_trusted_author_id: bool = True,
        author_redacted: bool = False,
        sha: str = "",
    ) -> Commit:
        target_sha = sha or data["sha"]
        existing = self.session.exec(
            select(Commit).where(
                Commit.repo_id == self.repo.id,
                Commit.sha == data["sha"],
            )
        ).first()
        if existing is None:
            existing = Commit(**data)
            self.session.add(existing)
            self.session.flush()
            return existing
        if (author_redacted and "author" in self._allowed_commit_roles.get(target_sha, set())) or (
            not has_trusted_author_id and not author_redacted
        ):
            # Missing author ID alone must never replace or clear an existing
            # author_login (including PR-only trusted IDs, absent Git names,
            # or expired raw history); keep updating all other commit fields.
            data = {k: v for k, v in data.items() if k != "author_login"}
        for key, value in data.items():
            setattr(existing, key, value)
        self.session.add(existing)
        self.session.flush()
        return existing

    def _get_pr(self, number: int) -> PullRequest | None:
        return self.session.exec(
            select(PullRequest).where(
                PullRequest.repo_id == self.repo.id,
                PullRequest.number == number,
            )
        ).first()

    def _store_raw_event(self, event_type: str, payload: dict[str, Any]) -> None:
        source = strip_raw_commit_metadata(payload) if event_type == "backfill.commit" else payload
        clean, _ = strip_payload(source)
        event = RawEvent(
            tenant_id=self.tenant_id,
            repo_id=self.repo.id,
            event_type=event_type,
            payload_json=clean,
            payload_hash=_payload_hash(clean),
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


def _payload_hash(clean: Any) -> str:
    encoded = json.dumps(clean, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def _collect_issue_actors(
    items: list[dict[str, Any]],
) -> tuple[set[int], bool]:
    github_ids: set[int] = set()
    has_missing_id = False

    def _visit(actor: Any) -> None:
        nonlocal has_missing_id
        if not isinstance(actor, dict) or is_bot_or_org_actor(actor):
            return
        gh_id = extract_github_user_id(actor)
        if gh_id is not None:
            github_ids.add(gh_id)
        elif actor.get("login"):
            has_missing_id = True

    for item in items:
        for field_name in ("user", "closed_by", "assignee"):
            _visit(item.get(field_name))
        assignees = item.get("assignees")
        if isinstance(assignees, list):
            for entry in assignees:
                _visit(entry)
        milestone = item.get("milestone")
        if isinstance(milestone, dict):
            _visit(milestone.get("creator"))
    return github_ids, has_missing_id


def _collect_pull_request_actors(
    items: list[dict[str, Any]],
) -> tuple[set[int], bool]:
    github_ids: set[int] = set()
    has_missing_id = False

    def _visit(actor: Any) -> None:
        nonlocal has_missing_id
        if not isinstance(actor, dict) or is_bot_or_org_actor(actor):
            return
        gh_id = extract_github_user_id(actor)
        if gh_id is not None:
            github_ids.add(gh_id)
        elif actor.get("login"):
            has_missing_id = True

    for item in items:
        for field_name in ("user", "merged_by", "closed_by", "assignee"):
            _visit(item.get(field_name))
        for list_field in ("assignees", "requested_reviewers"):
            entries = item.get(list_field)
            if isinstance(entries, list):
                for entry in entries:
                    _visit(entry)
        for parent_key, actor_key in (
            ("milestone", "creator"),
            ("auto_merge", "enabled_by"),
            ("head", "user"),
            ("base", "user"),
        ):
            parent = item.get(parent_key)
            if isinstance(parent, dict):
                _visit(parent.get(actor_key))
        for branch_key in ("head", "base"):
            branch = item.get(branch_key)
            if isinstance(branch, dict):
                repo = branch.get("repo")
                if isinstance(repo, dict):
                    _visit(repo.get("owner"))
    return github_ids, has_missing_id


def _collect_user_actors(
    items: list[dict[str, Any]],
) -> tuple[set[int], bool]:
    github_ids: set[int] = set()
    has_missing_id = False
    for item in items:
        user = item.get("user")
        if not isinstance(user, dict) or is_bot_or_org_actor(user):
            continue
        gh_id = extract_github_user_id(user)
        if gh_id is not None:
            github_ids.add(gh_id)
        elif user.get("login"):
            has_missing_id = True
    return github_ids, has_missing_id


def _collect_commit_actors(
    pages: list[list[dict[str, Any]]],
) -> tuple[set[int], bool]:
    ids: set[int] = set()
    has_missing_id = False
    for page in pages:
        for item in page:
            for role in ("author", "committer"):
                actor = item.get(role)
                if not isinstance(actor, dict) or is_bot_or_org_actor(actor):
                    continue
                gh_id = extract_github_user_id(actor)
                if gh_id is not None:
                    ids.add(gh_id)
                elif actor.get("login"):
                    has_missing_id = True
    return ids, has_missing_id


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
