# Synthetic rule benchmark

> Provisional results: ground-truth labels require human approval. Do not use this report to make effectiveness claims or grade students.

- Teams: 60
- Observation window: `2025-01-01T00:00:00Z` to `2025-03-26T00:00:00Z`
- Generator version: `1.2.0-proposed`
- Master seed: `20261001`
- Dataset SHA-256 (from manifest): `a2af6f32c59844fb2a4f6a3eb276f21b2b1fe6a2463bf18094dc62fcddf553a5`
- Ground-truth status: `proposed_pending_human_review`
- Evidence decision: [`ADR-010 — Level-5 evidence`](../adr/ADR-010-level5-evidence.md)

## Per-rule results

| Rule | Scored n | Positive n | Negative n | Unobservable n | Unobservable predictions n | TP | FP | FN | TN | Precision | Recall | F1 | FPR |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `module_coverage_risk@v1` | 69 | 9 | 60 | 0 | 0 | 9 | 0 | 0 | 60 | 1.000 | 1.000 | 1.000 | 0.000 |
| `review_concentration@v2` | 59 | 8 | 51 | 1 | 0 | 8 | 0 | 0 | 51 | 1.000 | 1.000 | 1.000 | 0.000 |
| `review_latency@v2` | 59 | 7 | 52 | 1 | 0 | 7 | 1 | 0 | 51 | 0.875 | 1.000 | 0.933 | 0.019 |
| `review_too_fast@v1` | 570 | 7 | 563 | 0 | 0 | 7 | 0 | 0 | 563 | 1.000 | 1.000 | 1.000 | 0.000 |
| `stale_issue@v1` | 60 | 8 | 52 | 0 | 0 | 8 | 0 | 0 | 52 | 1.000 | 1.000 | 1.000 | 0.000 |
| `stale_pr@v1` | 60 | 9 | 51 | 0 | 0 | 9 | 0 | 0 | 51 | 1.000 | 1.000 | 1.000 | 0.000 |
| `wip_limit@v1` | 60 | 7 | 53 | 0 | 0 | 7 | 0 | 0 | 53 | 1.000 | 1.000 | 1.000 | 0.000 |

Precision, recall, F1, and FPR use the scored sample shown as `n`; unobservable labels are excluded. `N/A` means the metric has no valid denominator.

## False positives

- `review_latency@v2` — `edge-057`

## False negatives

None.

## Limitations

- Rule confidence is categorical (`low`/`medium`/`high`), not a calibrated probability; calibration metrics are not reported.
- Synthetic scenarios do not represent real student activity. Ground-truth taxonomy and labels are pending human approval.
- Results are reproducible from the master seed and the dataset manifest; they are not a field-study or effectiveness result.
