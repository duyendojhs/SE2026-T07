from __future__ import annotations

import importlib.util
import json
import sqlite3
from pathlib import Path
from types import ModuleType

import pytest


def _load_module(name: str, rel_path: str) -> ModuleType:
    script_path = Path(__file__).resolve().parents[2] / rel_path
    spec = importlib.util.spec_from_file_location(name, script_path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


exporter_mod = _load_module("export_blind_snapshots", "scripts/eval/export_blind_snapshots.py")
kappa_mod = _load_module("cohens_kappa", "scripts/eval/cohens_kappa.py")


def test_demo_export_is_deterministic_and_pii_free(tmp_path: Path) -> None:
    out1 = tmp_path / "blind1.jsonl"
    out2 = tmp_path / "blind2.jsonl"
    rules_out = tmp_path / "rules.jsonl"

    assert exporter_mod.main(["--demo", "--limit", "22", "--output", str(out1)]) == 0
    assert (
        exporter_mod.main(
            ["--demo", "--limit", "22", "--output", str(out2), "--rules-output", str(rules_out)]
        )
        == 0
    )

    text1 = out1.read_text(encoding="utf-8")
    text2 = out2.read_text(encoding="utf-8")
    assert text1 == text2

    # Demo logins must never appear in the blinded packet.
    for raw_login in ("alice-demo", "bob-demo", "carol-demo", "dave-demo"):
        assert raw_login not in text1

    records = [json.loads(line) for line in text1.splitlines() if line.strip()]
    assert len(records) == 22
    for rec in records:
        assert set(rec.keys()) == {"item_id", "category", "window", "prompt", "metrics"}
        assert "label" not in rec
        assert "rule_id" not in rec
        assert "verdict" not in rec

    # Separate rules file is directly consumable by cohens_kappa.py and must
    # never contain orphan IDs excluded from the blinded packet.
    blind_ids = {r["item_id"] for r in records}
    rule_labels = kappa_mod.load_labels(rules_out)
    assert set(rule_labels).issubset(blind_ids)
    assert set(rule_labels.values()).issubset({"positive", "negative"})


def test_stratified_interleaving_prevents_category_starvation(tmp_path: Path) -> None:
    raw_input = tmp_path / "large_pr_repo.json"
    prs = [
        {
            "id": f"pr-{i}",
            "author_login": f"dev-{i % 4}",
            "created_at": f"2026-12-{1 + (i % 20):02d}T10:00:00+00:00",
            "merged_at": f"2026-12-{1 + (i % 20):02d}T11:00:00+00:00",
            "state": "closed",
            "additions": 50 + i,
            "deletions": 20,
            "changed_files": 3,
            "rule_label": "positive" if i % 2 == 0 else "negative",
        }
        for i in range(1, 35)
    ]
    raw_input.write_text(
        json.dumps(
            {
                "as_of": "2026-12-24T12:00:00+00:00",
                "active_members": 4,
                "open_prs": 3,
                "pull_requests": prs,
                "pr_reviews": [],
                "pr_files": [{"pr_id": "pr-1", "path": "backend/app/main.py"}],
                "issues": [
                    {
                        "id": "iss-1",
                        "state": "open",
                        "author_login": "dev-1",
                        "updated_at": "2026-12-01T10:00:00+00:00",
                        "rule_label": "positive",
                    }
                ],
            }
        ),
        encoding="utf-8",
    )

    blind_path = tmp_path / "blind.jsonl"
    rules_path = tmp_path / "rules.jsonl"
    rc = exporter_mod.main(
        [
            "--input-json",
            str(raw_input),
            "--limit",
            "10",
            "--output",
            str(blind_path),
            "--rules-output",
            str(rules_path),
        ]
    )
    assert rc == 0

    records = [json.loads(line) for line in blind_path.read_text(encoding="utf-8").splitlines()]
    assert len(records) == 10
    categories = {r["category"] for r in records}
    assert categories == {"review_depth", "module_coverage", "issue_staleness", "wip_load"}

    rule_labels = kappa_mod.load_labels(rules_path)
    assert set(rule_labels).issubset({r["item_id"] for r in records})


def test_login_anonymizer_uses_seeded_hash_not_alphabetical_order() -> None:
    logins = ["alpha", "beta", "gamma", "delta", "epsilon", "zeta"]
    a1 = exporter_mod.LoginAnonymizer(logins)
    a2 = exporter_mod.LoginAnonymizer(reversed(logins))
    tokens_alpha_order = [a1.token(name) for name in logins]
    # Deterministic regardless of input order
    assert tokens_alpha_order == [a2.token(name) for name in logins]
    # Not plain alphabetical member-1..N ordering
    assert tokens_alpha_order != [f"member-{i}" for i in range(1, len(logins) + 1)]


def test_json_input_strips_pii_and_verdicts_and_matches_kappa_schema(tmp_path: Path) -> None:
    raw_input = tmp_path / "tenant_export.json"
    raw_input.write_text(
        json.dumps(
            {
                "as_of": "2026-12-24T12:00:00+00:00",
                "active_members": 2,
                "open_prs": 1,
                "pull_requests": [
                    {
                        "id": "pr-101",
                        "author_login": "real_user_alpha",
                        "title": "Secret PR title should be stripped",
                        "created_at": "2026-12-20T09:00:00+00:00",
                        "merged_at": "2026-12-20T09:20:00+00:00",
                        "state": "closed",
                        "additions": 300,
                        "deletions": 150,
                        "changed_files": 7,
                        "rule_id": "review_too_fast",
                        "severity": "medium",
                        "status": "open",
                        "rule_label": "positive",
                    }
                ],
                "pr_reviews": [
                    {
                        "pr_id": "pr-101",
                        "reviewer_login": "real_user_beta",
                        "submitted_at": "2026-12-20T09:05:00+00:00",
                    }
                ],
                "pr_files": [{"pr_id": "pr-101", "path": "backend/app/rules/engine.py"}],
                "issues": [
                    {
                        "id": "iss-202",
                        "state": "open",
                        "author_login": "real_user_alpha",
                        "title": "Issue title must never leak",
                        "updated_at": "2026-12-01T10:00:00+00:00",
                        "rule_label": "positive",
                    }
                ],
            }
        ),
        encoding="utf-8",
    )

    blind_path = tmp_path / "blind.jsonl"
    rules_path = tmp_path / "rules.jsonl"
    rc = exporter_mod.main(
        [
            "--input-json",
            str(raw_input),
            "--output",
            str(blind_path),
            "--rules-output",
            str(rules_path),
        ]
    )
    assert rc == 0

    raw_text = blind_path.read_text(encoding="utf-8")
    for leaked in (
        "real_user_alpha",
        "real_user_beta",
        "Secret PR title",
        "Issue title must never leak",
        "review_too_fast",
    ):
        assert leaked not in raw_text

    assert "member-1" in raw_text
    assert "member-2" in raw_text

    blind_records = [json.loads(line) for line in raw_text.splitlines() if line.strip()]
    item_ids = [r["item_id"] for r in blind_records]
    r1_path = tmp_path / "r1.jsonl"
    r2_path = tmp_path / "r2.jsonl"
    r1_path.write_text(
        "\n".join(json.dumps({"item_id": iid, "label": "positive"}) for iid in item_ids) + "\n",
        encoding="utf-8",
    )
    r2_path.write_text(
        "\n".join(json.dumps({"item_id": iid, "label": "positive"}) for iid in item_ids) + "\n",
        encoding="utf-8",
    )

    r1 = kappa_mod.load_labels(r1_path)
    r2 = kappa_mod.load_labels(r2_path)
    iaa = kappa_mod.compute_cohens_kappa(r1, r2)
    assert iaa["n"] == len(item_ids)
    assert iaa["kappa"] == pytest.approx(1.0)


def test_sqlite_input_filters_by_tenant_slug(tmp_path: Path) -> None:
    db_path = tmp_path / "sample.db"
    conn = sqlite3.connect(str(db_path))
    try:
        conn.executescript(
            """
            CREATE TABLE tenants (id TEXT PRIMARY KEY, slug TEXT NOT NULL);
            CREATE TABLE members (id TEXT PRIMARY KEY, tenant_id TEXT, active INTEGER);
            CREATE TABLE pull_requests (
                id TEXT PRIMARY KEY, tenant_id TEXT, author_login TEXT,
                created_at TEXT, updated_at TEXT, merged_at TEXT, state TEXT,
                additions INTEGER, deletions INTEGER, changed_files INTEGER
            );
            CREATE TABLE pr_reviews (
                id TEXT PRIMARY KEY, tenant_id TEXT, pr_id TEXT,
                reviewer_login TEXT, submitted_at TEXT
            );
            CREATE TABLE pr_files (id TEXT PRIMARY KEY, tenant_id TEXT, pr_id TEXT, path TEXT);
            CREATE TABLE issues (
                id TEXT PRIMARY KEY, tenant_id TEXT, state TEXT,
                author_login TEXT, created_at TEXT, updated_at TEXT
            );
            INSERT INTO tenants VALUES ('t1', 'team-a'), ('t2', 'team-b');
            INSERT INTO members VALUES ('m1', 't1', 1), ('m2', 't2', 1);
            INSERT INTO pull_requests VALUES (
                'p1', 't1', 'login_team_a',
                '2026-12-10T10:00:00+00:00', '2026-12-10T11:00:00+00:00',
                '2026-12-10T11:00:00+00:00', 'closed', 100, 20, 3
            );
            INSERT INTO pull_requests VALUES (
                'p2', 't2', 'login_team_b',
                '2026-12-11T10:00:00+00:00', '2026-12-11T11:00:00+00:00',
                '2026-12-11T11:00:00+00:00', 'closed', 50, 10, 2
            );
            INSERT INTO pr_reviews VALUES (
                'r1', 't1', 'p1', 'rev_team_a', '2026-12-10T10:15:00+00:00'
            );
            INSERT INTO pr_files VALUES ('f1', 't1', 'p1', 'backend/app/main.py');
            INSERT INTO issues VALUES (
                'i1', 't1', 'open', 'login_team_a',
                '2026-12-01T00:00:00+00:00', '2026-12-02T00:00:00+00:00'
            );
            """
        )
        conn.commit()
    finally:
        conn.close()

    out = tmp_path / "sqlite_blind.jsonl"
    rc = exporter_mod.main(
        ["--sqlite", str(db_path), "--tenant-slug", "team-a", "--output", str(out)]
    )
    assert rc == 0
    text = out.read_text(encoding="utf-8")
    assert "login_team_a" not in text
    assert "login_team_b" not in text
    assert "rev_team_a" not in text
    records = [json.loads(line) for line in text.splitlines() if line.strip()]
    assert len(records) == 4  # 1 PR + 1 module + 1 issue + 1 WIP snapshot
