"""Login-only GitHub commit actor filtering tests (#177)."""

from __future__ import annotations

import json
from typing import Any

import pytest
from sqlmodel import Session, select
from test_backfill_commit_privacy import (
    _assert_payload_hash_matches,
    _commit_payload,
    _CommitFakeClient,
    _seed,
)

from app.consents.service import grant_consent, withdraw_consent
from app.core.config import settings
from app.ingestion.backfill import BackfillService
from app.ingestion.retention import execute_member_purge
from app.models import Commit, PullRequest, RawEvent


@pytest.mark.parametrize("stage", ["pending", "purged"])
@pytest.mark.parametrize("endpoint", ["repo", "pr", "both"])
def test_commit_login_only_github_actors_filtered_prospectively(
    session: Session, stage: str, endpoint: str
) -> None:
    idx = (0 if stage == "pending" else 10) + {"repo": 1, "pr": 2, "both": 3}[endpoint]
    tenant, repo, alice, _bob = _seed(
        session,
        slug=f"cmt-login-{stage}-{endpoint}",
        install_id=6800 + idx,
        repo_gh_id=6900 + idx,
    )
    withdraw_consent(session, tenant.id, alice.id, "ingestion")
    session.commit()
    if stage == "purged":
        assert (
            execute_member_purge(
                session,
                tenant_id=tenant.id,
                member_id=alice.id,
                require_withdrawn_ingestion=True,
            )[0]
            == "purged"
        )

    sha_auth_no_id = "1" * 40
    sha_auth_null_id = "2" * 40
    sha_committer_only = "3" * 40
    sha_external_same_login = "4" * 40
    sha_unlinked_git_name = "5" * 40
    sha_bob_display_name = "6" * 40
    sha_email_only = "7" * 40

    auth_no_id = _commit_payload(
        sha_auth_no_id,
        {"login": "alice"},
        name="Alice Example",
        email="alice@example.invalid",
    )
    auth_no_id["committer"] = {"login": "alice"}
    auth_no_id["commit"]["committer"] = {
        "name": "Alice Example",
        "email": "alice@example.invalid",
        "date": "2026-10-02T00:00:00Z",
    }

    committer_only = _commit_payload(
        sha_committer_only,
        {"id": 9002, "login": "bob"},
        name="Bob Real",
        email="bob@example.invalid",
    )
    committer_only["committer"] = {"login": "alice"}
    committer_only["commit"]["committer"] = {
        "name": "Alice Example",
        "email": "alice@example.invalid",
        "date": "2026-10-02T00:00:00Z",
    }

    items = [
        auth_no_id,
        _commit_payload(
            sha_auth_null_id,
            {"id": None, "login": "alice"},
            name="Alice Example",
            email="alice@example.invalid",
        ),
        committer_only,
        _commit_payload(
            sha_external_same_login,
            {"id": 9100, "login": "alice"},
            name="External",
            email="ext@example.invalid",
        ),
        _commit_payload(
            sha_unlinked_git_name,
            None,
            name="Alice Example",
            email="unlinked@example.invalid",
        ),
        _commit_payload(
            sha_bob_display_name,
            {"login": "bob"},
            name="Bob",
            email="bob@example.invalid",
        ),
        _commit_payload(
            sha_email_only,
            None,
            name="Unlinked Person",
            email="alice@example.invalid",
        ),
    ]
    repo_items = items if endpoint in ("repo", "both") else []
    pr_items = items if endpoint in ("pr", "both") else []

    res = BackfillService(
        session,
        _CommitFakeClient(repo_items, pr_commits=pr_items),
        tenant_id=tenant.id,
        repo=repo,
    ).run()
    assert res.status == "ready"
    session.expire_all()

    by_sha = {c.sha: c for c in session.exec(select(Commit).where(Commit.repo_id == repo.id)).all()}
    assert by_sha[sha_auth_no_id].author_login is None
    assert by_sha[sha_auth_null_id].author_login is None
    assert by_sha[sha_committer_only].author_login == "bob"
    # External non-member (no active ingestion consent) is redacted under ADR-013 Option A.
    assert by_sha[sha_external_same_login].author_login is None
    assert by_sha[sha_unlinked_git_name].author_login == "Alice Example"
    assert by_sha[sha_bob_display_name].author_login == "bob"
    assert by_sha[sha_email_only].author_login == "Unlinked Person"
    if endpoint in ("pr", "both"):
        pr = session.exec(select(PullRequest).where(PullRequest.repo_id == repo.id)).one()
        assert by_sha[sha_auth_no_id].pr_id == pr.id

    raw_rows = session.exec(
        select(RawEvent).where(
            RawEvent.repo_id == repo.id, RawEvent.event_type == "backfill.commit"
        )
    ).all()
    if endpoint in ("repo", "both"):
        assert raw_rows
        for ev in raw_rows:
            _assert_payload_hash_matches(ev)
            sha = ev.payload_json["sha"]
            if sha in (sha_auth_no_id, sha_auth_null_id):
                assert ev.payload_json["author"] is None
                assert "alice" not in json.dumps(ev.payload_json).lower()
            if sha == sha_auth_no_id:
                assert ev.payload_json["committer"] is None
            if sha == sha_committer_only:
                assert ev.payload_json["author"] == {"id": 9002, "login": "bob"}
                assert ev.payload_json["committer"] is None
            if sha == sha_external_same_login:
                assert ev.payload_json["author"] is None


