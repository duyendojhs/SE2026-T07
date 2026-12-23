"""Static AST architecture boundary guards for the backend (ADR-015 parity)."""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

APP_ROOT = Path(__file__).resolve().parents[1] / "app"

PURE_RULE_FILES = {
    "app/rules/engine.py",
    "app/rules/loader.py",
    "app/rules/models.py",
    "app/rules/registry.py",
    "app/rules/review_depth.py",
}
PURE_AI_FILES = {
    "app/ai/eval.py",
    "app/ai/facts.py",
    "app/ai/fallback.py",
    "app/ai/mock.py",
    "app/ai/prompt.py",
    "app/ai/service.py",
    "app/ai/validator.py",
}
PURE_FORBIDDEN_IMPORTS = (
    "sqlmodel",
    "sqlalchemy",
    "app.db",
    "app.models",
    "app.github",
    "httpx",
)
AI_FORBIDDEN_IMPORTS = ("app.github", "app.ingestion", "app.auth")
HTTP_CLIENT_MODULES = ("httpx", "requests", "urllib.request")
HTTP_ALLOWED_PREFIXES = ("app/github/",)
HTTP_ALLOWED_FILES = {"app/auth/oauth.py", "app/ai/providers.py"}
FORBIDDEN_MODEL_COLUMNS = {
    "patch",
    "diff",
    "blob",
    "file_content",
    "raw_content",
    "comment_body",
    "commit_body",
    "source_code",
}


def _matches(module: str, prefix: str) -> bool:
    return module == prefix or module.startswith(f"{prefix}.")


def _resolve_relative(rel_path: str, level: int, module: str | None) -> str:
    package_parts = rel_path.removesuffix(".py").split("/")[:-1]
    if level > len(package_parts):
        base: list[str] = []
    else:
        base = package_parts[: len(package_parts) - level + 1]
    if module:
        return ".".join([*base, module])
    return ".".join(base)


