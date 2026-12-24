"""Stdlib-only CLI for pairwise Cohen's kappa and rule vs human-consensus P/R/F1.

Reads two independent blind rater label files (JSON or JSONL) and an optional
rule-output label file, computes inter-rater agreement (Cohen's kappa) and
rule Precision / Recall / F1 against human-consensus labels.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from collections.abc import Mapping
from pathlib import Path
from typing import Any

UNOBSERVABLE_LABEL = "unobservable"


def _extract_key(record: Mapping[str, Any]) -> str:
    for field in ("item_id", "snapshot_id", "id"):
        if field in record and record[field] is not None:
            return str(record[field])
    if "rule_id" in record and "unit_id" in record:
        return f"{record['rule_id']}:{record['unit_id']}"
    raise ValueError(f"record missing item identifier: {record!r}")


def load_labels(path: Path) -> dict[str, str]:
    """Load `{item_id: label}` from a JSON object, JSON list, or JSONL file."""
    text = path.read_text(encoding="utf-8").strip()
    if not text:
        return {}
    try:
        parsed: Any = json.loads(text)
    except json.JSONDecodeError:
        parsed = [json.loads(line) for line in text.splitlines() if line.strip()]

    if isinstance(parsed, dict):
        if "label" in parsed and any(
            k in parsed for k in ("item_id", "snapshot_id", "id", "unit_id")
        ):
            parsed = [parsed]
        else:
            return {str(k): str(v) for k, v in parsed.items()}
    if not isinstance(parsed, list):
        raise TypeError(f"unsupported JSON payload in {path}")

    labels: dict[str, str] = {}
    for record in parsed:
        if not isinstance(record, Mapping) or "label" not in record:
            raise ValueError(f"record must be an object containing 'label': {record!r}")
        key = _extract_key(record)
        if key in labels:
            raise ValueError(f"duplicate item id '{key}' in {path}")
        labels[key] = str(record["label"])
    return labels


def _interpret_kappa(kappa: float) -> str:
    if kappa < 0.0:
        return "poor"
    if kappa <= 0.20:
        return "slight"
    if kappa <= 0.40:
        return "fair"
    if kappa <= 0.60:
        return "moderate"
    if kappa <= 0.80:
        return "substantial"
    return "almost_perfect"


def compute_cohens_kappa(
    rater1: Mapping[str, str],
    rater2: Mapping[str, str],
) -> dict[str, Any]:
    """Compute pairwise Cohen's kappa over items labeled by both raters."""
    common = sorted(set(rater1) & set(rater2))
    n = len(common)
    if n == 0:
        raise ValueError("no overlapping items between rater1 and rater2")

    agree = sum(1 for key in common if rater1[key] == rater2[key])
    p_o = agree / n

    counts1 = Counter(rater1[key] for key in common)
    counts2 = Counter(rater2[key] for key in common)
    categories = sorted(set(counts1) | set(counts2))
    p_e = sum((counts1[cat] / n) * (counts2[cat] / n) for cat in categories)

    note: str | None = None
    if p_e == 1.0:
        # Both raters assigned the exact same single label to every item.
        kappa = 1.0 if p_o == 1.0 else 0.0
        note = "perfect_unanimous_agreement" if p_o == 1.0 else "degenerate_expected_agreement"
    else:
        kappa = (p_o - p_e) / (1.0 - p_e)

    return {
        "n": n,
        "agreement_count": agree,
        "disagreement_count": n - agree,
        "agreement_rate": p_o,
        "expected_agreement": p_e,
        "kappa": kappa,
        "interpretation": _interpret_kappa(kappa),
        "kappa_note": note,
        "categories": categories,
        "missing_in_rater1": sorted(set(rater2) - set(rater1)),
        "missing_in_rater2": sorted(set(rater1) - set(rater2)),
    }


