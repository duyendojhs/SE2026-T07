from __future__ import annotations

import importlib.util
import json
from pathlib import Path
from types import ModuleType

import pytest


def _load_kappa_module() -> ModuleType:
    script_path = Path(__file__).resolve().parents[2] / "scripts" / "eval" / "cohens_kappa.py"
    spec = importlib.util.spec_from_file_location("cohens_kappa", script_path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


kappa_mod = _load_kappa_module()


def test_perfect_agreement_mixed_classes() -> None:
    r1 = {"s1": "positive", "s2": "negative", "s3": "positive", "s4": "negative"}
    r2 = dict(r1)
    res = kappa_mod.compute_cohens_kappa(r1, r2)
    assert res["n"] == 4
    assert res["agreement_rate"] == pytest.approx(1.0)
    assert res["expected_agreement"] == pytest.approx(0.5)
    assert res["kappa"] == pytest.approx(1.0)
    assert res["interpretation"] == "almost_perfect"
    assert res["kappa_note"] is None


def test_perfect_unanimous_agreement_pe_equals_one() -> None:
    r1 = {"s1": "negative", "s2": "negative", "s3": "negative"}
    r2 = {"s1": "negative", "s2": "negative", "s3": "negative"}
    res = kappa_mod.compute_cohens_kappa(r1, r2)
    assert res["expected_agreement"] == pytest.approx(1.0)
    assert res["agreement_rate"] == pytest.approx(1.0)
    assert res["kappa"] == pytest.approx(1.0)
    assert res["kappa_note"] == "perfect_unanimous_agreement"


def test_chance_agreement_kappa_is_zero() -> None:
    # Balanced 2x2 table: TP=1, FP=1, FN=1, TN=1 -> p_o = 0.5, p_e = 0.5 -> kappa = 0.0
    r1 = {"a": "positive", "b": "positive", "c": "negative", "d": "negative"}
    r2 = {"a": "positive", "b": "negative", "c": "positive", "d": "negative"}
    res = kappa_mod.compute_cohens_kappa(r1, r2)
    assert res["agreement_rate"] == pytest.approx(0.5)
    assert res["expected_agreement"] == pytest.approx(0.5)
    assert res["kappa"] == pytest.approx(0.0)


def test_known_partial_agreement_value() -> None:
    # Classic 50-item 2x2 table: both pos=20, r1 pos/r2 neg=5, r1 neg/r2 pos=10, both neg=15
    # p_o = 35/50 = 0.70; p_e = (25/50)*(30/50) + (25/50)*(20/50) = 0.30 + 0.20 = 0.50
    # kappa = (0.70 - 0.50) / (1 - 0.50) = 0.40
    r1: dict[str, str] = {}
    r2: dict[str, str] = {}
    idx = 0
    for count, l1, l2 in (
        (20, "positive", "positive"),
        (5, "positive", "negative"),
        (10, "negative", "positive"),
        (15, "negative", "negative"),
    ):
        for _ in range(count):
            r1[f"i{idx}"] = l1
            r2[f"i{idx}"] = l2
            idx += 1
    res = kappa_mod.compute_cohens_kappa(r1, r2)
    assert res["n"] == 50
    assert res["agreement_rate"] == pytest.approx(0.70)
    assert res["expected_agreement"] == pytest.approx(0.50)
    assert res["kappa"] == pytest.approx(0.40)
    assert res["interpretation"] == "fair"


def test_systematic_disagreement_negative_kappa() -> None:
    r1 = {"a": "positive", "b": "positive", "c": "negative", "d": "negative"}
    r2 = {"a": "negative", "b": "negative", "c": "positive", "d": "positive"}
    res = kappa_mod.compute_cohens_kappa(r1, r2)
    assert res["agreement_rate"] == pytest.approx(0.0)
    assert res["kappa"] == pytest.approx(-1.0)
    assert res["interpretation"] == "poor"


def test_empty_overlap_raises() -> None:
    with pytest.raises(ValueError, match="no overlapping items"):
        kappa_mod.compute_cohens_kappa({"a": "positive"}, {"b": "positive"})


def test_rule_metrics_against_consensus_and_zero_positive_edge_cases() -> None:
    r1 = {
        "tp": "positive",
        "fp": "negative",
        "fn": "positive",
        "tn": "negative",
        "disagree": "positive",
        "unobs": "unobservable",
    }
    r2 = {
        "tp": "positive",
        "fp": "negative",
        "fn": "positive",
        "tn": "negative",
        "disagree": "negative",
        "unobs": "unobservable",
    }
    rules = {
        "tp": "positive",
        "fp": "positive",
        "fn": "negative",
        "tn": "negative",
        "disagree": "positive",
        "unobs": "positive",
    }
    m = kappa_mod.compute_rule_metrics(r1, r2, rules)
    assert m["consensus_scored_n"] == 4
    assert m["disagreed_excluded_n"] == 1
    assert m["unobservable_excluded_n"] == 1
    assert (m["tp"], m["fp"], m["fn"], m["tn"]) == (1, 1, 1, 1)
    assert m["precision"] == pytest.approx(0.5)
    assert m["recall"] == pytest.approx(0.5)
    assert m["f1"] == pytest.approx(0.5)

    # Zero-positive ground truth & zero-positive predictions -> precision/recall/f1 are None
    all_neg = {"a": "negative", "b": "negative"}
    zero_res = kappa_mod.compute_rule_metrics(all_neg, all_neg, all_neg)
    assert zero_res["precision"] is None
    assert zero_res["recall"] is None
    assert zero_res["f1"] is None

    # Zero TP with both FP and FN -> precision=0, recall=0, f1=0.0
    r_pos = {"a": "positive", "b": "negative"}
    r_inv = {"a": "negative", "b": "positive"}
    zero_tp = kappa_mod.compute_rule_metrics(r_pos, r_pos, r_inv)
    assert zero_tp["precision"] == pytest.approx(0.0)
    assert zero_tp["recall"] == pytest.approx(0.0)
    assert zero_tp["f1"] == pytest.approx(0.0)


def test_cli_invocation_jsonl_and_json(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    r1_path = tmp_path / "r1.jsonl"
    r2_path = tmp_path / "r2.json"
    rules_path = tmp_path / "rules.json"

    r1_path.write_text(
        "\n".join(
            [
                json.dumps({"item_id": "snap-1", "label": "positive"}),
                json.dumps({"item_id": "snap-2", "label": "negative"}),
                json.dumps({"item_id": "snap-3", "label": "positive"}),
                json.dumps({"item_id": "snap-4", "label": "negative"}),
            ]
        )
        + "\n",
        encoding="utf-8",
    )
    r2_path.write_text(
        json.dumps(
            [
                {"item_id": "snap-1", "label": "positive"},
                {"item_id": "snap-2", "label": "negative"},
                {"item_id": "snap-3", "label": "positive"},
                {"item_id": "snap-4", "label": "positive"},
            ]
        ),
        encoding="utf-8",
    )
    rules_path.write_text(
        json.dumps(
            {
                "snap-1": "positive",
                "snap-2": "negative",
                "snap-3": "negative",
                "snap-4": "positive",
            }
        ),
        encoding="utf-8",
    )

    rc = kappa_mod.main(
        [
            "--rater1",
            str(r1_path),
            "--rater2",
            str(r2_path),
            "--rules",
            str(rules_path),
            "--format",
            "json",
        ]
    )
    assert rc == 0
    out = json.loads(capsys.readouterr().out)
    assert out["inter_rater"]["n"] == 4
    assert out["inter_rater"]["agreement_count"] == 3
    assert out["rule_vs_consensus"]["consensus_scored_n"] == 3
    assert out["rule_vs_consensus"]["disagreed_excluded_n"] == 1
    assert out["rule_vs_consensus"]["precision"] == pytest.approx(1.0)
    assert out["rule_vs_consensus"]["recall"] == pytest.approx(0.5)

    rc_md = kappa_mod.main(
        [
            "--rater1",
            str(r1_path),
            "--rater2",
            str(r2_path),
            "--rules",
            str(rules_path),
            "--format",
            "markdown",
        ]
    )
    assert rc_md == 0
    md = capsys.readouterr().out
    assert "## Inter-Rater Agreement (Cohen's kappa)" in md
    assert "## Shipped Rules vs Human Consensus" in md
