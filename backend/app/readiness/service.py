"""Readiness matrix builder (FR-26, issue #62).

Module x member matrix of who authored and reviewed what, from
`pr_files` paths and review metadata only. Symmetric and score-free
(ADR-009). With no file paths the feature is disabled cleanly: no
modules, no findings, and never a patch-content fallback.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from app.graph.service import module_of_path
from app.metrics.service import is_bot, is_peer_review


@dataclass(frozen=True)
class PrFileFact:
    pr_number: int
    path: str
    author_login: str
    repo_id: str | None = None
    repo_full_name: str | None = None

    @property
    def pr_key(self) -> tuple[str | None, int]:
        return (self.repo_id, self.pr_number)


@dataclass(frozen=True)
class PrReviewFact:
    pr_number: int
    reviewer_login: str
    repo_id: str | None = None
    author_login: str | None = None

    @property
    def pr_key(self) -> tuple[str | None, int]:
        return (self.repo_id, self.pr_number)


@dataclass(frozen=True)
class ModuleActivity:
    authors: frozenset[str] = frozenset()
    authored_prs: Mapping[str, int] = field(default_factory=dict)
    reviewed_counts: Mapping[str, int] = field(default_factory=dict)
    review_count: int = 0
    pr_count: int = 0
    repo_id: str | None = None

    @property
    def author_count(self) -> int:
        return len(self.authors)


def build_readiness_matrix(
    files: Sequence[PrFileFact],
    reviews: Sequence[PrReviewFact],
    member_logins: Sequence[str],
) -> dict[str, Any]:
    """Return {enabled, modules: {module: ModuleActivity}}.

    `enabled` is False when no file paths are available. Bot logins
    are excluded from member cells and review counts. When the same
    top-level module path appears in multiple repositories, entries are
    disambiguated as `<repo>/<module>` so reviews in one repository
    cannot mask unreviewed modules in another.
    """
    if not files:
        return {"enabled": False, "modules": {}}
    members = {login for login in member_logins if not is_bot(login)}

    repos_by_module: dict[str, set[str]] = {}
    for file_fact in files:
        if is_bot(file_fact.author_login):
            continue
        if file_fact.repo_id is not None:
            repos_by_module.setdefault(module_of_path(file_fact.path), set()).add(file_fact.repo_id)
    colliding_modules = {mod for mod, repo_ids in repos_by_module.items() if len(repo_ids) > 1}

    modules_by_pr: dict[tuple[str | None, int], set[str]] = {}
    pr_author_by_key: dict[tuple[str | None, int], str] = {}
    authored: dict[str, dict[str, set[tuple[str | None, int]]]] = {}
    module_repo_id: dict[str, str | None] = {}
    for file_fact in files:
        if is_bot(file_fact.author_login):
            continue
        raw_module = module_of_path(file_fact.path)
        if raw_module in colliding_modules and file_fact.repo_id is not None:
            repo_label = file_fact.repo_full_name or file_fact.repo_id
            module = f"{repo_label}/{raw_module}"
        else:
            module = raw_module
        key = file_fact.pr_key
        modules_by_pr.setdefault(key, set()).add(module)
        if file_fact.author_login:
            pr_author_by_key.setdefault(key, file_fact.author_login)
        authored.setdefault(module, {}).setdefault(file_fact.author_login, set()).add(key)
        if module not in module_repo_id and file_fact.repo_id is not None:
            module_repo_id[module] = file_fact.repo_id

    reviewed: dict[str, dict[str, int]] = {}
    review_totals: dict[str, int] = {}
    for review in reviews:
        effective_author = (
            review.author_login
            if review.author_login is not None
            else pr_author_by_key.get(review.pr_key)
        )
        if not is_peer_review(review.reviewer_login, effective_author):
            continue
        for module in modules_by_pr.get(review.pr_key, set()):
            review_totals[module] = review_totals.get(module, 0) + 1
            if review.reviewer_login in members:
                cell = reviewed.setdefault(module, {})
                cell[review.reviewer_login] = cell.get(review.reviewer_login, 0) + 1

    pr_counts: dict[str, set[tuple[str | None, int]]] = {}
    for pr_key, module_set in modules_by_pr.items():
        for module in module_set:
            pr_counts.setdefault(module, set()).add(pr_key)

    modules: dict[str, ModuleActivity] = {}
    for module in sorted({*authored, *pr_counts}):
        author_cells = authored.get(module, {})
        modules[module] = ModuleActivity(
            authors=frozenset(author_cells.keys()),
            authored_prs={login: len(prs) for login, prs in sorted(author_cells.items())},
            reviewed_counts=dict(sorted(reviewed.get(module, {}).items())),
            review_count=review_totals.get(module, 0),
            pr_count=len(pr_counts.get(module, set())),
            repo_id=module_repo_id.get(module),
        )
    return {"enabled": True, "modules": modules}


def matrix_to_dict(matrix: Mapping[str, Any], member_logins: Sequence[str]) -> dict[str, Any]:
    if not matrix.get("enabled"):
        return {"enabled": False, "modules": []}
    modules: list[dict[str, Any]] = []
    for module, activity in sorted(matrix["modules"].items()):
        cells = {
            login: {
                "authored_prs": activity.authored_prs.get(login, 0),
                "reviewed": activity.reviewed_counts.get(login, 0),
            }
            for login in sorted(member_logins)
            if not is_bot(login)
        }
        modules.append(
            {
                "module": module,
                "author_count": activity.author_count,
                "review_count": activity.review_count,
                "pr_count": activity.pr_count,
                "members": cells,
            }
        )
    return {"enabled": True, "modules": modules}


def module_facts(activity: ModuleActivity) -> dict[str, Any]:
    return {
        "module_author_count": activity.author_count,
        "module_review_count": activity.review_count,
        "module_pr_count": activity.pr_count,
    }


def coverage_risk_modules(matrix: Mapping[str, Any]) -> list[str]:
    if not matrix.get("enabled"):
        return []
    return [
        module
        for module, activity in sorted(matrix["modules"].items())
        if activity.author_count == 1 and activity.review_count == 0
    ]


def evaluate_coverage_risks(
    rule: Any,
    matrix: Mapping[str, Any],
    ai_reason_by_module: Mapping[str, str] | None = None,
    *,
    ai_flag_enabled: bool = False,
) -> list[dict[str, Any]]:
    """Evaluate `module_coverage_risk` per module. Disabled matrix -> no findings."""
    from app.rules.engine import evaluate_rule

    if not matrix.get("enabled"):
        return []
    reasons = ai_reason_by_module or {}
    payloads: list[dict[str, Any]] = []
    for module in coverage_risk_modules(matrix):
        activity: ModuleActivity = matrix["modules"][module]
        finding = evaluate_rule(rule, module_facts(activity), scope_entity=module)
        if finding is None:
            continue
        payload = finding.to_dict()
        payload["module"] = module
        if activity.repo_id is not None:
            payload["repo_id"] = activity.repo_id
        payload["ai_annotation"] = (
            reasons.get(module) if ai_flag_enabled and module in reasons else None
        )
        payloads.append(payload)
    return payloads


def files_from_rows(
    rows: Iterable[tuple[int, str, str | None] | tuple[int, str, str | None, str | None]],
) -> list[PrFileFact]:
    """Build file facts from (pr_number, path, author_login[, repo_id]) rows."""
    result: list[PrFileFact] = []
    for row in rows:
        number, path, author = row[0], row[1], row[2]
        if author is None:
            continue
        repo_id = row[3] if len(row) == 4 else None
        result.append(PrFileFact(pr_number=number, path=path, author_login=author, repo_id=repo_id))
    return result
