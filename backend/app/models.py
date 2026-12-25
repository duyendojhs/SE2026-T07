"""SQLModel tables for the S1 metadata ingestion slice."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from datetime import date as date_type
from typing import Any

from sqlalchemy import (
    JSON,
    BigInteger,
    Boolean,
    CheckConstraint,
    Column,
    DateTime,
    ForeignKeyConstraint,
    Index,
    String,
    UniqueConstraint,
    false,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlmodel import Field, SQLModel

JSON_TYPE = JSON().with_variant(JSONB(), "postgresql")


def utcnow() -> datetime:
    """Return a timezone-aware UTC timestamp."""

    return datetime.now(UTC)


def created_at_column() -> Column[datetime]:
    """Timestamp column with a Python-side UTC default."""

    return Column(DateTime(timezone=True), nullable=False, default=utcnow)


class Tenant(SQLModel, table=True):
    __tablename__ = "tenants"

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    slug: str = Field(index=True, unique=True, max_length=80)
    name: str = Field(max_length=200)
    timezone: str = Field(default="Asia/Ho_Chi_Minh", max_length=64)
    created_at: datetime = Field(default_factory=utcnow, sa_column=created_at_column())
    deleted_at: datetime | None = Field(
        default=None, sa_column=Column(DateTime(timezone=True), nullable=True)
    )


class Installation(SQLModel, table=True):
    __tablename__ = "installations"
    __table_args__ = (
        UniqueConstraint("installation_id"),
        Index("ix_installations_installation_id", "installation_id"),
    )

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    tenant_id: uuid.UUID = Field(foreign_key="tenants.id", index=True)
    installation_id: int = Field(sa_column=Column(BigInteger, nullable=False))
    account_login: str = Field(max_length=200)
    suspended: bool = Field(default=False)
    created_at: datetime = Field(default_factory=utcnow, sa_column=created_at_column())


class Repository(SQLModel, table=True):
    __tablename__ = "repositories"
    __table_args__ = (
        UniqueConstraint("tenant_id", "github_id"),
        Index("ix_repositories_tenant_full_name", "tenant_id", "full_name"),
    )

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    tenant_id: uuid.UUID = Field(foreign_key="tenants.id", index=True)
    installation_id: uuid.UUID | None = Field(
        default=None, foreign_key="installations.id", index=True
    )
    github_id: int = Field(sa_column=Column(BigInteger, nullable=False))
    full_name: str = Field(max_length=300)
    default_branch: str = Field(default="main", max_length=200)
    private: bool = Field(default=False)
    connected_at: datetime = Field(default_factory=utcnow, sa_column=created_at_column())
    last_synced_at: datetime | None = Field(
        default=None, sa_column=Column(DateTime(timezone=True), nullable=True)
    )
    sync_started_at: datetime | None = Field(
        default=None, sa_column=Column(DateTime(timezone=True), nullable=True)
    )
    sync_heartbeat_at: datetime | None = Field(
        default=None, sa_column=Column(DateTime(timezone=True), nullable=True)
    )
    sync_owner_token: uuid.UUID | None = Field(default=None)
    sync_status: str = Field(default="pending", max_length=20)
    sync_error: str | None = Field(default=None, sa_column=Column(String(1000), nullable=True))


class Member(SQLModel, table=True):
    __tablename__ = "members"
    __table_args__ = (
        UniqueConstraint("tenant_id", "github_id"),
        UniqueConstraint("tenant_id", "id", name="uq_members_tenant_id"),
    )

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    tenant_id: uuid.UUID = Field(foreign_key="tenants.id", index=True)
    github_id: int = Field(sa_column=Column(BigInteger, nullable=False))
    login: str = Field(max_length=200)
    display_name: str | None = Field(default=None, max_length=200)
    role: str = Field(default="member", max_length=20)
    timezone: str = Field(default="Asia/Ho_Chi_Minh", max_length=64)
    active: bool = Field(default=True)
    created_at: datetime = Field(default_factory=utcnow, sa_column=created_at_column())


_PENDING_INGESTION_PURGE_WHERE = (
    "scope_item = 'ingestion' AND withdrawn_at IS NOT NULL "
    "AND purged_at IS NULL AND NOT legacy_unreconciled"
)


class Consent(SQLModel, table=True):
    """Per-member consent records (ADR-013). One row per grant; withdrawal
    stamps `withdrawn_at` and purge completion stamps `purged_at` instead of
    deleting history. `legacy_unreconciled` durably marks pre-migration
    withdrawn ingestion rows whose purge completion cannot be proven. Only one
    active grant per (member, scope, version) may exist."""

    __tablename__ = "consents"
    __table_args__ = (
        UniqueConstraint(
            "tenant_id",
            "id",
            "member_id",
            "scope_item",
            name="uq_consents_tenant_id_member_scope",
        ),
        CheckConstraint(
            "purged_at IS NULL OR withdrawn_at IS NOT NULL",
            name="ck_consents_purged_requires_withdrawn",
        ),
        CheckConstraint(
            "NOT legacy_unreconciled OR "
            "(scope_item = 'ingestion' AND withdrawn_at IS NOT NULL AND purged_at IS NULL)",
            name="ck_consents_legacy_unreconciled_state",
        ),
        Index(
            "uq_consents_active_scope",
            "member_id",
            "scope_item",
            "consent_version",
            unique=True,
            sqlite_where=text("withdrawn_at IS NULL"),
            postgresql_where=text("withdrawn_at IS NULL"),
        ),
        Index(
            "ix_consents_pending_ingestion_purge",
            "tenant_id",
            "member_id",
            sqlite_where=text(_PENDING_INGESTION_PURGE_WHERE),
            postgresql_where=text(_PENDING_INGESTION_PURGE_WHERE),
        ),
    )

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    tenant_id: uuid.UUID = Field(foreign_key="tenants.id", index=True)
    member_id: uuid.UUID = Field(foreign_key="members.id", index=True)
    scope_item: str = Field(max_length=32)
    consent_version: int = Field(default=1)
    granted_at: datetime = Field(default_factory=utcnow, sa_column=created_at_column())
    withdrawn_at: datetime | None = Field(
        default=None, sa_column=Column(DateTime(timezone=True), nullable=True)
    )
    purged_at: datetime | None = Field(
        default=None, sa_column=Column(DateTime(timezone=True), nullable=True)
    )
    legacy_unreconciled: bool = Field(
        default=False,
        sa_column=Column(Boolean, nullable=False, server_default=false()),
    )


class RawEvent(SQLModel, table=True):
    __tablename__ = "raw_events"

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    tenant_id: uuid.UUID = Field(foreign_key="tenants.id", index=True)
    repo_id: uuid.UUID | None = Field(default=None, foreign_key="repositories.id", index=True)
    delivery_id: str | None = Field(default=None, max_length=200)
    event_type: str = Field(max_length=100)
    payload_json: dict[str, Any] = Field(sa_column=Column(JSON_TYPE, nullable=False))
    payload_hash: str = Field(max_length=64)
    received_at: datetime = Field(default_factory=utcnow, sa_column=created_at_column())
    processed_at: datetime | None = Field(
        default=None, sa_column=Column(DateTime(timezone=True), nullable=True)
    )


class Issue(SQLModel, table=True):
    __tablename__ = "issues"
    __table_args__ = (
        UniqueConstraint("repo_id", "github_id"),
        Index("ix_issues_tenant_state_updated", "tenant_id", "state", "updated_at"),
    )

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    tenant_id: uuid.UUID = Field(foreign_key="tenants.id", index=True)
    repo_id: uuid.UUID = Field(foreign_key="repositories.id", index=True)
    github_id: int = Field(sa_column=Column(BigInteger, nullable=False))
    number: int
    title: str = Field(max_length=500)
    previous_title: str | None = Field(default=None, max_length=500)
    title_change_sync_id: uuid.UUID | None = Field(default=None)
    state: str = Field(max_length=20)
    author_login: str | None = Field(default=None, max_length=200)
    assignee_logins: list[str] = Field(
        default_factory=list, sa_column=Column(JSON_TYPE, nullable=False)
    )
    labels: list[str] = Field(default_factory=list, sa_column=Column(JSON_TYPE, nullable=False))
    created_at: datetime = Field(sa_column=Column(DateTime(timezone=True), nullable=False))
    updated_at: datetime = Field(sa_column=Column(DateTime(timezone=True), nullable=False))
    closed_at: datetime | None = Field(
        default=None, sa_column=Column(DateTime(timezone=True), nullable=True)
    )
    closed_by_login: str | None = Field(default=None, max_length=200)
    milestone_number: int | None = Field(default=None)
    milestone_title: str | None = Field(default=None, max_length=300)
    milestone_due_on: date_type | None = Field(default=None)
    milestone_assigned_at: datetime | None = Field(
        default=None, sa_column=Column(DateTime(timezone=True), nullable=True)
    )
    is_stale: bool = Field(default=False)


class PullRequest(SQLModel, table=True):
    __tablename__ = "pull_requests"
    __table_args__ = (
        UniqueConstraint("repo_id", "github_id"),
        Index(
            "ix_pull_requests_tenant_state_created",
            "tenant_id",
            "state",
            "created_at",
        ),
    )

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    tenant_id: uuid.UUID = Field(foreign_key="tenants.id", index=True)
    repo_id: uuid.UUID = Field(foreign_key="repositories.id", index=True)
    github_id: int = Field(sa_column=Column(BigInteger, nullable=False))
    number: int
    title: str = Field(max_length=500)
    state: str = Field(max_length=20)
    author_login: str | None = Field(default=None, max_length=200)
    created_at: datetime = Field(sa_column=Column(DateTime(timezone=True), nullable=False))
    updated_at: datetime = Field(sa_column=Column(DateTime(timezone=True), nullable=False))
    merged_at: datetime | None = Field(
        default=None, sa_column=Column(DateTime(timezone=True), nullable=True)
    )
    closed_at: datetime | None = Field(
        default=None, sa_column=Column(DateTime(timezone=True), nullable=True)
    )
    is_draft: bool = Field(default=False)
    additions: int = Field(default=0)
    deletions: int = Field(default=0)
    changed_files: int = Field(default=0)
    base_branch: str | None = Field(default=None, max_length=200)
    head_sha: str | None = Field(default=None, max_length=64)
    merge_commit_sha: str | None = Field(default=None, max_length=64)
    ai_signal: bool = Field(default=False)
    ai_signal_reason: str | None = Field(default=None, max_length=20)


class PrFile(SQLModel, table=True):
    """One changed file in a PR (metadata only: path + churn, never content)."""

    __tablename__ = "pr_files"
    __table_args__ = (UniqueConstraint("pr_id", "path"),)

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    tenant_id: uuid.UUID = Field(foreign_key="tenants.id", index=True)
    repo_id: uuid.UUID = Field(foreign_key="repositories.id", index=True)
    pr_id: uuid.UUID = Field(foreign_key="pull_requests.id", index=True)
    path: str = Field(max_length=1024)
    additions: int = Field(default=0)
    deletions: int = Field(default=0)


class Review(SQLModel, table=True):
    __tablename__ = "pr_reviews"
    __table_args__ = (
        UniqueConstraint("pr_id", "github_id"),
        Index("ix_pr_reviews_pr_submitted", "pr_id", "submitted_at"),
    )

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    tenant_id: uuid.UUID = Field(foreign_key="tenants.id", index=True)
    pr_id: uuid.UUID = Field(foreign_key="pull_requests.id", index=True)
    github_id: int = Field(sa_column=Column(BigInteger, nullable=False))
    reviewer_login: str | None = Field(default=None, max_length=200)
    state: str = Field(max_length=50)
    submitted_at: datetime | None = Field(
        default=None, sa_column=Column(DateTime(timezone=True), nullable=True)
    )


class Comment(SQLModel, table=True):
    __tablename__ = "comments"
    __table_args__ = (
        UniqueConstraint("repo_id", "github_id"),
        Index(
            "ix_comments_tenant_parent_created",
            "tenant_id",
            "parent_type",
            "parent_id",
            "created_at",
        ),
    )

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    tenant_id: uuid.UUID = Field(foreign_key="tenants.id", index=True)
    repo_id: uuid.UUID = Field(foreign_key="repositories.id", index=True)
    github_id: int = Field(sa_column=Column(BigInteger, nullable=False))
    parent_type: str = Field(max_length=20)
    parent_id: int
    author_login: str | None = Field(default=None, max_length=200)
    created_at: datetime = Field(sa_column=Column(DateTime(timezone=True), nullable=False))
    updated_at: datetime = Field(sa_column=Column(DateTime(timezone=True), nullable=False))
    body_length: int = Field(default=0)
    has_code_block: bool = Field(default=False)


class Commit(SQLModel, table=True):
    __tablename__ = "commits"
    __table_args__ = (
        UniqueConstraint("repo_id", "sha"),
        Index("ix_commits_tenant_committed", "tenant_id", "committed_at"),
    )

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    tenant_id: uuid.UUID = Field(foreign_key="tenants.id", index=True)
    repo_id: uuid.UUID = Field(foreign_key="repositories.id", index=True)
    sha: str = Field(max_length=64)
    author_login: str | None = Field(default=None, max_length=200)
    committed_at: datetime = Field(sa_column=Column(DateTime(timezone=True), nullable=False))
    message_subject: str = Field(default="", max_length=200)
    ai_coauthored: bool = Field(default=False)
    pr_id: uuid.UUID | None = Field(default=None, foreign_key="pull_requests.id", index=True)


class SyncCursor(SQLModel, table=True):
    __tablename__ = "sync_cursors"
    __table_args__ = (UniqueConstraint("repo_id", "resource"),)

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    repo_id: uuid.UUID = Field(foreign_key="repositories.id", index=True)
    resource: str = Field(max_length=50)
    cursor: str | None = Field(default=None, max_length=1000)
    etag: str | None = Field(default=None, max_length=500)
    last_synced_at: datetime | None = Field(
        default=None, sa_column=Column(DateTime(timezone=True), nullable=True)
    )


class ProcessedDelivery(SQLModel, table=True):
    __tablename__ = "processed_deliveries"

    delivery_id: str = Field(primary_key=True, max_length=200)
    received_at: datetime = Field(default_factory=utcnow, sa_column=created_at_column())


class AuditLog(SQLModel, table=True):
    __tablename__ = "audit_logs"
    __table_args__ = (
        Index("ix_audit_logs_tenant_created", "tenant_id", "created_at"),
        UniqueConstraint("tenant_id", "prev_hash"),
        UniqueConstraint("tenant_id", "seq", name="uq_audit_logs_tenant_seq"),
    )

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    tenant_id: uuid.UUID = Field(foreign_key="tenants.id", index=True)
    seq: int = Field(sa_column=Column(BigInteger, nullable=False))
    actor_hash: str = Field(max_length=64)
    action: str = Field(max_length=100)
    resource: str = Field(max_length=500)
    request_hash: str = Field(max_length=64)
    prev_hash: str = Field(max_length=64)
    entry_hash: str = Field(max_length=64, unique=True)
    created_at: datetime = Field(default_factory=utcnow, sa_column=created_at_column())


class AuditCheckpoint(SQLModel, table=True):
    __tablename__ = "audit_checkpoints"
    __table_args__ = (UniqueConstraint("tenant_id", "upto_entry_id"),)

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    tenant_id: uuid.UUID = Field(foreign_key="tenants.id", index=True)
    upto_entry_id: uuid.UUID = Field(foreign_key="audit_logs.id", index=True)
    hash: str = Field(max_length=64)
    created_at: datetime = Field(default_factory=utcnow, sa_column=created_at_column())


class MetricDaily(SQLModel, table=True):
    __tablename__ = "metrics_daily"
    __table_args__ = (UniqueConstraint("tenant_id", "date", "metric_key"),)

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    tenant_id: uuid.UUID = Field(foreign_key="tenants.id", index=True)
    date: date_type = Field(index=True)
    metric_key: str = Field(max_length=100)
    value: float
    sample_size: int = Field(default=0)
    confidence: str | None = Field(default=None, max_length=20)
    meta_json: dict[str, Any] = Field(
        default_factory=dict, sa_column=Column(JSON_TYPE, nullable=False)
    )


class Finding(SQLModel, table=True):
    __tablename__ = "findings"
    __table_args__ = (
        UniqueConstraint("tenant_id", "dedupe_key"),
        Index("ix_findings_tenant_status_priority", "tenant_id", "status", "priority_score"),
    )

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    tenant_id: uuid.UUID = Field(foreign_key="tenants.id", index=True)
    repo_id: uuid.UUID | None = Field(default=None, foreign_key="repositories.id", index=True)
    rule_id: str = Field(max_length=100)
    rule_version: int = Field(default=1)
    severity: str = Field(max_length=20)
    confidence: str = Field(max_length=20)
    priority_score: float = Field(default=0.0)
    status: str = Field(default="open", max_length=20)
    title: str = Field(max_length=300)
    description: str = Field(default="", max_length=2000)
    evidence_json: dict[str, Any] = Field(
        default_factory=dict, sa_column=Column(JSON_TYPE, nullable=False)
    )
    metrics_json: dict[str, Any] = Field(
        default_factory=dict, sa_column=Column(JSON_TYPE, nullable=False)
    )
    dedupe_key: str = Field(max_length=300)
    detected_at: datetime = Field(default_factory=utcnow, sa_column=created_at_column())
    resolved_at: datetime | None = Field(
        default=None, sa_column=Column(DateTime(timezone=True), nullable=True)
    )
    deleted_at: datetime | None = Field(
        default=None, sa_column=Column(DateTime(timezone=True), nullable=True)
    )


class Agreement(SQLModel, table=True):
    __tablename__ = "agreements"

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    tenant_id: uuid.UUID = Field(foreign_key="tenants.id", index=True)
    name: str = Field(max_length=200)
    metric_key: str = Field(max_length=100)
    comparator: str = Field(max_length=20)
    target: float
    active_from: date_type
    active_to: date_type | None = Field(default=None)
    created_by: uuid.UUID | None = Field(default=None, foreign_key="members.id")


class Intervention(SQLModel, table=True):
    __tablename__ = "interventions"

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    tenant_id: uuid.UUID = Field(foreign_key="tenants.id", index=True)
    finding_id: uuid.UUID | None = Field(default=None, foreign_key="findings.id")
    action: str = Field(max_length=500)
    owner: uuid.UUID | None = Field(default=None, foreign_key="members.id")
    planned_at: datetime | None = Field(
        default=None, sa_column=Column(DateTime(timezone=True), nullable=True)
    )
    expected_effect: str | None = Field(default=None, max_length=500)
    measured_at: datetime | None = Field(
        default=None, sa_column=Column(DateTime(timezone=True), nullable=True)
    )
    actual_effect: str | None = Field(default=None, max_length=500)
    notes: str | None = Field(default=None, max_length=2000)


class PulseResponse(SQLModel, table=True):
    __tablename__ = "pulse_responses"
    __table_args__ = (UniqueConstraint("tenant_id", "week_start", "respondent_key"),)

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    tenant_id: uuid.UUID = Field(foreign_key="tenants.id", index=True)
    week_start: date_type
    respondent_key: str = Field(max_length=64)
    satisfaction: int
    learning: int
    support: int
    created_at: datetime = Field(default_factory=utcnow, sa_column=created_at_column())


class Summary(SQLModel, table=True):
    __tablename__ = "summaries"

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    tenant_id: uuid.UUID = Field(foreign_key="tenants.id", index=True)
    period_start: date_type
    period_end: date_type
    model: str = Field(max_length=100)
    prompt_version: str = Field(max_length=50)
    facts_hash: str = Field(max_length=64)
    content: str = Field(max_length=10000)
    citations_json: dict[str, Any] = Field(
        default_factory=dict, sa_column=Column(JSON_TYPE, nullable=False)
    )
    created_at: datetime = Field(default_factory=utcnow, sa_column=created_at_column())


_WLM_WITH_CONSENT_WHERE = "source_consent_id IS NOT NULL"
_WLM_NO_CONSENT_WHERE = "source_consent_id IS NULL"
_WLM_ACTIVE_WHERE = "retired_at IS NULL"


class WithdrawalLoginMarker(SQLModel, table=True):
    """Tenant-scoped keyed HMAC-SHA256 marker for purged withdrawn logins.

    Stores pseudonymous personal data (NOT anonymous): no raw login, email,
    display_name, or GitHub numeric ID is ever persisted in this table.
    """

    __tablename__ = "withdrawal_login_markers"
    __table_args__ = (
        ForeignKeyConstraint(
            ["tenant_id", "member_id"],
            ["members.tenant_id", "members.id"],
            name="fk_wlm_tenant_member",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "source_consent_id", "member_id", "source_consent_scope"],
            [
                "consents.tenant_id",
                "consents.id",
                "consents.member_id",
                "consents.scope_item",
            ],
            name="fk_wlm_tenant_consent_member_scope",
        ),
        CheckConstraint(
            "(source_consent_id IS NULL AND source_consent_scope IS NULL) OR "
            "(source_consent_id IS NOT NULL AND source_consent_scope IS NOT NULL "
            "AND source_consent_scope = 'ingestion')",
            name="ck_wlm_source_consent_tuple",
        ),
        CheckConstraint(
            "key_id ~ '^[A-Za-z0-9._-]{1,32}$'",
            name="ck_wlm_key_id_format",
        ).ddl_if(dialect="postgresql"),
        CheckConstraint(
            "length(key_id) BETWEEN 1 AND 32 AND key_id NOT GLOB '*[^A-Za-z0-9._-]*'",
            name="ck_wlm_key_id_format",
        ).ddl_if(dialect="sqlite"),
        CheckConstraint(
            "login_hmac ~ '^[0-9a-f]{64}$'",
            name="ck_wlm_login_hmac_hex",
        ).ddl_if(dialect="postgresql"),
        CheckConstraint(
            "length(login_hmac) = 64 AND login_hmac NOT GLOB '*[^0-9a-f]*'",
            name="ck_wlm_login_hmac_hex",
        ).ddl_if(dialect="sqlite"),
        CheckConstraint(
            "key_fingerprint ~ '^[0-9a-f]{64}$'",
            name="ck_wlm_key_fingerprint_hex",
        ).ddl_if(dialect="postgresql"),
        CheckConstraint(
            "length(key_fingerprint) = 64 AND key_fingerprint NOT GLOB '*[^0-9a-f]*'",
            name="ck_wlm_key_fingerprint_hex",
        ).ddl_if(dialect="sqlite"),
        Index(
            "uq_wlm_with_consent",
            "tenant_id",
            "member_id",
            "source_consent_id",
            "key_id",
            "login_hmac",
            unique=True,
            sqlite_where=text(_WLM_WITH_CONSENT_WHERE),
            postgresql_where=text(_WLM_WITH_CONSENT_WHERE),
        ),
        Index(
            "uq_wlm_no_consent",
            "tenant_id",
            "member_id",
            "key_id",
            "login_hmac",
            unique=True,
            sqlite_where=text(_WLM_NO_CONSENT_WHERE),
            postgresql_where=text(_WLM_NO_CONSENT_WHERE),
        ),
        Index(
            "ix_wlm_tenant_active_lookup",
            "tenant_id",
            "key_id",
            "login_hmac",
            sqlite_where=text(_WLM_ACTIVE_WHERE),
            postgresql_where=text(_WLM_ACTIVE_WHERE),
        ),
        Index(
            "ix_wlm_tenant_member_active",
            "tenant_id",
            "member_id",
            sqlite_where=text(_WLM_ACTIVE_WHERE),
            postgresql_where=text(_WLM_ACTIVE_WHERE),
        ),
    )

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    tenant_id: uuid.UUID = Field(index=True)
    member_id: uuid.UUID = Field(index=True)
    source_consent_id: uuid.UUID | None = Field(default=None, index=True)
    source_consent_scope: str | None = Field(default=None, max_length=32)
    key_id: str = Field(max_length=32)
    key_fingerprint: str = Field(max_length=64)
    login_hmac: str = Field(max_length=64)
    created_at: datetime = Field(default_factory=utcnow, sa_column=created_at_column())
    retired_at: datetime | None = Field(
        default=None, sa_column=Column(DateTime(timezone=True), nullable=True)
    )
