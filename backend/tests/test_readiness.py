"""Readiness map and coverage-risk tests (issue #62)."""

from datetime import UTC, datetime
from pathlib import Path

from fastapi.testclient import TestClient
from sqlmodel import Session

import app.rules as rules_package
from app.auth.session import SessionData, create_session_token
from app.contributions.service import CONSENT_VERSION, MAP_CONSENT_SCOPE
from app.models import (
    Consent,
    Installation,
    Member,
    PrFile,
    PullRequest,
    Repository,
    Tenant,
)
from app.readiness.service import (
    PrFileFact,
    PrReviewFact,
    build_readiness_matrix,
    coverage_risk_modules,
    evaluate_coverage_risks,
    matrix_to_dict,
)
from app.rules import RuleRegistry

MEMBERS = ["alice", "bob", "carol", "dave"]
SLUG = "readiness-test"
NOW = datetime(2026, 12, 10, tzinfo=UTC)


def rule():
    definitions = Path(rules_package.__file__).parent / "definitions"
    return RuleRegistry.from_directory(definitions).get("module_coverage_risk")


def fixture_matrix() -> dict:
    files = [
        # backend: alice + carol, reviewed by bob
        PrFileFact(1, "backend/app/main.py", "alice"),
        PrFileFact(2, "backend/app/api.py", "carol"),
        # frontend: bob only, no reviews, AI-flagged PR
        PrFileFact(3, "frontend/src/page.tsx", "bob"),
        # docs: dave only, reviewed by alice
        PrFileFact(4, "docs/guide.md", "dave"),
        # bot file must not create an author
        PrFileFact(5, "docs/bot.md", "dependabot[bot]"),
    ]
    reviews = [PrReviewFact(1, "bob"), PrReviewFact(4, "alice")]
    return build_readiness_matrix(files, reviews, MEMBERS)


def test_matrix_3_modules_x_4_members() -> None:
    matrix = fixture_matrix()
    assert matrix["enabled"] is True
    payload = matrix_to_dict(matrix, MEMBERS)
    assert [row["module"] for row in payload["modules"]] == ["backend", "docs", "frontend"]
    backend, docs, frontend = payload["modules"]
    assert backend["author_count"] == 2
    assert backend["review_count"] == 1
    assert backend["members"]["alice"] == {"authored_prs": 1, "reviewed": 0}
    assert backend["members"]["bob"] == {"authored_prs": 0, "reviewed": 1}
    assert frontend["author_count"] == 1
    assert frontend["review_count"] == 0
    assert frontend["members"]["bob"] == {"authored_prs": 1, "reviewed": 0}
    assert docs["author_count"] == 1
    assert docs["members"]["alice"] == {"authored_prs": 0, "reviewed": 1}
    assert set(backend["members"].keys()) == {"alice", "bob", "carol", "dave"}


def test_coverage_risk_fires_on_single_touch_unreviewed_module() -> None:
    matrix = fixture_matrix()
    assert coverage_risk_modules(matrix) == ["frontend"]
    payloads = evaluate_coverage_risks(
        rule(), matrix, {"frontend": "branch_prefix"}, ai_flag_enabled=True
    )
    assert len(payloads) == 1
    payload = payloads[0]
    assert payload["rule_id"] == "module_coverage_risk"
    assert payload["scope"] == "module"
    assert payload["module"] == "frontend"
    assert payload["dedupe_key"] == "module_coverage_risk@v1:module:frontend"
    assert payload["ai_annotation"] == "branch_prefix"
    assert payload["evidence"]["module_author_count"] == 1
    assert payload["evidence"]["module_review_count"] == 0


def test_coverage_risk_without_ai_flag_has_no_annotation() -> None:
    payloads = evaluate_coverage_risks(
        rule(), fixture_matrix(), {"frontend": "branch_prefix"}, ai_flag_enabled=False
    )
    assert len(payloads) == 1
    assert payloads[0]["ai_annotation"] is None


def test_no_file_paths_disables_feature_cleanly() -> None:
    matrix = build_readiness_matrix([], [PrReviewFact(1, "alice")], MEMBERS)
    assert matrix["enabled"] is False
    assert matrix_to_dict(matrix, MEMBERS) == {"enabled": False, "modules": []}
    assert evaluate_coverage_risks(rule(), matrix) == []


def _login(client: TestClient) -> None:
    token = create_session_token(
        SessionData(github_id=9001, login="alice", tenant_slug=SLUG, role="owner")
    )
    client.cookies.set("gpc_session", token)


