# Blind Human-Labeled Rule Evaluation (`SE2026-T07`)

> **Status:** Pending blind labeling after 150-day live sync — **no Level-5 accuracy claim until populated.**

This document is **Layer 2** of the two-layer evaluation design (`ADR-010`):
- **Layer 1 (Synthetic Regression & Boundary Suite):** [`benchmark-results.md`](benchmark-results.md) verifies deterministic rule logic and boundary behavior on 65 synthetic teams. It does **not** measure real-world accuracy.
- **Layer 2 (This Document):** Independent blind human labeling over real historical metadata snapshots from `duyendojhs/SE2026-T07` (150-day semester dataset), scored for inter-rater agreement (**Cohen's kappa**) and rule **Precision / Recall / F1** against human consensus.

## 1. Blinding Protocol

- **Dataset:** 20–30 historical weekly / PR / module metadata snapshots exported from `duyendojhs/SE2026-T07` after the `BACKFILL_DAYS=150` live sync.
- **Independent Raters:**
  - **Rater 1:** `@Hatou1`
  - **Rater 2:** `@AnHoang15`
- **Blinding Rules:**
  1. Snapshots contain only allowlisted metadata (counts, timestamps, durations, module paths — never source code, diffs, or rule outputs).
  2. Both raters label each `item_id` independently (`positive`, `negative`, or `unobservable`) **without viewing shipped rule findings or the other rater's labels**.
  3. Shipped rule outputs are exported separately (`rules.jsonl`) and joined only after both rater files are frozen.
  4. Disagreed items are reported transparently and excluded from the consensus P/R/F1 denominator (no silent adjudication).

## 2. Reproducible Scoring Command

Run the stdlib-only CLI (`scripts/eval/cohens_kappa.py`) once both rater files and rule outputs are collected:

```bash
python scripts/eval/cohens_kappa.py \
  --rater1 eval/rater1_hatou1.jsonl \
  --rater2 eval/rater2_anhoang15.jsonl \
  --rules eval/shipped_rules.jsonl \
  --format markdown
```

Each JSONL line uses the minimal schema:

```json
{"item_id": "2026-W08:review_latency:team", "label": "positive"}
```

## 3. Inter-Rater Agreement (Cohen's kappa)

| Metric | Value |
|---|---:|
| Shared snapshots (`n`) | Pending (target: 20–30) |
| Observed agreement (`p_o`) | Pending |
| Expected chance agreement (`p_e`) | Pending |
| Cohen's kappa (`kappa`) | Pending |

## 4. Shipped Rules vs Human Consensus

| Consensus n | Disagreed excluded | Unobservable excluded | TP | FP | FN | TN | Precision | Recall | F1 |
|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Pending | Pending | Pending | Pending | Pending | Pending | Pending | Pending | Pending | Pending |

## 5. Caveats & Sign-Off

- **N=1 Repository Scope:** Snapshots come from a single university project repository (`duyendojhs/SE2026-T07`); results measure agreement on this team's history and do not generalize across arbitrary organizations (`D-14`/`D-15`).
- **Sign-off:** Pending completion and independent review by `@Hatou1` and `@AnHoang15`.
