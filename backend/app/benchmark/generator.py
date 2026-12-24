"""Deterministic, metadata-only synthetic team dataset generator.

Scenario labels are authored here as a versioned design input. This module
intentionally does not import the production rules, metrics, or evaluator.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import random
import re
import sys
import uuid
from collections import Counter
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

GENERATOR_VERSION = "1.2.0-proposed"
EXTENDED_GENERATOR_VERSION = "1.3.0-proposed"
SCHEMA_VERSION = "1.0"
MASTER_SEED = 20261001
WINDOW_START = datetime(2025, 1, 1, tzinfo=UTC)
AS_OF = datetime(2025, 3, 26, tzinfo=UTC)
NAMESPACE = uuid.UUID("fc187bcb-e6d5-4c97-a95d-36c4d614c80a")
RULE_VERSIONS = {
    "module_coverage_risk": 1,
    "review_concentration": 2,
    "review_latency": 2,
    "review_too_fast": 1,
    "stale_issue": 1,
    "stale_pr": 1,
    "wip_limit": 1,
}
TEAM_RULES = ("stale_pr", "stale_issue", "wip_limit", "review_concentration", "review_latency")
ARCHETYPES = (
    ("healthy_collaboration", "Timely, balanced collaboration; negative controls."),
    ("stale_work", "Unresolved work with deliberately prolonged inactivity."),
    ("excessive_wip", "Concurrent unfinished non-draft pull requests."),
    ("review_bottleneck", "Human first-review delays across a collaboration window."),
    ("review_concentration", "Human review activity concentrated among few reviewers."),
    ("superficial_review", "Large changes with fast approvals and little review discussion."),
    ("module_coverage_risk", "Modules with narrow authorship and missing review activity."),
)
EDGE_TYPES = ("noisy", "missing_data", "bot_heavy", "revert_heavy")
EXTENSION_SCENARIO_TYPES = (
    "review_latency_jitter",
    "wip_boundary_triplet",
    "deadline_week_burst",
    "partial_missing_review_timestamps",
    "sparse_low_volume_noisy",
    "mixed_signal_stale_pr",
)
ARCHETYPE_RULES = {
    "healthy_collaboration": (),
    "stale_work": ("stale_pr", "stale_issue"),
    "excessive_wip": ("wip_limit",),
    "review_bottleneck": ("review_latency",),
    "review_concentration": ("review_concentration",),
    "superficial_review": ("review_too_fast",),
    "module_coverage_risk": ("module_coverage_risk",),
    "noisy": ("stale_pr",),
    "missing_data": ("review_latency",),
    # Bot activity is a contextual edge case; bots must not create human-risk labels.
    "bot_heavy": (),
    "revert_heavy": ("module_coverage_risk",),
}
FORBIDDEN_KEYS = {
    "body",
    "comment_body",
    "commit_body",
    "diff",
    "patch",
    "blob",
    "file_content",
    "raw_content",
    "source_code",
    "password",
    "token",
    "authorization",
    "secret",
}


def _stable_seed(master: int, team_id: str) -> int:
    digest = hashlib.sha256(f"se2026-t07-v1\0{master}\0{team_id}".encode()).digest()
    return int.from_bytes(digest[:8], "big")


def _uid(value: str) -> str:
    return str(uuid.uuid5(NAMESPACE, value))


def _stamp(value: datetime | None) -> str | None:
    return (
        value.astimezone(UTC).isoformat(timespec="seconds").replace("+00:00", "Z")
        if value
        else None
    )


def _line(value: Any) -> bytes:
    return (
        json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False) + "\n"
    ).encode("utf-8")


def _hours(rng: random.Random, low: int, high: int) -> int:
    return rng.randint(low, high)


def _scenario(team_id: str, archetype: str, edge: str | None, index: int) -> dict[str, Any]:
    targets = ARCHETYPE_RULES[archetype]
    anomaly = []
    for rule in targets:
        boundary_negative = index == 7 and rule in {
            "review_latency",
            "review_too_fast",
            "wip_limit",
        }
        anomaly.append(
            {
                "injection_id": f"{team_id}:{rule}:primary",
                "type": rule,
                "unit": "module"
                if rule == "module_coverage_risk"
                else "pull_request"
                if rule == "review_too_fast"
                else "team",
                "severity_profile": "near_boundary"
                if index == 7
                else "clear"
                if index < 6
                else "mixed",
                "start": _stamp(WINDOW_START + timedelta(days=28)),
                "end": _stamp(AS_OF),
                "intended_label": (
                    "unobservable"
                    if edge == "missing_data" and rule == "review_latency"
                    else "negative"
                    if boundary_negative
                    else "positive"
                ),
                "expected_observability": "limited" if edge == "missing_data" else "sufficient",
                **({"target_pull_request_number": 1} if rule == "review_too_fast" else {}),
                **({"target_module": "risk"} if rule == "module_coverage_risk" else {}),
            }
        )
    observation_overrides = (
        [
            {
                "rule_id": "review_concentration",
                "evaluation_unit": "team",
                "intended_label": "unobservable",
                "reason": "insufficient_human_review_observations",
            }
        ]
        if edge == "missing_data"
        else []
    )
    if edge:
        anomaly.append(
            {
                "injection_id": f"{team_id}:{edge}:context",
                "type": f"{edge}_activity",
                "unit": "team",
                "severity_profile": "mixed",
                "start": _stamp(WINDOW_START),
                "end": _stamp(AS_OF),
                "intended_label": "contextual_only",
                "expected_observability": "not_a_shipped_rule",
            }
        )
    return {
        "team_id": team_id,
        "archetype": archetype,
        "edge_type": edge,
        "anomalies": anomaly,
        "observation_overrides": observation_overrides,
    }


def _generate_team(
    master_seed: int,
    team_id: str,
    archetype: str,
    index: int,
    edge: str | None,
    scenario: dict[str, Any],
) -> tuple[dict[str, Any], dict[str, Any]]:
    team_seed = _stable_seed(master_seed, team_id)
    rng = random.Random(team_seed)
    tenant_id = _uid(f"{team_id}:tenant")
    repo_id = _uid(f"{team_id}:repo")
    users = [f"synthetic-{team_id[-3:]}-human-{n:02d}" for n in range(1, 7)]
    bot = f"synthetic-{team_id[-3:]}-automation[bot]"
    members = [
        {
            "id": _uid(f"{team_id}:member:{login}"),
            "tenant_id": tenant_id,
            "github_id": 10000 + i,
            "login": login,
            "display_name": None,
            "role": "member",
            "timezone": "UTC",
            "active": True,
            "created_at": _stamp(WINDOW_START),
        }
        for i, login in enumerate(users + ([bot] if edge == "bot_heavy" else []))
    ]
    consents = [
        {
            "id": _uid(f"{team_id}:consent:{m['id']}"),
            "tenant_id": tenant_id,
            "member_id": m["id"],
            "scope_item": "ai_signal",
            "consent_version": 1,
            "granted_at": _stamp(WINDOW_START),
            "withdrawn_at": None,
        }
        for m in members
        if not str(m["login"]).endswith("[bot]")
    ]
    repo = {
        "id": repo_id,
        "tenant_id": tenant_id,
        "github_id": 20000 + int(team_id[-3:]),
        "full_name": f"synthetic/{team_id}",
        "default_branch": "main",
        "private": False,
        "connected_at": _stamp(WINDOW_START),
        "last_synced_at": _stamp(AS_OF),
        "sync_status": "ready",
    }
    targeted = set(ARCHETYPE_RULES[archetype])
    if edge == "noisy":
        targeted.update(("stale_pr",))
    if edge == "missing_data":
        targeted.update(("review_latency",))
    if edge == "revert_heavy":
        targeted.update(("module_coverage_risk",))

    issues: list[dict[str, Any]] = []
    for n in range(1, 9):
        issue_day = rng.randint(0, 60) if edge == "noisy" else 5 * n + rng.randint(0, 2)
        created = WINDOW_START + timedelta(days=issue_day)
        stale = "stale_issue" in targeted and n == 1
        closed = None if stale else created + timedelta(days=rng.randint(2, 20))
        activity: datetime | None = (
            created + timedelta(days=1) if closed else created + timedelta(days=21 if stale else 5)
        )
        if stale and index == 7:
            activity = AS_OF - timedelta(days=14)
        if edge == "missing_data" and n == 2:
            activity = None
        issues.append(
            {
                "id": _uid(f"{team_id}:issue:{n}"),
                "tenant_id": tenant_id,
                "repo_id": repo_id,
                "github_id": 30000 + n,
                "number": n,
                "title": f"Synthetic issue {n}",
                "state": "open" if closed is None else "closed",
                "author_login": users[(n - 1) % len(users)],
                "assignee_logins": [],
                "labels": ["synthetic"],
                "created_at": _stamp(created),
                "updated_at": _stamp(AS_OF),
                "closed_at": _stamp(closed),
                "last_activity_at": _stamp(activity),
                "milestone_title": None,
            }
        )

    prs: list[dict[str, Any]] = []
    reviews: list[dict[str, Any]] = []
    comments: list[dict[str, Any]] = []
    commits: list[dict[str, Any]] = []
    pr_files: list[dict[str, Any]] = []
    base_pr_count = 12 + rng.randint(0, 4) if edge == "noisy" else 8 + rng.randint(0, 3)
    open_target = (5 if index == 7 else 6) if "wip_limit" in targeted else 1 + rng.randint(0, 2)
    fast_target_used = False
    for n in range(1, base_pr_count + 1):
        pr_day = rng.randint(0, 60) if edge == "noisy" else 6 * n + rng.randint(0, 3)
        created = WINDOW_START + timedelta(days=pr_day)
        is_open = n <= open_target
        stale = "stale_pr" in targeted and n == 1
        # Variant 7 is a deliberately difficult scenario close to the rule boundary.
        large_fast = "review_too_fast" in targeted and not fast_target_used
        if large_fast:
            fast_target_used = True
        author = users[(n - 1) % len(users)]
        module = "risk" if "module_coverage_risk" in targeted and n == 1 else "shared"
        additions = 240 + rng.randint(0, 90)
        deletions = 120 + rng.randint(0, 40)
        if large_fast:
            additions, deletions = (300, 99) if index == 7 else (320, 100)
        merged = None if is_open else created + timedelta(days=rng.randint(3, 14))
        closed_at = None if merged or is_open else created + timedelta(days=8)
        last_activity = (
            (AS_OF - timedelta(days=20 + rng.randint(0, 3)))
            if stale
            else (merged or (AS_OF - timedelta(days=1)))
        )
        if stale and index == 7:
            last_activity = AS_OF - timedelta(days=14)
        updated = AS_OF
        pr = {
            "id": _uid(f"{team_id}:pr:{n}"),
            "tenant_id": tenant_id,
            "repo_id": repo_id,
            "github_id": 40000 + n,
            "number": n,
            "title": f"Synthetic change {n}",
            "state": "open" if is_open else "merged",
            "author_login": author,
            "created_at": _stamp(created),
            "updated_at": _stamp(updated),
            "merged_at": _stamp(merged),
            "closed_at": _stamp(closed_at),
            "is_draft": False,
            "additions": additions,
            "deletions": deletions,
            "changed_files": 1,
            "base_branch": "main",
            "head_sha": hashlib.sha256(f"{team_id}:head:{n}".encode()).hexdigest(),
            "merge_commit_sha": hashlib.sha256(f"{team_id}:merge:{n}".encode()).hexdigest()
            if merged
            else None,
            "ai_signal": False,
            "last_activity_at": _stamp(last_activity),
        }
        prs.append(pr)
        path = f"{module}/unit_{n:02d}.py"
        if not (edge == "missing_data" and n == 2):
            pr_files.append(
                {
                    "id": _uid(f"{team_id}:file:{n}"),
                    "tenant_id": tenant_id,
                    "repo_id": repo_id,
                    "pr_id": pr["id"],
                    "path": path,
                    "additions": additions,
                    "deletions": deletions,
                }
            )
        if not ("module_coverage_risk" in targeted and n == 1):
            # Human reviews exist on ordinary work; special archetypes alter their distribution/timing.
            if "review_concentration" in targeted:
                reviewers = [users[0] if index != 7 or n <= 4 else users[1]]
            else:
                reviewers = [users[(n + j) % len(users)] for j in range(1, 3)]
            delay: float = (
                72
                if "review_latency" in targeted
                else rng.randint(2, 96)
                if edge == "noisy"
                else 12 + rng.randint(0, 18)
            )
            if index == 7 and "review_latency" in targeted:
                delay = 48
            if edge == "missing_data" and n <= 6:
                reviewers = []
            if large_fast:
                reviewers = [users[(n + 1) % len(users)]]
                delay = 2 / 60
            for j, login in enumerate(reviewers):
                submitted = created + timedelta(hours=delay + j)
                reviews.append(
                    {
                        "id": _uid(f"{team_id}:review:{n}:{j}"),
                        "tenant_id": tenant_id,
                        "pr_id": pr["id"],
                        "github_id": 50000 + n * 10 + j,
                        "reviewer_login": login,
                        "state": "APPROVED" if j == 0 else "COMMENTED",
                        "submitted_at": _stamp(submitted),
                    }
                )
                if j == 0 and not large_fast:
                    comments.append(
                        {
                            "id": _uid(f"{team_id}:comment:{n}:{j}"),
                            "tenant_id": tenant_id,
                            "repo_id": repo_id,
                            "github_id": 60000 + n * 10 + j,
                            "parent_type": "pull_request",
                            "parent_id": n,
                            "author_login": login,
                            "created_at": _stamp(submitted),
                            "updated_at": _stamp(submitted),
                            "body_length": 64 + n,
                            "has_code_block": bool(n % 2),
                        }
                    )
        commit_n = 3 if edge == "revert_heavy" else 1 + rng.randint(0, 2)
        for j in range(commit_n):
            subject = (
                "Revert synthetic change"
                if edge == "revert_heavy" and j % 2 == 1
                else f"Synthetic update {n}.{j}"
            )
            commits.append(
                {
                    "id": _uid(f"{team_id}:commit:{n}:{j}"),
                    "tenant_id": tenant_id,
                    "repo_id": repo_id,
                    "sha": hashlib.sha256(f"{team_id}:commit:{n}:{j}".encode()).hexdigest(),
                    "author_login": author,
                    "committed_at": _stamp(created + timedelta(hours=2 + j)),
                    "message_subject": subject,
                    "ai_coauthored": False,
                    "pr_id": pr["id"],
                }
            )
        if edge == "bot_heavy":
            reviews.append(
                {
                    "id": _uid(f"{team_id}:bot-review:{n}"),
                    "tenant_id": tenant_id,
                    "pr_id": pr["id"],
                    "github_id": 70000 + n,
                    "reviewer_login": bot,
                    "state": "APPROVED",
                    "submitted_at": _stamp(created + timedelta(hours=1)),
                }
            )
        if edge == "missing_data" and n == 1:
            reviews.append(
                {
                    "id": _uid(f"{team_id}:undated-review:{n}"),
                    "tenant_id": tenant_id,
                    "pr_id": pr["id"],
                    "github_id": 71000 + n,
                    "reviewer_login": users[0],
                    "state": "COMMENTED",
                    "submitted_at": None,
                }
            )
    data = {
        "schema_version": SCHEMA_VERSION,
        "team_id": team_id,
        "team_seed": team_seed,
        "observation_window": {"start": _stamp(WINDOW_START), "end": _stamp(AS_OF)},
        "tenant": {
            "id": tenant_id,
            "slug": team_id,
            "name": f"Synthetic {team_id}",
            "timezone": "UTC",
        },
        "repository": repo,
        "members": members,
        "consents": consents,
        "issues": issues,
        "pull_requests": prs,
        "reviews": sorted(reviews, key=lambda x: (x["pr_id"], x["submitted_at"] or "", x["id"])),
        "commits": sorted(commits, key=lambda x: (x["committed_at"], x["id"])),
        "comments": sorted(comments, key=lambda x: x["id"]),
        "pr_files": sorted(pr_files, key=lambda x: (x["pr_id"], x["path"])),
    }
    truth = _ground_truth(data, scenario)
    return data, truth


def _ground_truth(data: dict[str, Any], scenario: dict[str, Any]) -> dict[str, Any]:
    team_id = data["team_id"]
    scenario_labels: dict[tuple[str, str, str], str] = {}
    prs_by_number = {pr["number"]: pr for pr in data["pull_requests"]}
    modules = {file["path"].split("/")[0] for file in data["pr_files"]}
    for anomaly in scenario["anomalies"]:
        rule = anomaly["type"]
        if rule not in RULE_VERSIONS:
            continue
        evaluation_unit = anomaly["unit"]
        if evaluation_unit == "team":
            unit_id = team_id
        elif evaluation_unit == "pull_request":
            pr_number = anomaly["target_pull_request_number"]
            unit_id = prs_by_number[pr_number]["id"]
        elif evaluation_unit == "module":
            unit_id = f"{team_id}:{anomaly['target_module']}"
            if anomaly["target_module"] not in modules:
                raise ValueError(
                    f"scenario targets an unobserved module: {team_id}:{anomaly['target_module']}"
                )
        else:
            raise ValueError(f"unsupported scenario evaluation unit: {evaluation_unit}")
        scenario_labels[(rule, evaluation_unit, unit_id)] = anomaly["intended_label"]
    for override in scenario["observation_overrides"]:
        if override["evaluation_unit"] != "team":
            raise ValueError(
                f"unsupported observation override unit: {override['evaluation_unit']}"
            )
        scenario_labels[(override["rule_id"], override["evaluation_unit"], team_id)] = override[
            "intended_label"
        ]

    labels: list[dict[str, Any]] = []
    for rule in TEAM_RULES:
        label = scenario_labels.get((rule, "team", team_id), "negative")
        labels.append(
            {
                "rule_id": rule,
                "rule_version": RULE_VERSIONS[rule],
                "evaluation_unit": "team",
                "unit_id": team_id,
                "label": label,
                "observability": "limited" if label == "unobservable" else "sufficient",
                "scenario_source": "injection_plan_v1",
            }
        )

    for pr in data["pull_requests"]:
        label = scenario_labels.get(("review_too_fast", "pull_request", pr["id"]), "negative")
        labels.append(
            {
                "rule_id": "review_too_fast",
                "rule_version": 1,
                "evaluation_unit": "pull_request",
                "unit_id": pr["id"],
                "label": label,
                "observability": "sufficient",
                "scenario_source": "injection_plan_v1",
            }
        )

    for module in sorted(modules):
        unit_id = f"{team_id}:{module}"
        label = scenario_labels.get(("module_coverage_risk", "module", unit_id), "negative")
        labels.append(
            {
                "rule_id": "module_coverage_risk",
                "rule_version": 1,
                "evaluation_unit": "module",
                "unit_id": unit_id,
                "label": label,
                "observability": "sufficient",
                "scenario_source": "injection_plan_v1",
            }
        )
    return {
        "team_id": team_id,
        "labels": sorted(
            labels, key=lambda item: (item["rule_id"], item["evaluation_unit"], item["unit_id"])
        ),
    }


def _inventory_hash(files: dict[str, bytes]) -> str:
    material = "".join(
        f"{name}\0{hashlib.sha256(content).hexdigest()}\n"
        for name, content in sorted(files.items())
    )
    return hashlib.sha256(material.encode("utf-8")).hexdigest()


def build_artifacts(seed: int = MASTER_SEED) -> dict[str, bytes]:
    if not isinstance(seed, int) or isinstance(seed, bool):
        raise TypeError("seed must be an integer")
    # Expand the seven documented archetypes into eight independently seeded teams each.
    team_specs = [
        (f"team-{n:03d}", name, offset, None)
        for group, (name, _) in enumerate(ARCHETYPES)
        for offset, n in enumerate(range(group * 8 + 1, group * 8 + 9))
    ]
    edge_specs = [(f"edge-{56 + i:03d}", edge, 0, edge) for i, edge in enumerate(EDGE_TYPES, 1)]
    data_rows: list[bytes] = []
    truth_rows: list[bytes] = []
    manifest_teams: list[dict[str, Any]] = []
    for team_id, archetype, index, edge in [*team_specs, *edge_specs]:
        scenario = _scenario(team_id, archetype, edge, index)
        data, truth = _generate_team(seed, team_id, archetype, index, edge, scenario)
        data_rows.append(_line(data))
        truth_rows.append(_line(truth))
        manifest_teams.append(
            {
                "team_id": team_id,
                "team_seed": data["team_seed"],
                "archetype": archetype,
                "edge_type": edge,
                "injected_anomalies": scenario["anomalies"],
                "observation_overrides": scenario["observation_overrides"],
                "ground_truth_ref": f"ground_truth.jsonl:{team_id}",
            }
        )
    dataset = b"".join(data_rows)
    ground_truth = b"".join(truth_rows)
    files = {"teams.jsonl": dataset, "ground_truth.jsonl": ground_truth}
    manifest: dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        "generator_version": GENERATOR_VERSION,
        "master_seed": seed,
        "observation_window": {"start": _stamp(WINDOW_START), "end": _stamp(AS_OF)},
        "team_count": 60,
        "archetype_distribution": {name: 8 for name, _ in ARCHETYPES},
        "edge_team_distribution": {edge: 1 for edge in EDGE_TYPES},
        "files": {
            name: {"sha256": hashlib.sha256(content).hexdigest(), "bytes": len(content)}
            for name, content in sorted(files.items())
        },
        "dataset_sha256": _inventory_hash(files),
        "ground_truth_approval_status": "proposed_pending_human_review",
        "rule_compatibility": RULE_VERSIONS,
        "team_entries": manifest_teams,
        "known_limitations": [
            "Proposed archetype taxonomy and labels require human approval.",
            "Synthetic event patterns do not represent real student activity.",
            "Revert metadata is contextual; no shipped rule consumes it.",
        ],
    }
    artifacts = {
        "teams.jsonl": dataset,
        "ground_truth.jsonl": ground_truth,
        "manifest.json": _line(manifest),
    }
    return artifacts


def _extension_anomaly(
    rule_id: str,
    label: str,
    *,
    threshold: float,
    expected_value: float,
    operator: str,
    rationale: str,
) -> dict[str, Any]:
    return {
        "injection_id": f"extension:{rule_id}:{expected_value}",
        "type": rule_id,
        "unit": "team",
        "severity_profile": "boundary_regression",
        "start": _stamp(WINDOW_START),
        "end": _stamp(AS_OF),
        "intended_label": label,
        "expected_observability": "sufficient",
        "threshold": threshold,
        "operator": operator,
        "expected_value": expected_value,
        "ground_truth_rationale": rationale,
    }


def _replace_reviews(
    data: dict[str, Any],
    delays_hours: list[float | None],
    *,
    reviewer_logins: list[str] | None = None,
) -> None:
    team_id = str(data["team_id"])
    tenant_id = data["tenant"]["id"]
    repo_id = data["repository"]["id"]
    members = [
        member["login"] for member in data["members"] if not member["login"].endswith("[bot]")
    ]
    if reviewer_logins is None:
        reviewer_logins = [members[index % len(members)] for index in range(len(delays_hours))]
    if len(reviewer_logins) != len(delays_hours):
        raise ValueError("reviewer count must match deterministic delay observations")
    reviews: list[dict[str, Any]] = []
    comments: list[dict[str, Any]] = []
    for index, (pr, delay, login) in enumerate(
        zip(data["pull_requests"], delays_hours, reviewer_logins, strict=True), start=1
    ):
        created_at = datetime.fromisoformat(pr["created_at"])
        submitted_at = created_at + timedelta(hours=delay) if delay is not None else None
        reviews.append(
            {
                "id": _uid(f"{team_id}:extension-review:{index}"),
                "tenant_id": tenant_id,
                "pr_id": pr["id"],
                "github_id": 80000 + int(team_id[-3:]) * 20 + index,
                "reviewer_login": login,
                "state": "APPROVED" if delay is not None else "COMMENTED",
                "submitted_at": _stamp(submitted_at),
            }
        )
        if submitted_at is not None:
            comments.append(
                {
                    "id": _uid(f"{team_id}:extension-comment:{index}"),
                    "tenant_id": tenant_id,
                    "repo_id": repo_id,
                    "github_id": 90000 + int(team_id[-3:]) * 20 + index,
                    "parent_type": "pull_request",
                    "parent_id": pr["number"],
                    "author_login": login,
                    "created_at": _stamp(submitted_at),
                    "updated_at": _stamp(submitted_at),
                    "body_length": 48 + index,
                    "has_code_block": bool(index % 2),
                }
            )
    data["reviews"] = sorted(
        reviews, key=lambda row: (row["pr_id"], row["submitted_at"] or "", row["id"])
    )
    data["comments"] = sorted(comments, key=lambda row: row["id"])


def _retain_prs(data: dict[str, Any], count: int) -> None:
    kept = data["pull_requests"][:count]
    kept_ids = {pr["id"] for pr in kept}
    kept_numbers = {pr["number"] for pr in kept}
    data["pull_requests"] = kept
    data["reviews"] = [row for row in data["reviews"] if row["pr_id"] in kept_ids]
    data["pr_files"] = [row for row in data["pr_files"] if row["pr_id"] in kept_ids]
    data["commits"] = [row for row in data["commits"] if row["pr_id"] in kept_ids]
    data["comments"] = [
        row
        for row in data["comments"]
        if row["parent_type"] != "pull_request" or row["parent_id"] in kept_numbers
    ]


def _extension_specs() -> list[dict[str, Any]]:
    """Human-authored expectations, fixed before running the rule evaluator."""
    specs: list[dict[str, Any]] = []
    latency_cases = (
        ("team-061", "below_48h", [42, 45, 46, 47, 48, 48, 49, 50], "negative", 47.5),
        ("team-062", "exactly_48h", [45, 46, 47, 48, 48, 49, 50, 51], "negative", 48.0),
        ("team-063", "above_48h", [46, 47, 48, 49, 49, 50, 51, 52], "positive", 49.0),
    )
    for team_id, variant, delays, label, median in latency_cases:
        specs.append(
            {
                "team_id": team_id,
                "scenario_type": "review_latency_jitter",
                "variant": variant,
                "delays": delays,
                "expected_label": label,
                "threshold": 48,
                "expected_value": median,
                "operator": ">",
                "purpose": (
                    "Test deterministic observations immediately below, at, and above the shipped "
                    "median latency threshold."
                ),
                "rationale": (
                    f"The hand-calculated median of eight scheduled delays is {median} hours; "
                    "review_latency fires only when the median is greater than 48 hours."
                ),
            }
        )
    for team_id, variant, open_count, label in (
        ("team-064", "five_open_below_limit", 5, "negative"),
        ("team-065", "six_open_above_limit", 6, "positive"),
        ("team-066", "seven_open_above_limit", 7, "positive"),
    ):
        specs.append(
            {
                "team_id": team_id,
                "scenario_type": "wip_boundary_triplet",
                "variant": variant,
                "open_count": open_count,
                "expected_label": label,
                "threshold": 5,
                "expected_value": open_count,
                "operator": ">",
                "purpose": (
                    "Check below, at, and above the configured maximum of five open non-draft PRs."
                ),
                "rationale": (
                    f"The fixture has exactly {open_count} open non-draft PRs; "
                    "the rule is defined as wip_count > 5."
                ),
            }
        )
    specs.extend(
        [
            {
                "team_id": "team-067",
                "scenario_type": "deadline_week_burst",
                "variant": "eight_prs_in_final_week",
                "purpose": (
                    "Concentrate otherwise ordinary completed work into the final observation week "
                    "while preserving healthy rule signals."
                ),
                "rationale": (
                    "A burst is an event-time shape, not itself a shipped rule; "
                    "shipped rule labels remain negative because the hand-authored fixture has "
                    "no stale PR, excess WIP, "
                    "delayed median review, concentrated reviewers, or risky module."
                ),
            },
            {
                "team_id": "team-068",
                "scenario_type": "partial_missing_review_timestamps",
                "variant": "six_observed_two_missing",
                "delays": [52, 54, 55, 56, 57, 58, None, None],
                "expected_label": "positive",
                "threshold": 48,
                "expected_value": 55.5,
                "operator": ">",
                "purpose": (
                    "Test partial timestamp loss while retaining exactly six observable human "
                    "review latencies, the shipped minimum sample."
                ),
                "rationale": (
                    "Two of eight review timestamps are absent; six valid delays have "
                    "hand-calculated median 55.5 hours, so the declared latency label is positive "
                    "and observable at n=6."
                ),
            },
            {
                "team_id": "team-069",
                "scenario_type": "sparse_low_volume_noisy",
                "variant": "two_reviews_with_wide_spread",
                "delays": [6, 90],
                "expected_latency_label": "unobservable",
                "expected_concentration_label": "unobservable",
                "purpose": (
                    "Exercise a wide latency spread with only two observed reviews, below the "
                    "six-observation suppression floor."
                ),
                "rationale": (
                    "Two observations cannot satisfy the shipped minimum n=6 for review_latency or "
                    "review_concentration; both labels are unobservable regardless of the "
                    "numeric spread."
                ),
            },
            {
                "team_id": "team-070",
                "scenario_type": "mixed_signal_stale_pr",
                "variant": "one_stale_among_active_prs",
                "expected_label": "positive",
                "threshold": 14,
                "expected_value": 15,
                "operator": ">=",
                "purpose": (
                    "Isolate one stale open PR among otherwise recently active or merged work."
                ),
                "rationale": (
                    "Exactly one open PR has 15 days since last activity, exceeding the "
                    "14-day stale window; other PRs remain recent or merged."
                ),
            },
        ]
    )
    return specs


def build_extended_artifacts(seed: int = MASTER_SEED) -> dict[str, bytes]:
    """Append a versioned regression extension without changing baseline rows."""
    artifacts = build_artifacts(seed)
    baseline_teams = [json.loads(line) for line in artifacts["teams.jsonl"].splitlines()]
    manifest = json.loads(artifacts["manifest.json"])
    baseline_manifest = json.loads(artifacts["manifest.json"])
    extension_teams: list[dict[str, Any]] = []
    extension_truth: list[dict[str, Any]] = []
    extension_entries: list[dict[str, Any]] = []
    for spec in _extension_specs():
        team_id = spec["team_id"]
        data, _ = _generate_team(
            seed,
            team_id,
            "healthy_collaboration",
            0,
            None,
            _scenario(team_id, "healthy_collaboration", None, 0),
        )
        _retain_prs(data, 2 if spec["scenario_type"] == "sparse_low_volume_noisy" else 8)
        prs = data["pull_requests"]
        scenario_type = str(spec["scenario_type"])
        if scenario_type == "review_latency_jitter":
            _replace_reviews(data, spec["delays"])
            anomaly = _extension_anomaly(
                "review_latency",
                str(spec["expected_label"]),
                threshold=spec["threshold"],
                expected_value=spec["expected_value"],
                operator=str(spec["operator"]),
                rationale=str(spec["rationale"]),
            )
            anomalies = [anomaly]
            overrides: list[dict[str, Any]] = []
        elif scenario_type == "wip_boundary_triplet":
            open_count = int(spec["open_count"])
            for index, pr in enumerate(prs):
                if index < open_count:
                    pr.update(state="open", merged_at=None, closed_at=None, merge_commit_sha=None)
                    pr["last_activity_at"] = _stamp(AS_OF - timedelta(days=1))
                else:
                    merged_at = datetime.fromisoformat(pr["created_at"]) + timedelta(days=2)
                    pr.update(state="merged", merged_at=_stamp(merged_at), closed_at=None)
            anomaly = _extension_anomaly(
                "wip_limit",
                str(spec["expected_label"]),
                threshold=spec["threshold"],
                expected_value=spec["expected_value"],
                operator=str(spec["operator"]),
                rationale=str(spec["rationale"]),
            )
            anomalies = [anomaly]
            overrides = []
        elif scenario_type == "deadline_week_burst":
            first_day = AS_OF - timedelta(days=8)
            for index, pr in enumerate(prs):
                created = (first_day + timedelta(days=index)).replace(hour=9, minute=0, second=0)
                if index < 2:
                    pr.update(state="open", merged_at=None, closed_at=None, merge_commit_sha=None)
                    pr["last_activity_at"] = _stamp(AS_OF - timedelta(hours=6))
                else:
                    pr.update(
                        state="merged",
                        merged_at=_stamp(created + timedelta(hours=14)),
                        closed_at=None,
                    )
                    pr["last_activity_at"] = _stamp(created + timedelta(hours=14))
                pr["created_at"] = _stamp(created)
                pr["updated_at"] = _stamp(AS_OF)
                if pr["merged_at"]:
                    pr["merge_commit_sha"] = hashlib.sha256(
                        f"{team_id}:deadline-merge:{index}".encode()
                    ).hexdigest()
            _replace_reviews(data, [12] * len(prs))
            pr_by_id = {pr["id"]: pr for pr in prs}
            for commit in data["commits"]:
                created = datetime.fromisoformat(pr_by_id[commit["pr_id"]]["created_at"])
                commit["committed_at"] = _stamp(created + timedelta(hours=2))
            anomalies = [
                {
                    "injection_id": f"{team_id}:deadline_week_burst:context",
                    "type": "deadline_week_burst_activity",
                    "unit": "team",
                    "intended_label": "contextual_only",
                    "expected_observability": "not_a_shipped_rule",
                    "purpose": spec["purpose"],
                    "ground_truth_rationale": spec["rationale"],
                }
            ]
            overrides = []
        elif scenario_type == "partial_missing_review_timestamps":
            _replace_reviews(data, spec["delays"])
            anomaly = _extension_anomaly(
                "review_latency",
                str(spec["expected_label"]),
                threshold=spec["threshold"],
                expected_value=spec["expected_value"],
                operator=str(spec["operator"]),
                rationale=str(spec["rationale"]),
            )
            anomaly["missing_review_timestamps"] = 2
            anomaly["observed_review_count"] = 6
            anomalies = [anomaly]
            overrides = []
        elif scenario_type == "sparse_low_volume_noisy":
            kept_prs = prs[:2]
            kept_ids = {pr["id"] for pr in kept_prs}
            data["pull_requests"] = kept_prs
            data["pr_files"] = [row for row in data["pr_files"] if row["pr_id"] in kept_ids]
            data["commits"] = [row for row in data["commits"] if row["pr_id"] in kept_ids]
            _replace_reviews(data, spec["delays"])
            anomaly = {
                "injection_id": f"{team_id}:sparse_low_volume_noisy:context",
                "type": "sparse_low_volume_noisy_activity",
                "unit": "team",
                "intended_label": "contextual_only",
                "expected_observability": "limited",
                "purpose": spec["purpose"],
                "ground_truth_rationale": spec["rationale"],
            }
            anomalies = [anomaly]
            overrides = [
                {
                    "rule_id": "review_latency",
                    "evaluation_unit": "team",
                    "intended_label": "unobservable",
                    "reason": "two observations are below the shipped six-review suppression floor",
                },
                {
                    "rule_id": "review_concentration",
                    "evaluation_unit": "team",
                    "intended_label": "unobservable",
                    "reason": (
                        "two human reviews are below the shipped six-review suppression floor"
                    ),
                },
            ]
        elif scenario_type == "mixed_signal_stale_pr":
            for index, pr in enumerate(prs):
                if index == 0:
                    pr.update(state="open", merged_at=None, closed_at=None, merge_commit_sha=None)
                    pr["last_activity_at"] = _stamp(AS_OF - timedelta(days=15))
                elif index < 2:
                    pr.update(state="open", merged_at=None, closed_at=None, merge_commit_sha=None)
                    pr["last_activity_at"] = _stamp(AS_OF - timedelta(days=1))
                else:
                    created = datetime.fromisoformat(pr["created_at"])
                    merged_at_stamp = pr["merged_at"] or _stamp(created + timedelta(days=2))
                    pr.update(state="merged", merged_at=merged_at_stamp, closed_at=None)
                    pr["last_activity_at"] = merged_at_stamp
                    pr["merge_commit_sha"] = (
                        pr["merge_commit_sha"]
                        or hashlib.sha256(f"{team_id}:mixed-merge:{index}".encode()).hexdigest()
                    )
            anomalies = [
                {
                    "injection_id": f"{team_id}:stale_pr:single_stale",
                    "type": "stale_pr",
                    "unit": "team",
                    "severity_profile": "mixed_signal",
                    "start": _stamp(AS_OF - timedelta(days=15)),
                    "end": _stamp(AS_OF),
                    "intended_label": str(spec["expected_label"]),
                    "expected_observability": "sufficient",
                    "threshold": spec["threshold"],
                    "operator": str(spec["operator"]),
                    "expected_value": spec["expected_value"],
                    "ground_truth_rationale": str(spec["rationale"]),
                }
            ]
            overrides = []
        else:
            raise ValueError(f"unsupported extension scenario type: {scenario_type}")

        data["scenario_type"] = scenario_type
        data["scenario_variant"] = spec["variant"]
        scenario = {"anomalies": anomalies, "observation_overrides": overrides}
        truth = _ground_truth(data, scenario)
        for label in truth["labels"]:
            label["scenario_source"] = "extension_protocol_v1"
        extension_teams.append(data)
        extension_truth.append(truth)
        extension_entries.append(
            {
                "team_id": team_id,
                "team_seed": data["team_seed"],
                "archetype": "healthy_collaboration",
                "edge_type": None,
                "scenario_type": scenario_type,
                "scenario_variant": spec["variant"],
                "purpose": spec["purpose"],
                "injected_anomalies": anomalies,
                "observation_overrides": overrides,
                "ground_truth_rationale": spec["rationale"],
                "ground_truth_ref": f"ground_truth.jsonl:{team_id}",
            }
        )

    team_rows = artifacts["teams.jsonl"].splitlines(keepends=True) + [
        _line(team) for team in extension_teams
    ]
    truth_rows = artifacts["ground_truth.jsonl"].splitlines(keepends=True) + [
        _line(truth) for truth in extension_truth
    ]
    artifacts["teams.jsonl"] = b"".join(team_rows)
    artifacts["ground_truth.jsonl"] = b"".join(truth_rows)
    manifest["generator_version"] = EXTENDED_GENERATOR_VERSION
    manifest["baseline_team_count"] = len(baseline_teams)
    manifest["baseline_dataset"] = {
        "generator_version": baseline_manifest["generator_version"],
        "team_count": len(baseline_teams),
        "dataset_sha256": baseline_manifest["dataset_sha256"],
        "files": baseline_manifest["files"],
    }
    manifest["team_count"] = len(baseline_teams) + len(extension_teams)
    manifest["extended_scenario_types"] = list(EXTENSION_SCENARIO_TYPES)
    manifest["extended_scenario_type_count"] = len(EXTENSION_SCENARIO_TYPES)
    manifest["extended_instance_count"] = len(extension_teams)
    manifest["team_entries"].extend(extension_entries)
    files = {name: artifacts[name] for name in ("teams.jsonl", "ground_truth.jsonl")}
    manifest["files"] = {
        name: {"sha256": hashlib.sha256(content).hexdigest(), "bytes": len(content)}
        for name, content in sorted(files.items())
    }
    manifest["dataset_sha256"] = _inventory_hash(files)
    artifacts["manifest.json"] = _line(manifest)
    return artifacts


def validate_artifacts(artifacts: dict[str, bytes]) -> None:
    required = {"teams.jsonl", "ground_truth.jsonl", "manifest.json"}
    if set(artifacts) != required:
        raise ValueError(f"artifact inventory mismatch: expected {sorted(required)}")
    manifest = json.loads(artifacts["manifest.json"])
    for name, entry in manifest["files"].items():
        content = artifacts.get(name)
        if (
            content is None
            or len(content) != entry["bytes"]
            or hashlib.sha256(content).hexdigest() != entry["sha256"]
        ):
            raise ValueError(f"file integrity mismatch: {name}")
    if manifest["dataset_sha256"] != _inventory_hash(
        {name: artifacts[name] for name in manifest["files"]}
    ):
        raise ValueError("dataset hash mismatch")
    teams = [json.loads(line) for line in artifacts["teams.jsonl"].splitlines()]
    truths = [json.loads(line) for line in artifacts["ground_truth.jsonl"].splitlines()]
    team_count = manifest.get("team_count")
    if (
        not isinstance(team_count, int)
        or isinstance(team_count, bool)
        or len(teams) != team_count
        or len({team["team_id"] for team in teams}) != team_count
    ):
        raise ValueError("manifest team count must match unique dataset teams")
    baseline_count = manifest.get("baseline_team_count", 60)
    if baseline_count != 60 or team_count < baseline_count:
        raise ValueError("dataset must preserve the original 60-team baseline")
    base_entries = manifest["team_entries"][:baseline_count]
    if len(manifest["team_entries"]) != team_count:
        raise ValueError("manifest team entries must match dataset teams")
    archetypes = Counter(entry["archetype"] for entry in base_entries if entry["edge_type"] is None)
    if len(archetypes) != 7 or set(archetypes.values()) != {8}:
        raise ValueError("archetype composition must be seven groups of eight")
    edge_counts = Counter(entry["edge_type"] for entry in base_entries if entry["edge_type"])
    if edge_counts != Counter({key: 1 for key in EDGE_TYPES}):
        raise ValueError("edge composition must contain one of each required edge type")
    if len(truths) != team_count or {row["team_id"] for row in truths} != {
        team["team_id"] for team in teams
    }:
        raise ValueError("ground truth teams do not match dataset")
    extension_entries = manifest["team_entries"][baseline_count:]
    if extension_entries:
        baseline_files = {
            "teams.jsonl": b"".join(
                artifacts["teams.jsonl"].splitlines(keepends=True)[:baseline_count]
            ),
            "ground_truth.jsonl": b"".join(
                artifacts["ground_truth.jsonl"].splitlines(keepends=True)[:baseline_count]
            ),
        }
        baseline_record = manifest.get("baseline_dataset", {})
        expected_baseline_files = baseline_record.get("files", {})
        if (
            baseline_record.get("team_count") != baseline_count
            or baseline_record.get("dataset_sha256") != _inventory_hash(baseline_files)
            or any(
                name not in expected_baseline_files
                or expected_baseline_files[name].get("bytes") != len(content)
                or expected_baseline_files[name].get("sha256")
                != hashlib.sha256(content).hexdigest()
                for name, content in baseline_files.items()
            )
        ):
            raise ValueError("extended dataset does not preserve the original baseline")
        extension_types = {entry.get("scenario_type") for entry in extension_entries}
        if extension_types != set(EXTENSION_SCENARIO_TYPES):
            raise ValueError("extended scenario types do not match the versioned protocol")
        if manifest.get("extended_scenario_type_count") != len(EXTENSION_SCENARIO_TYPES):
            raise ValueError("extended scenario type count mismatch")
        if manifest.get("extended_instance_count") != len(extension_entries):
            raise ValueError("extended scenario instance count mismatch")
        if any(
            team.get("scenario_type") != entry.get("scenario_type")
            for team, entry in zip(teams[baseline_count:], extension_entries, strict=True)
        ):
            raise ValueError("extended scenario metadata does not match manifest")
    elif team_count != 60:
        raise ValueError("non-baseline dataset is missing its extension scenario entries")
    truth_by_team = {row["team_id"]: row["labels"] for row in truths}
    data_by_team = {row["team_id"]: row for row in teams}
    for entry in manifest["team_entries"]:
        for anomaly in entry["injected_anomalies"]:
            rule = anomaly["type"]
            if rule not in RULE_VERSIONS:
                continue
            team_id = entry["team_id"]
            if anomaly["unit"] == "team":
                unit_id = team_id
            elif anomaly["unit"] == "pull_request":
                pr = next(
                    pr
                    for pr in data_by_team[team_id]["pull_requests"]
                    if pr["number"] == anomaly["target_pull_request_number"]
                )
                unit_id = pr["id"]
            elif anomaly["unit"] == "module":
                unit_id = f"{team_id}:{anomaly['target_module']}"
            else:
                raise ValueError(f"unsupported scenario evaluation unit: {anomaly['unit']}")
            matching = [
                label
                for label in truth_by_team[team_id]
                if label["rule_id"] == rule and label["unit_id"] == unit_id
            ]
            if len(matching) != 1 or matching[0]["label"] != anomaly["intended_label"]:
                raise ValueError(f"scenario label mismatch: {team_id}:{rule}:{unit_id}")
        for override in entry["observation_overrides"]:
            matching = [
                label
                for label in truth_by_team[entry["team_id"]]
                if label["rule_id"] == override["rule_id"]
                and label["evaluation_unit"] == override["evaluation_unit"]
                and label["unit_id"] == entry["team_id"]
            ]
            if len(matching) != 1 or matching[0]["label"] != override["intended_label"]:
                raise ValueError(
                    f"scenario observation mismatch: {entry['team_id']}:{override['rule_id']}"
                )
    allowed_labels = {"positive", "negative", "unobservable"}
    for team, truth in zip(teams, truths, strict=True):
        if team["tenant"]["id"] != team["repository"]["tenant_id"]:
            raise ValueError("repository tenant mismatch")
        pr_ids = {pr["id"] for pr in team["pull_requests"]}
        member_ids = {member["id"] for member in team["members"]}
        if any(row["pr_id"] not in pr_ids for row in team["reviews"] + team["pr_files"]):
            raise ValueError("review or file references unknown PR")
        if any(row["member_id"] not in member_ids for row in team["consents"]):
            raise ValueError("consent references unknown member")
        if any(
            row["tenant_id"] != team["tenant"]["id"]
            for group in (
                team["members"],
                team["consents"],
                team["issues"],
                team["pull_requests"],
                team["reviews"],
                team["commits"],
                team["comments"],
                team["pr_files"],
            )
            for row in group
        ):
            raise ValueError("cross-tenant entity reference")
        for pr in team["pull_requests"]:
            if pr["merged_at"] and pr["merged_at"] < pr["created_at"]:
                raise ValueError("PR merge precedes creation")
            if pr["closed_at"] and pr["closed_at"] < pr["created_at"]:
                raise ValueError("PR closure precedes creation")
        prs_by_id = {pr["id"]: pr for pr in team["pull_requests"]}
        if any(
            review["submitted_at"]
            and review["submitted_at"] < prs_by_id[review["pr_id"]]["created_at"]
            for review in team["reviews"]
        ):
            raise ValueError("review precedes PR creation")
        if any(
            issue["closed_at"] and issue["closed_at"] < issue["created_at"]
            for issue in team["issues"]
        ):
            raise ValueError("issue closure precedes creation")
        if any(commit["pr_id"] not in prs_by_id for commit in team["commits"]):
            raise ValueError("commit references unknown PR")
        pr_numbers = {pr["number"] for pr in team["pull_requests"]}
        if any(
            comment["parent_type"] == "pull_request" and comment["parent_id"] not in pr_numbers
            for comment in team["comments"]
        ):
            raise ValueError("comment references unknown PR")
        if any(label["label"] not in allowed_labels for label in truth["labels"]):
            raise ValueError("invalid ground-truth label")
        if any(
            label["rule_id"] not in RULE_VERSIONS
            or label["rule_version"] != RULE_VERSIONS.get(label["rule_id"])
            for label in truth["labels"]
        ):
            raise ValueError("unknown ground-truth rule or version")
        labels = truth["labels"]
        keys = {(label["rule_id"], label["evaluation_unit"], label["unit_id"]) for label in labels}
        if len(keys) != len(labels):
            raise ValueError("duplicate ground-truth evaluation unit")
        for rule in TEAM_RULES:
            if (rule, "team", team["team_id"]) not in keys:
                raise ValueError(f"missing team ground-truth label: {rule}")
        if sum(label["rule_id"] == "review_too_fast" for label in labels) != len(
            team["pull_requests"]
        ):
            raise ValueError("review-depth labels must cover every PR")
        expected_modules = {row["path"].split("/")[0] for row in team["pr_files"]}
        if sum(label["rule_id"] == "module_coverage_risk" for label in labels) != len(
            expected_modules
        ):
            raise ValueError("module labels must cover every observed module")
        entity_ids: list[str] = []
        for group in (
            team["members"],
            team["consents"],
            team["issues"],
            team["pull_requests"],
            team["reviews"],
            team["commits"],
            team["comments"],
            team["pr_files"],
        ):
            entity_ids.extend(row["id"] for row in group)
        if len(entity_ids) != len(set(entity_ids)):
            raise ValueError("duplicate entity id within tenant")
        _reject_forbidden(team)
    if len(truths) != len(teams):
        raise ValueError("missing ground-truth labels")


def _reject_forbidden(value: Any) -> None:
    if isinstance(value, dict):
        for key, child in value.items():
            if re.sub(r"[^a-z_]", "", key.lower()) in FORBIDDEN_KEYS:
                raise ValueError(f"forbidden privacy field: {key}")
            _reject_forbidden(child)
    elif isinstance(value, list):
        for child in value:
            _reject_forbidden(child)


def write_dataset(output: Path, seed: int = MASTER_SEED) -> dict[str, Any]:
    artifacts = build_artifacts(seed)
    validate_artifacts(artifacts)
    output.mkdir(parents=True, exist_ok=True)
    for name, content in artifacts.items():
        (output / name).write_bytes(content)
    return json.loads(artifacts["manifest.json"])


def write_extended_dataset(output: Path, seed: int = MASTER_SEED) -> dict[str, Any]:
    artifacts = build_extended_artifacts(seed)
    validate_artifacts(artifacts)
    output.mkdir(parents=True, exist_ok=True)
    for name, content in artifacts.items():
        (output / name).write_bytes(content)
    return json.loads(artifacts["manifest.json"])


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Generate the offline synthetic benchmark dataset")
    parser.add_argument("--seed", type=int, default=MASTER_SEED)
    parser.add_argument("--output", type=Path, default=Path("benchmark"))
    parser.add_argument(
        "--extended",
        action="store_true",
        help="append the versioned boundary/noisy regression scenarios to the 60-team baseline",
    )
    args = parser.parse_args(argv)
    try:
        writer = write_extended_dataset if args.extended else write_dataset
        manifest = writer(args.output, args.seed)
    except (OSError, ValueError) as exc:
        print(f"generation failed: {exc}", file=sys.stderr)
        return 2
    print(f"Generated {manifest['team_count']} teams in {args.output}")
    print(f"Dataset SHA-256: {manifest['dataset_sha256']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