def test_endpoint_returns_matrix_without_scores(client: TestClient, session: Session) -> None:
    tenant = Tenant(slug=SLUG, name=SLUG)
    session.add(tenant)
    session.commit()
    installation = Installation(
        tenant_id=tenant.id, installation_id=9701, account_login="duyendojhs"
    )
    session.add(installation)
    session.commit()
    repo = Repository(
        tenant_id=tenant.id,
        installation_id=installation.id,
        github_id=9801,
        full_name="duyendojhs/SE2026-T07",
    )
    session.add(repo)
    session.commit()
    for github_id, login in ((9001, "alice"), (9002, "bob")):
        member = Member(tenant_id=tenant.id, github_id=github_id, login=login, role="member")
        session.add(member)
        session.commit()
        session.refresh(member)
        session.add(
            Consent(
                tenant_id=tenant.id,
                member_id=member.id,
                scope_item=MAP_CONSENT_SCOPE,
                consent_version=CONSENT_VERSION,
                granted_at=NOW,
            )
        )
    pr = PullRequest(
        tenant_id=tenant.id,
        repo_id=repo.id,
        github_id=4001,
        number=41,
        title="PR",
        state="open",
        author_login="alice",
        created_at=NOW,
        updated_at=NOW,
    )
    session.add(pr)
    session.commit()
    session.refresh(pr)
    session.add(
        PrFile(
            tenant_id=tenant.id,
            repo_id=repo.id,
            pr_id=pr.id,
            path="backend/app/main.py",
            additions=1,
            deletions=0,
        )
    )
    session.commit()

    _login(client)
    body = client.get(f"/api/v1/tenants/{SLUG}/readiness-map").json()
    assert body["enabled"] is True
    assert body["modules"][0]["module"] == "backend"
    assert body["modules"][0]["members"]["alice"] == {"authored_prs": 1, "reviewed": 0}
    text = repr(body).lower()
    for forbidden in ("score", "rank", "centrality"):
        assert forbidden not in text


def test_multi_repo_same_pr_number_does_not_leak_reviews_across_repos() -> None:
    files = [
        PrFileFact(1, "frontend/src/App.tsx", "alice", repo_id="repo-a"),
        PrFileFact(1, "backend/app/main.py", "bob", repo_id="repo-b"),
    ]
    # Only repo-a PR #1 (frontend) was reviewed; repo-b PR #1 (backend) has 0 reviews.
    reviews = [PrReviewFact(1, "carol", repo_id="repo-a")]
    matrix = build_readiness_matrix(files, reviews, MEMBERS)
    assert matrix["modules"]["frontend"].review_count == 1
    assert matrix["modules"]["backend"].review_count == 0
    assert coverage_risk_modules(matrix) == ["backend"]


def test_multi_repo_same_module_name_is_disambiguated_per_repo() -> None:
    files = [
        PrFileFact(1, "src/auth.ts", "alice", repo_id="repo-a", repo_full_name="org/repo-a"),
        PrFileFact(2, "src/index.ts", "bob", repo_id="repo-b", repo_full_name="org/repo-b"),
    ]
    # Only org/repo-b src/ is reviewed; org/repo-a src/ must still trigger coverage risk.
    reviews = [PrReviewFact(2, "carol", repo_id="repo-b")]
    matrix = build_readiness_matrix(files, reviews, MEMBERS)
    assert set(matrix["modules"]) == {"org/repo-a/src", "org/repo-b/src"}
    assert matrix["modules"]["org/repo-a/src"].review_count == 0
    assert matrix["modules"]["org/repo-b/src"].review_count == 1
    assert coverage_risk_modules(matrix) == ["org/repo-a/src"]


def test_author_self_reply_does_not_count_as_module_review() -> None:
    files = [
        PrFileFact(1, "auth/login.py", "alice", repo_id="repo-a"),
        PrFileFact(2, "billing/charge.py", "bob", repo_id="repo-a"),
    ]
    reviews = [
        # Alice replying on her own PR #1 must NOT clear coverage risk for auth/.
        PrReviewFact(1, "alice", repo_id="repo-a"),
        # Bot review on PR #1 must NOT clear coverage risk.
        PrReviewFact(1, "github-actions[bot]", repo_id="repo-a"),
        # Explicit peer review on PR #2 (alice reviewing bob's PR) DOES count.
        PrReviewFact(2, "alice", repo_id="repo-a", author_login="bob"),
    ]
    matrix = build_readiness_matrix(files, reviews, MEMBERS)
    assert matrix["modules"]["auth"].review_count == 0
    assert matrix["modules"]["billing"].review_count == 1
    assert coverage_risk_modules(matrix) == ["auth"]