def _iter_imported_modules(tree: ast.AST, rel_path: str) -> list[str]:
    modules: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            modules.extend(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            resolved = (
                _resolve_relative(rel_path, node.level, node.module)
                if node.level > 0
                else (node.module or "")
            )
            if resolved:
                modules.append(resolved)
                for alias in node.names:
                    if alias.name != "*":
                        modules.append(f"{resolved}.{alias.name}")
    return modules


def _is_sqlmodel_table(node: ast.ClassDef) -> bool:
    bases = {
        base.id if isinstance(base, ast.Name) else ""
        for base in node.bases
    }
    if "SQLModel" not in bases:
        return False
    return any(
        kw.arg == "table" and isinstance(kw.value, ast.Constant) and kw.value.value is True
        for kw in node.keywords
    )


def find_boundary_violations(source: str, rel_path: str) -> list[str]:
    normalized = rel_path.replace("\\", "/")
    tree = ast.parse(source, filename=normalized)
    imported = _iter_imported_modules(tree, normalized)
    violations: list[str] = []

    if normalized in PURE_RULE_FILES:
        for mod in imported:
            if any(_matches(mod, bad) for bad in PURE_FORBIDDEN_IMPORTS):
                violations.append(
                    f"Architecture violation in {normalized}: pure rule evaluator cannot "
                    f"import '{mod}'. Move DB/IO access to app/rules/runner.py and pass "
                    "deterministic facts in."
                )

    if normalized in PURE_AI_FILES:
        for mod in imported:
            if any(_matches(mod, bad) for bad in PURE_FORBIDDEN_IMPORTS):
                violations.append(
                    f"Architecture violation in {normalized}: pure AI module cannot "
                    f"import '{mod}'. Pass allowlisted CitedFact objects from app/ai/qa.py "
                    "or app/api/."
                )

    if normalized.startswith("app/ai/"):
        for mod in imported:
            if any(_matches(mod, bad) for bad in AI_FORBIDDEN_IMPORTS):
                violations.append(
                    f"Architecture violation in {normalized}: AI module cannot import "
                    f"'{mod}'. Keep app/ai/ isolated from GitHub, ingestion, and auth."
                )

    is_http_allowed = normalized in HTTP_ALLOWED_FILES or normalized.startswith(
        HTTP_ALLOWED_PREFIXES
    )
    if not is_http_allowed:
        for mod in imported:
            if any(_matches(mod, bad) for bad in HTTP_CLIENT_MODULES):
                violations.append(
                    f"Architecture violation in {normalized}: direct HTTP client '{mod}' "
                    "forbidden outside app/github/, app/auth/oauth.py, or "
                    "app/ai/providers.py."
                )

    if normalized == "app/models.py":
        for node in ast.walk(tree):
            if isinstance(node, ast.ClassDef) and _is_sqlmodel_table(node):
                for stmt in node.body:
                    name: str | None = None
                    if isinstance(stmt, ast.AnnAssign) and isinstance(stmt.target, ast.Name):
                        name = stmt.target.id
                    elif isinstance(stmt, ast.Assign):
                        for target in stmt.targets:
                            if isinstance(target, ast.Name) and not target.id.startswith("_"):
                                name = target.id
                    if name in FORBIDDEN_MODEL_COLUMNS:
                        violations.append(
                            f"Architecture violation in {normalized}: model '{node.name}' "
                            f"defines forbidden content column '{name}' (violates metadata-only "
                            "contract I-01..I-03)."
                        )

    return sorted(set(violations))


def test_backend_source_respects_architecture_boundaries() -> None:
    violations: list[str] = []
    for path in sorted(APP_ROOT.rglob("*.py")):
        rel = path.relative_to(APP_ROOT.parent).as_posix()
        violations.extend(
            find_boundary_violations(path.read_text(encoding="utf-8"), rel)
        )
    assert violations == [], "\n".join(violations)


@pytest.mark.parametrize(
    ("rel_path", "source", "expected_snippet"),
    [
        (
            "app/rules/engine.py",
            "from sqlmodel import Session\n",
            "app/rules/runner.py",
        ),
        (
            "app/rules/review_depth.py",
            "from ..models import PullRequest\n",
            "app/rules/runner.py",
        ),
        (
            "app/ai/service.py",
            "import sqlalchemy\n",
            "app/ai/qa.py",
        ),
        (
            "app/ai/prompt.py",
            "from app.db import engine\n",
            "app/ai/qa.py",
        ),
        (
            "app/ai/qa.py",
            "from app.github.client import GitHubClient\n",
            "isolated from GitHub, ingestion, and auth",
        ),
        (
            "app/ai/providers.py",
            "from app import auth\n",
            "isolated from GitHub, ingestion, and auth",
        ),
        (
            "app/metrics/service.py",
            "import httpx\n",
            "direct HTTP client 'httpx' forbidden",
        ),
        (
            "app/rules/runner.py",
            "from urllib import request\n",
            "direct HTTP client 'urllib.request' forbidden",
        ),
        (
            "app/models.py",
            "from sqlmodel import SQLModel\nclass PullRequest(SQLModel, table=True):\n    patch: str\n",
            "forbidden content column 'patch'",
        ),
    ],
)
def test_boundary_checker_catches_synthetic_violations(
    rel_path: str,
    source: str,
    expected_snippet: str,
) -> None:
    violations = find_boundary_violations(source, rel_path)
    assert violations, f"expected violation for {rel_path}"
    assert any(expected_snippet in msg for msg in violations), violations


@pytest.mark.parametrize(
    ("rel_path", "source"),
    [
        ("app/rules/runner.py", "from sqlmodel import Session\n"),
        ("app/ai/qa.py", "from sqlmodel import Session\nfrom app.models import Finding\n"),
        ("app/ai/providers.py", "import httpx\n"),
        ("app/auth/oauth.py", "import httpx\n"),
        ("app/github/client.py", "import httpx\n"),
        ("app/models.py", "from sqlmodel import SQLModel\nclass PrFile(SQLModel, table=True):\n    path: str\n"),
    ],
)
def test_boundary_checker_allows_verified_orchestrators_and_clients(
    rel_path: str,
    source: str,
) -> None:
    assert find_boundary_violations(source, rel_path) == []
