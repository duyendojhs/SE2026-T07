"""Export blinded, PII-free metadata snapshots for human evaluation.

Reads a tenant snapshot from a JSON export, SQLite database, PostgreSQL DSN
(optional lazy import), or built-in synthetic demo mode, and emits 20-30
blinded JSONL evaluation cases compatible with ``scripts/eval/cohens_kappa.py``.

Blinding guarantees:
- Personal logins/identifiers are mapped deterministically to neutral tokens
  (``member-1``, ``member-2``, ...).
- Rule outputs, verdicts, finding statuses, titles, descriptions, URLs, emails,
  commit SHAs, and free-text bodies are never emitted in the blind packet.
- Optional ``--rules-output`` writes a separate JSONL label file for post-hoc
  scoring after independent raters freeze their labels.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sqlite3
import sys
from collections import Counter
from collections.abc import Iterable, Mapping
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

DEFAULT_LIMIT = 24
MIN_RECOMMENDED = 20
MAX_RECOMMENDED = 30

ALLOWED_CATEGORIES = (
    "review_depth",
    "review_latency",
    "module_coverage",
    "wip_load",
    "issue_staleness",
)

FORBIDDEN_BLIND_KEYS = frozenset(
    {
        "login",
        "author_login",
        "reviewer_login",
        "closed_by_login",
        "assignee_logins",
        "display_name",
        "email",
        "name",
        "title",
        "description",
        "body",
        "message",
        "message_subject",
        "sha",
        "head_sha",
        "merge_commit_sha",
        "rule_id",
        "rule_version",
        "status",
        "severity",
        "confidence",
        "priority_score",
        "verdict",
        "label",
        "finding_id",
        "dedupe_key",
        "evidence_json",
        "metrics_json",
        "respondent_key",
    }
)

PROMPTS_BY_CATEGORY = {
    "review_depth": (
        "Given PR size, changed files, and review turnaround/count, "
        "was review likely too shallow? (positive | negative | unobservable)"
    ),
    "review_latency": (
        "Given time to first review for this weekly batch, "
        "was review latency unhealthy? (positive | negative | unobservable)"
    ),
    "module_coverage": (
        "Given distinct contributors touching this module prefix, "
        "is ownership concentration risky? (positive | negative | unobservable)"
    ),
    "wip_load": (
        "Given concurrent open PRs relative to active team size, "
        "was WIP likely excessive? (positive | negative | unobservable)"
    ),
    "issue_staleness": (
        "Given days without activity on this open issue snapshot, "
        "should this issue be flagged as stale? (positive | negative | unobservable)"
    ),
}


class LoginAnonymizer:
    """Deterministically maps real logins to neutral ``member-N`` tokens.

    Ordering uses a seeded SHA-256 digest (not alphabetical order) so small
    teams cannot trivially invert ``member-1..N`` back to teammate handles.
    """

    def __init__(
        self,
        logins: Iterable[str | None] = (),
        *,
        seed: str = "blind-eval-v1",
    ) -> None:
        self._seed = seed
        self._mapping: dict[str, str] = {}
        unique = sorted(
            {login.strip() for login in logins if login and login.strip()},
            key=lambda login: hashlib.sha256(f"{seed}:{login}".encode()).hexdigest(),
        )
        for idx, login in enumerate(unique, start=1):
            self._mapping[login] = f"member-{idx}"

    def token(self, login: str | None) -> str | None:
        if login is None:
            return None
        cleaned = login.strip()
        if not cleaned:
            return None
        if cleaned not in self._mapping:
            self._mapping[cleaned] = f"member-{len(self._mapping) + 1}"
        return self._mapping[cleaned]


def _parse_iso_dt(value: Any) -> datetime | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=UTC)
    text = str(value).strip()
    if not text:
        return None
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    dt = datetime.fromisoformat(text)
    return dt if dt.tzinfo else dt.replace(tzinfo=UTC)


def _iso_week(dt: datetime | None, fallback: str = "unknown") -> str:
    if dt is None:
        return fallback
    iso = dt.isocalendar()
    return f"{iso.year}-W{iso.week:02d}"


def _module_prefix(path: str) -> str:
    parts = [p for p in path.replace("\\", "/").split("/") if p]
    if not parts:
        return "root"
    if len(parts) == 1:
        return parts[0]
    return "/".join(parts[:2])


def _hours_between(start: datetime | None, end: datetime | None) -> float | None:
    if start is None or end is None:
        return None
    return round(max(0.0, (end - start).total_seconds() / 3600.0), 2)


def _build_demo_payload() -> dict[str, Any]:
    """Return a deterministic, synthetic tenant snapshot for testing/demo."""
    pull_requests: list[dict[str, Any]] = []
    reviews: list[dict[str, Any]] = []
    pr_files: list[dict[str, Any]] = []
    authors = ["alice-demo", "bob-demo", "carol-demo", "dave-demo"]

    for i in range(1, 15):
        day = 1 + (i - 1) % 24
        hour_created = 9
        created_at = f"2026-12-{day:02d}T{hour_created:02d}:00:00+00:00"
        fast_review = i % 3 == 0
        rev_minutes = 3 if fast_review else 45 + i * 10
        submitted_at = f"2026-12-{day:02d}T{hour_created + rev_minutes // 60:02d}:{rev_minutes % 60:02d}:00+00:00"
        author = authors[(i - 1) % len(authors)]
        reviewer = authors[i % len(authors)]
        pr_id = f"pr-{i}"
        churn = 420 + i * 25 if fast_review else 90 + i * 15
        pull_requests.append(
            {
                "id": pr_id,
                "author_login": author,
                "created_at": created_at,
                "merged_at": f"2026-12-{day:02d}T{hour_created + 2:02d}:00:00+00:00",
                "state": "closed",
                "additions": int(churn * 0.7),
                "deletions": int(churn * 0.3),
                "changed_files": 4 + (i % 6),
                "rule_label": "positive" if fast_review else "negative",
            }
        )
        reviews.append(
            {
                "pr_id": pr_id,
                "reviewer_login": reviewer,
                "submitted_at": submitted_at,
            }
        )
        module = ("backend/app", "frontend/src", "scripts/eval", "docs/adr")[i % 4]
        pr_files.append({"pr_id": pr_id, "path": f"{module}/file_{i}.py"})

    issues = [
        {
            "id": f"issue-{i}",
            "state": "open",
            "author_login": authors[i % len(authors)],
            "created_at": f"2026-11-{10 + i:02d}T10:00:00+00:00",
            "updated_at": f"2026-11-{12 + i * 2:02d}T10:00:00+00:00",
            "idle_days": 18 if i % 2 == 0 else 4,
            "rule_label": "positive" if i % 2 == 0 else "negative",
        }
        for i in range(1, 7)
    ]

    return {
        "as_of": "2026-12-24T17:00:00+00:00",
        "active_members": len(authors),
        "open_prs": 5,
        "pull_requests": pull_requests,
        "pr_reviews": reviews,
        "pr_files": pr_files,
        "issues": issues,
        "module_labels": {"backend/app": "negative", "scripts/eval": "positive"},
    }


def _load_json_payload(path: Path) -> dict[str, Any]:
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise TypeError(f"input JSON must be an object: {path}")
    return data


def _load_sqlite_payload(path: Path, tenant_slug: str | None) -> dict[str, Any]:
    conn = sqlite3.connect(str(path))
    conn.row_factory = sqlite3.Row
    try:
        tenant_id: str | None = None
        if tenant_slug:
            row = conn.execute("SELECT id FROM tenants WHERE slug = ?", (tenant_slug,)).fetchone()
            if row is None:
                raise ValueError(f"tenant slug not found: {tenant_slug}")
            tenant_id = str(row["id"])

        def _query(sql: str, params: tuple[Any, ...] = ()) -> list[dict[str, Any]]:
            return [dict(r) for r in conn.execute(sql, params).fetchall()]

        if tenant_id is not None:
            prs = _query(
                "SELECT id, author_login, created_at, updated_at, merged_at, state, "
                "additions, deletions, changed_files FROM pull_requests WHERE tenant_id = ?",
                (tenant_id,),
            )
            reviews = _query(
                "SELECT pr_id, reviewer_login, submitted_at FROM pr_reviews WHERE tenant_id = ?",
                (tenant_id,),
            )
            pr_files = _query(
                "SELECT pr_id, path FROM pr_files WHERE tenant_id = ?",
                (tenant_id,),
            )
            issues = _query(
                "SELECT id, state, author_login, created_at, updated_at FROM issues "
                "WHERE tenant_id = ?",
                (tenant_id,),
            )
            active_members = conn.execute(
                "SELECT count(*) FROM members WHERE tenant_id = ? AND active = 1",
                (tenant_id,),
            ).fetchone()[0]
        else:
            prs = _query(
                "SELECT id, author_login, created_at, updated_at, merged_at, state, "
                "additions, deletions, changed_files FROM pull_requests"
            )
            reviews = _query("SELECT pr_id, reviewer_login, submitted_at FROM pr_reviews")
            pr_files = _query("SELECT pr_id, path FROM pr_files")
            issues = _query("SELECT id, state, author_login, created_at, updated_at FROM issues")
            active_members = conn.execute(
                "SELECT count(*) FROM members WHERE active = 1"
            ).fetchone()[0]

        open_prs = sum(1 for pr in prs if pr.get("state") == "open")
        return {
            "active_members": int(active_members or 0),
            "open_prs": open_prs,
            "pull_requests": prs,
            "pr_reviews": reviews,
            "pr_files": pr_files,
            "issues": issues,
        }
    finally:
        conn.close()


def _load_postgres_payload(dsn: str, tenant_slug: str) -> dict[str, Any]:
    try:
        import psycopg  # type: ignore[import-not-found]
    except ImportError as exc:
        raise RuntimeError(
            "psycopg is required for --pg-dsn; use --sqlite or --input-json otherwise"
        ) from exc

    with psycopg.connect(dsn) as conn, conn.cursor() as cur:
        cur.execute("SELECT id FROM tenants WHERE slug = %s", (tenant_slug,))
        tenant_row = cur.fetchone()
        if tenant_row is None:
            raise ValueError(f"tenant slug not found: {tenant_slug}")
        tenant_id = tenant_row[0]

        cur.execute(
            "SELECT id, author_login, created_at, updated_at, merged_at, state, "
            "additions, deletions, changed_files FROM pull_requests WHERE tenant_id = %s",
            (tenant_id,),
        )
        pr_cols = [d.name for d in cur.description]
        prs = [dict(zip(pr_cols, row, strict=True)) for row in cur.fetchall()]

        cur.execute(
            "SELECT pr_id, reviewer_login, submitted_at FROM pr_reviews WHERE tenant_id = %s",
            (tenant_id,),
        )
        rev_cols = [d.name for d in cur.description]
        reviews = [dict(zip(rev_cols, row, strict=True)) for row in cur.fetchall()]

        cur.execute(
            "SELECT pr_id, path FROM pr_files WHERE tenant_id = %s",
            (tenant_id,),
        )
        pf_cols = [d.name for d in cur.description]
        pr_files = [dict(zip(pf_cols, row, strict=True)) for row in cur.fetchall()]

        cur.execute(
            "SELECT id, state, author_login, created_at, updated_at FROM issues "
            "WHERE tenant_id = %s",
            (tenant_id,),
        )
        is_cols = [d.name for d in cur.description]
        issues = [dict(zip(is_cols, row, strict=True)) for row in cur.fetchall()]

        cur.execute(
            "SELECT count(*) FROM members WHERE tenant_id = %s AND active = true",
            (tenant_id,),
        )
        active_members = int(cur.fetchone()[0])

    open_prs = sum(1 for pr in prs if pr.get("state") == "open")
    return {
        "active_members": active_members,
        "open_prs": open_prs,
        "pull_requests": prs,
        "pr_reviews": reviews,
        "pr_files": pr_files,
        "issues": issues,
    }


def _assert_no_forbidden_keys(record: Any) -> None:
    if isinstance(record, Mapping):
        for key, value in record.items():
            if key in FORBIDDEN_BLIND_KEYS:
                raise AssertionError(f"forbidden key leaked into blind snapshot: {key}")
            _assert_no_forbidden_keys(value)
    elif isinstance(record, list):
        for item in record:
            _assert_no_forbidden_keys(item)


def build_blind_snapshots(
    payload: Mapping[str, Any],
    *,
    limit: int = DEFAULT_LIMIT,
) -> tuple[list[dict[str, Any]], list[dict[str, str]]]:
    """Build deterministic blinded evaluation cases and optional rule labels."""
    if limit <= 0:
        raise ValueError("limit must be positive")

    prs = list(payload.get("pull_requests", []))
    reviews = list(payload.get("pr_reviews", []))
    pr_files = list(payload.get("pr_files", []))
    issues = list(payload.get("issues", []))
    as_of = _parse_iso_dt(payload.get("as_of")) or datetime(2026, 12, 24, tzinfo=UTC)

    all_logins: list[str | None] = []
    all_logins.extend(pr.get("author_login") for pr in prs)
    all_logins.extend(rev.get("reviewer_login") for rev in reviews)
    all_logins.extend(issue.get("author_login") for issue in issues)
    anonymizer = LoginAnonymizer(all_logins)

    reviews_by_pr: dict[str, list[dict[str, Any]]] = {}
    for rev in reviews:
        pr_key = str(rev.get("pr_id", ""))
        reviews_by_pr.setdefault(pr_key, []).append(rev)

    pr_author_by_id: dict[str, str | None] = {
        str(pr.get("id", "")): anonymizer.token(pr.get("author_login")) for pr in prs
    }

    buckets: dict[str, list[dict[str, Any]]] = {
        "review_depth": [],
        "module_coverage": [],
        "issue_staleness": [],
        "wip_load": [],
    }
    rule_label_by_id: dict[str, str] = {}

    def _add_case(
        item_id: str,
        category: str,
        window: str,
        metrics: dict[str, Any],
        rule_label: str | None = None,
    ) -> None:
        record = {
            "item_id": item_id,
            "category": category,
            "window": window,
            "prompt": PROMPTS_BY_CATEGORY[category],
            "metrics": metrics,
        }
        _assert_no_forbidden_keys(record)
        buckets[category].append(record)
        if rule_label is not None:
            rule_label_by_id[item_id] = rule_label

    # 1. Review-depth PR cases (sorted by created_at, id for determinism)
    sorted_prs = sorted(
        prs,
        key=lambda pr: (str(pr.get("created_at") or ""), str(pr.get("id") or "")),
    )
    for idx, pr in enumerate(sorted_prs, start=1):
        pr_id = str(pr.get("id", idx))
        created_dt = _parse_iso_dt(pr.get("created_at"))
        merged_dt = _parse_iso_dt(pr.get("merged_at"))
        pr_revs = sorted(
            reviews_by_pr.get(pr_id, []),
            key=lambda r: str(r.get("submitted_at") or ""),
        )
        first_rev_dt = _parse_iso_dt(pr_revs[0].get("submitted_at")) if pr_revs else None
        reviewer_tokens = sorted(
            {
                tok
                for rev in pr_revs
                if (tok := anonymizer.token(rev.get("reviewer_login"))) is not None
            }
        )
        additions = int(pr.get("additions") or 0)
        deletions = int(pr.get("deletions") or 0)
        changed_files = int(pr.get("changed_files") or 0)
        item_id = f"snap-pr-{idx:02d}"
        _add_case(
            item_id=item_id,
            category="review_depth",
            window=_iso_week(created_dt),
            metrics={
                "author_token": pr_author_by_id.get(pr_id),
                "reviewer_tokens": reviewer_tokens,
                "review_count": len(pr_revs),
                "additions": additions,
                "deletions": deletions,
                "total_churn": additions + deletions,
                "changed_files": changed_files,
                "first_review_hours": _hours_between(created_dt, first_rev_dt),
                "cycle_time_hours": _hours_between(created_dt, merged_dt),
            },
            rule_label=str(pr["rule_label"]) if "rule_label" in pr else None,
        )

    # 2. Module-coverage risk cases
    module_contributors: dict[str, set[str]] = {}
    module_file_counts: Counter[str] = Counter()
    for pf in pr_files:
        prefix = _module_prefix(str(pf.get("path") or ""))
        module_file_counts[prefix] += 1
        author_tok = pr_author_by_id.get(str(pf.get("pr_id", "")))
        if author_tok is not None:
            module_contributors.setdefault(prefix, set()).add(author_tok)

    module_labels = payload.get("module_labels", {})
    for idx, prefix in enumerate(sorted(module_file_counts), start=1):
        contributors = sorted(module_contributors.get(prefix, set()))
        _add_case(
            item_id=f"snap-mod-{idx:02d}",
            category="module_coverage",
            window=_iso_week(as_of),
            metrics={
                "module_prefix": prefix,
                "file_touches": module_file_counts[prefix],
                "distinct_contributors": len(contributors),
                "contributor_tokens": contributors,
            },
            rule_label=str(module_labels[prefix]) if prefix in module_labels else None,
        )

    # 3. Issue-staleness cases
    open_issues = sorted(
        (iss for iss in issues if iss.get("state") == "open"),
        key=lambda iss: (str(iss.get("updated_at") or ""), str(iss.get("id") or "")),
    )
    for idx, issue in enumerate(open_issues, start=1):
        updated_dt = _parse_iso_dt(issue.get("updated_at"))
        idle_days = issue.get("idle_days")
        if idle_days is None and updated_dt is not None:
            idle_days = max(0, (as_of - updated_dt).days)
        _add_case(
            item_id=f"snap-iss-{idx:02d}",
            category="issue_staleness",
            window=_iso_week(updated_dt or as_of),
            metrics={
                "author_token": anonymizer.token(issue.get("author_login")),
                "idle_days": int(idle_days) if idle_days is not None else None,
            },
            rule_label=str(issue["rule_label"]) if "rule_label" in issue else None,
        )

    # 4. Aggregate WIP-load snapshot
    active_members = int(payload.get("active_members") or 0)
    open_prs = int(payload.get("open_prs") or sum(1 for p in prs if p.get("state") == "open"))
    if active_members > 0 or open_prs > 0:
        _add_case(
            item_id="snap-wip-01",
            category="wip_load",
            window=_iso_week(as_of),
            metrics={
                "open_prs": open_prs,
                "active_members": active_members,
                "open_prs_per_member": round(open_prs / active_members, 2)
                if active_members > 0
                else None,
            },
            rule_label=str(payload["wip_rule_label"]) if "wip_rule_label" in payload else None,
        )

    # Round-robin interleave across populated categories so large PR histories
    # do not starve module_coverage, issue_staleness, or wip_load cases.
    selected_cases: list[dict[str, Any]] = []
    order = ("review_depth", "module_coverage", "issue_staleness", "wip_load")
    cursor = 0
    while len(selected_cases) < limit:
        added_this_round = False
        for cat in order:
            if cursor < len(buckets[cat]) and len(selected_cases) < limit:
                selected_cases.append(buckets[cat][cursor])
                added_this_round = True
        if not added_this_round:
            break
        cursor += 1

    selected_ids = {c["item_id"] for c in selected_cases}
    selected_rule_labels = [
        {"item_id": c["item_id"], "label": rule_label_by_id[c["item_id"]]}
        for c in selected_cases
        if c["item_id"] in rule_label_by_id and c["item_id"] in selected_ids
    ]
    return selected_cases, selected_rule_labels


def _write_jsonl(path: Path, records: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    text = "\n".join(json.dumps(rec, sort_keys=True) for rec in records)
    if text:
        text += "\n"
    path.write_text(text, encoding="utf-8")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Export blinded, PII-free metadata snapshots for Cohen's kappa evaluation."
    )
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--demo", action="store_true", help="Use deterministic synthetic demo data")
    source.add_argument("--input-json", type=Path, help="Path to tenant snapshot JSON export")
    source.add_argument("--sqlite", type=Path, help="Path to SQLite database")
    source.add_argument("--pg-dsn", type=str, help="PostgreSQL DSN (requires psycopg)")

    parser.add_argument("--tenant-slug", type=str, default=None, help="Tenant slug filter")
    parser.add_argument(
        "--limit",
        type=int,
        default=DEFAULT_LIMIT,
        help=f"Maximum blind cases to emit (default: {DEFAULT_LIMIT}; recommended {MIN_RECOMMENDED}-{MAX_RECOMMENDED})",
    )
    parser.add_argument(
        "--output",
        type=Path,
        required=True,
        help="Destination JSONL path for blinded rater packet",
    )
    parser.add_argument(
        "--rules-output",
        type=Path,
        default=None,
        help="Optional separate JSONL path for shipped rule labels (keep hidden from raters)",
    )
    args = parser.parse_args(argv)

    try:
        if args.demo:
            payload = _build_demo_payload()
        elif args.input_json is not None:
            payload = _load_json_payload(args.input_json)
        elif args.sqlite is not None:
            payload = _load_sqlite_payload(args.sqlite, args.tenant_slug)
        else:
            if not args.tenant_slug:
                raise ValueError("--tenant-slug is required with --pg-dsn")
            payload = _load_postgres_payload(args.pg_dsn, args.tenant_slug)

        cases, rule_labels = build_blind_snapshots(payload, limit=args.limit)
        _write_jsonl(args.output, cases)
        if args.rules_output is not None:
            _write_jsonl(args.rules_output, rule_labels)
    except (
        OSError,
        RuntimeError,
        TypeError,
        ValueError,
        sqlite3.Error,
        json.JSONDecodeError,
    ) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    print(f"exported {len(cases)} blind snapshots to {args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
