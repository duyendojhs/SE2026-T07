# Synthetic Regression & Boundary Suite

> Deterministic rule regression suite only: verifies rule logic and boundary behavior on synthetic teams. It is NOT proof of real-world accuracy, which is evaluated separately via blind human labeling in [`human-eval-results.md`](human-eval-results.md). Ground-truth labels remain pending human approval; do not use this report to make effectiveness claims or grade students.

- Teams: 65
- Observation window: `2025-01-01T00:00:00Z` to `2025-03-26T00:00:00Z`
- Generator version: `1.3.0-proposed`
- Master seed: `20261001`
- Dataset SHA-256 (from manifest): `f3ceeb08980a5e01904c75905bf18ae2c63e649ef941ada5976de9f2fcbbd64d`
- Ground-truth status: `proposed_pending_human_review`
- Evidence decision: [`ADR-010 — Level-5 evidence`](../adr/ADR-010-level5-evidence.md)

## Per-rule results

| Rule | Scored n | Positive n | Negative n | Unobservable n | Unobservable predictions n | TP | FP | FN | TN | Precision | Recall | F1 | FPR |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `module_coverage_risk@v1` | 74 | 9 | 65 | 0 | 0 | 9 | 0 | 0 | 65 | 1.000 | 1.000 | 1.000 | 0.000 |
| `review_concentration@v2` | 64 | 9 | 55 | 1 | 0 | 9 | 0 | 0 | 55 | 1.000 | 1.000 | 1.000 | 0.000 |
| `review_latency@v2` | 64 | 8 | 56 | 1 | 0 | 8 | 1 | 0 | 55 | 0.889 | 1.000 | 0.941 | 0.018 |
| `review_too_fast@v1` | 616 | 7 | 609 | 0 | 0 | 7 | 0 | 0 | 609 | 1.000 | 1.000 | 1.000 | 0.000 |
| `stale_issue@v1` | 65 | 8 | 57 | 0 | 0 | 8 | 0 | 0 | 57 | 1.000 | 1.000 | 1.000 | 0.000 |
| `stale_pr@v1` | 65 | 9 | 56 | 0 | 0 | 9 | 0 | 0 | 56 | 1.000 | 1.000 | 1.000 | 0.000 |
| `wip_limit@v1` | 65 | 8 | 57 | 0 | 0 | 8 | 0 | 0 | 57 | 1.000 | 1.000 | 1.000 | 0.000 |

Precision, recall, F1, and FPR use the scored sample shown as `n`; unobservable labels are excluded. `N/A` means the metric has no valid denominator.

## False positives

- `review_latency@v2` — `edge-057`

## False negatives

None.

## Limitations

- Rule confidence is categorical (`low`/`medium`/`high`), not a calibrated probability; calibration metrics are not reported.
- Synthetic scenarios test deterministic rule regressions and boundary conditions; they do not represent real student activity or real-world accuracy (see `docs/04-quality/human-eval-results.md`). Ground-truth taxonomy and labels are pending human approval.
- Results are reproducible from the master seed and the dataset manifest; they are not a field-study or effectiveness result.