def compute_rule_metrics(
    rater1: Mapping[str, str],
    rater2: Mapping[str, str],
    rule_labels: Mapping[str, str],
    *,
    positive_label: str = "positive",
) -> dict[str, Any]:
    """Compute Precision / Recall / F1 of shipped rules against human consensus labels."""
    common = sorted(set(rater1) & set(rater2) & set(rule_labels))
    tp = fp = fn = tn = 0
    disagreed_excluded = 0
    unobservable_excluded = 0

    for key in common:
        if rater1[key] != rater2[key]:
            disagreed_excluded += 1
            continue
        consensus = rater1[key]
        if consensus == UNOBSERVABLE_LABEL:
            unobservable_excluded += 1
            continue
        actual_pos = consensus == positive_label
        pred_pos = rule_labels[key] == positive_label
        if actual_pos and pred_pos:
            tp += 1
        elif not actual_pos and pred_pos:
            fp += 1
        elif actual_pos and not pred_pos:
            fn += 1
        else:
            tn += 1

    precision = tp / (tp + fp) if (tp + fp) else None
    recall = tp / (tp + fn) if (tp + fn) else None
    if precision is not None and recall is not None:
        f1: float | None = (
            2 * precision * recall / (precision + recall) if (precision + recall) else 0.0
        )
    else:
        f1 = None

    return {
        "positive_label": positive_label,
        "evaluated_common_n": len(common),
        "consensus_scored_n": tp + fp + fn + tn,
        "disagreed_excluded_n": disagreed_excluded,
        "unobservable_excluded_n": unobservable_excluded,
        "tp": tp,
        "fp": fp,
        "fn": fn,
        "tn": tn,
        "precision": precision,
        "recall": recall,
        "f1": f1,
    }


def _fmt(value: float | None) -> str:
    return "N/A" if value is None else f"{value:.3f}"


def render_markdown(result: Mapping[str, Any]) -> str:
    iaa = result["inter_rater"]
    lines = [
        "## Inter-Rater Agreement (Cohen's kappa)",
        "",
        "| Metric | Value |",
        "|---|---:|",
        f"| Shared items (`n`) | {iaa['n']} |",
        f"| Observed agreement (`p_o`) | {_fmt(iaa['agreement_rate'])} ({iaa['agreement_count']}/{iaa['n']}) |",
        f"| Expected chance agreement (`p_e`) | {_fmt(iaa['expected_agreement'])} |",
        f"| Cohen's kappa (`kappa`) | {_fmt(iaa['kappa'])} ({iaa['interpretation']}) |",
    ]
    if iaa.get("kappa_note"):
        lines.append(f"| Note | `{iaa['kappa_note']}` |")

    rules = result.get("rule_vs_consensus")
    if rules is not None:
        lines.extend(
            [
                "",
                "## Shipped Rules vs Human Consensus",
                "",
                "| Consensus n | Disagreed excluded | Unobservable excluded | TP | FP | FN | TN | Precision | Recall | F1 |",
                "|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
                (
                    f"| {rules['consensus_scored_n']} | {rules['disagreed_excluded_n']} | "
                    f"{rules['unobservable_excluded_n']} | {rules['tp']} | {rules['fp']} | "
                    f"{rules['fn']} | {rules['tn']} | {_fmt(rules['precision'])} | "
                    f"{_fmt(rules['recall'])} | {_fmt(rules['f1'])} |"
                ),
            ]
        )
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Compute pairwise Cohen's kappa and rule Precision/Recall/F1 vs human consensus."
    )
    parser.add_argument("--rater1", type=Path, required=True, help="Rater 1 JSON/JSONL labels")
    parser.add_argument("--rater2", type=Path, required=True, help="Rater 2 JSON/JSONL labels")
    parser.add_argument(
        "--rules",
        type=Path,
        default=None,
        help="Optional shipped-rule output JSON/JSONL labels",
    )
    parser.add_argument(
        "--positive-label",
        default="positive",
        help="Label treated as positive class for Precision/Recall/F1 (default: positive)",
    )
    parser.add_argument(
        "--format",
        choices=("markdown", "json"),
        default="markdown",
        help="Output format (default: markdown)",
    )
    args = parser.parse_args(argv)

    try:
        r1 = load_labels(args.rater1)
        r2 = load_labels(args.rater2)
        payload: dict[str, Any] = {"inter_rater": compute_cohens_kappa(r1, r2)}
        if args.rules is not None:
            rule_labels = load_labels(args.rules)
            payload["rule_vs_consensus"] = compute_rule_metrics(
                r1, r2, rule_labels, positive_label=args.positive_label
            )
    except (OSError, TypeError, ValueError, json.JSONDecodeError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    if args.format == "json":
        print(json.dumps(payload, indent=2, sort_keys=True))
    else:
        print(render_markdown(payload), end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