def test_commit_login_fallback_does_not_clear_historical_attribution_and_respects_regrant(
    session: Session,
) -> None:
    from app.models import Member

    tenant, repo, alice, _bob = _seed(
        session, slug="cmt-login-hist", install_id=6881, repo_gh_id=6981
    )
    other = Member(tenant_id=tenant.id, github_id=9100, login="other", role="member", active=True)
    session.add(other)
    session.flush()
    grant_consent(session, tenant.id, other.id, "ingestion")
    session.commit()
    sha = "a" * 40
    # Seed established historical commit owned by distinct trusted actor "other".
    other_item = _commit_payload(
        sha, {"id": 9100, "login": "other"}, name="Other", message="feat: init"
    )
    assert (
        BackfillService(
            session,
            _CommitFakeClient([other_item], pr_commits=[other_item]),
            tenant_id=tenant.id,
            repo=repo,
        )
        .run()
        .status
        == "ready"
    )
    session.expire_all()
    assert session.exec(select(Commit).where(Commit.sha == sha)).one().author_login == "other"

    withdraw_consent(session, tenant.id, alice.id, "ingestion")
    session.commit()
    assert (
        execute_member_purge(
            session,
            tenant_id=tenant.id,
            member_id=alice.id,
            require_withdrawn_ingestion=True,
        )[0]
        == "purged"
    )

    # A later login-only commit payload must redact the NEW raw snapshot
    # without clearing established historical Commit.author_login or old raw rows.
    login_only = _commit_payload(sha, {"login": "alice"}, message="feat: sync")
    assert (
        BackfillService(
            session,
            _CommitFakeClient([login_only], pr_commits=[login_only]),
            tenant_id=tenant.id,
            repo=repo,
        )
        .run()
        .status
        == "ready"
    )
    session.expire_all()
    row = session.exec(select(Commit).where(Commit.sha == sha)).one()
    assert row.author_login == "other"
    assert row.message_subject == "feat: sync"

    raw_rows = session.exec(
        select(RawEvent).where(
            RawEvent.repo_id == repo.id, RawEvent.event_type == "backfill.commit"
        )
    ).all()
    assert len(raw_rows) == 2
    assert raw_rows[0].payload_json["author"] == {"id": 9100, "login": "other"}
    assert raw_rows[1].payload_json["author"] is None
    for ev in raw_rows:
        _assert_payload_hash_matches(ev)

    # Re-grant allows a new login-only commit SHA to retain Alice again.
    grant_consent(session, tenant.id, alice.id, "ingestion")
    session.commit()
    sha_new = "b" * 40
    regrant_item = _commit_payload(sha_new, {"login": "alice"}, message="feat: back")
    assert (
        BackfillService(
            session,
            _CommitFakeClient([regrant_item], pr_commits=[regrant_item]),
            tenant_id=tenant.id,
            repo=repo,
        )
        .run()
        .status
        == "ready"
    )
    session.expire_all()
    assert session.exec(select(Commit).where(Commit.sha == sha_new)).one().author_login == "alice"


def test_commit_login_only_fails_closed_when_marker_key_missing_and_supports_rotation(
    session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    tenant, repo, alice, _bob = _seed(
        session, slug="cmt-login-key", install_id=6891, repo_gh_id=6991
    )
    v1_secret = "synthetic-commit-marker-v1-secret-32b"
    v2_secret = "synthetic-commit-marker-v2-secret-32b"
    monkeypatch.setattr(settings, "withdrawal_marker_key_id", "v1")
    monkeypatch.setattr(settings, "withdrawal_marker_hmac_secret", v1_secret)
    monkeypatch.setattr(settings, "withdrawal_marker_previous_secrets", None)

    withdraw_consent(session, tenant.id, alice.id, "ingestion")
    session.commit()
    assert (
        execute_member_purge(
            session,
            tenant_id=tenant.id,
            member_id=alice.id,
            require_withdrawn_ingestion=True,
        )[0]
        == "purged"
    )

    # Rotate active key while retaining v1 -> still filters login-only Alice.
    monkeypatch.setattr(settings, "withdrawal_marker_key_id", "v2")
    monkeypatch.setattr(settings, "withdrawal_marker_hmac_secret", v2_secret)
    monkeypatch.setattr(
        settings, "withdrawal_marker_previous_secrets", json.dumps({"v1": v1_secret})
    )
    sha1 = "c" * 40
    item1 = _commit_payload(sha1, {"login": "alice"})
    assert (
        BackfillService(
            session, _CommitFakeClient([item1], pr_commits=[item1]), tenant_id=tenant.id, repo=repo
        )
        .run()
        .status
        == "ready"
    )
    session.expire_all()
    assert session.exec(select(Commit).where(Commit.sha == sha1)).one().author_login is None

    # Drop v1 while active marker exists -> both repo and PR commit paths fail closed.
    monkeypatch.setattr(settings, "withdrawal_marker_previous_secrets", None)
    sha2 = "d" * 40
    item2: dict[str, Any] = _commit_payload(sha2, {"login": "alice"})
    res = BackfillService(
        session, _CommitFakeClient([item2], pr_commits=[item2]), tenant_id=tenant.id, repo=repo
    ).run()
    assert res.status in ("partial", "error")
    assert any("commits: WithdrawalMarkerKeyError" in err for err in res.errors)
    assert any("pr_commits" in err and "WithdrawalMarkerKeyError" in err for err in res.errors)
    session.expire_all()
    assert session.exec(select(Commit).where(Commit.sha == sha2)).first() is None
