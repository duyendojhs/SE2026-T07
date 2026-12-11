"""Collaboration graph builder (FR-16b, issue #63).

Nodes are members and modules. Edges are counts only: reviews,
member-module authorship, and module co-changes within one PR.
No centrality, score, or rank field exists in the payload (ADR-009).
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from itertools import combinations
from typing import Any

from app.metrics.service import is_bot

ROOT_MODULE = "(root)"


def module_of_path(path: str) -> str:
    parts = [segment for segment in path.split("/") if segment]
    if len(parts) <= 1:
        return ROOT_MODULE
    return parts[0]


def member_node_id(login: str) -> str:
    return f"member:{login}"


def module_node_id(module: str) -> str:
    return f"module:{module}"


def build_graph(
    member_logins: Sequence[str],
    review_pairs: Iterable[tuple[str, str]],
    member_modules: Iterable[tuple[str, str]],
    pr_module_sets: Iterable[Iterable[str]],
) -> dict[str, Any]:
    members = sorted({login for login in member_logins if not is_bot(login)})
    member_set = set(members)

    review_counts: dict[tuple[str, str], int] = {}
    for reviewer, author in review_pairs:
        if reviewer in member_set and author in member_set and reviewer != author:
            key = (reviewer, author)
            review_counts[key] = review_counts.get(key, 0) + 1

    authorship_counts: dict[tuple[str, str], int] = {}
    modules: set[str] = set()
    for login, module in member_modules:
        if login in member_set:
            modules.add(module)
            key = (login, module)
            authorship_counts[key] = authorship_counts.get(key, 0) + 1

    cochange_counts: dict[tuple[str, str], int] = {}
    for module_set in pr_module_sets:
        distinct = sorted(set(module_set))
        modules.update(distinct)
        for first, second in combinations(distinct, 2):
            key = (first, second)
            cochange_counts[key] = cochange_counts.get(key, 0) + 1

    nodes: list[dict[str, Any]] = [
        {"id": member_node_id(login), "kind": "member", "label": login} for login in members
    ]
    nodes.extend(
        {"id": module_node_id(module), "kind": "module", "label": module}
        for module in sorted(modules)
    )

    edges: list[dict[str, Any]] = []
    for (reviewer, author), count in sorted(review_counts.items()):
        edges.append(
            {
                "source": member_node_id(reviewer),
                "target": member_node_id(author),
                "kind": "review",
                "count": count,
            }
        )
    for (login, module), count in sorted(authorship_counts.items()):
        edges.append(
            {
                "source": member_node_id(login),
                "target": module_node_id(module),
                "kind": "authored_in_module",
                "count": count,
            }
        )
    for (first, second), count in sorted(cochange_counts.items()):
        edges.append(
            {
                "source": module_node_id(first),
                "target": module_node_id(second),
                "kind": "co_change",
                "count": count,
            }
        )
    edges.sort(key=lambda edge: (edge["kind"], edge["source"], edge["target"]))
    return {"nodes": nodes, "edges": edges}
