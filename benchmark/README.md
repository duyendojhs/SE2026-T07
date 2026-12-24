# Synthetic benchmark input contract

This directory contains the reproducible metadata-only input for Issue #75. The taxonomy and candidate labels are **proposed and pending human review**; the generated set is not an approved benchmark result and includes no performance measurements.

## Files

- `teams.jsonl`: one self-contained team bundle per line, sorted by team ID.
- `ground_truth.jsonl`: one scenario-derived label bundle per team, sorted by team ID and evaluation unit.
- `manifest.json`: generator/version, master and per-team seeds, fixed window, scenario injections, rule versions, file sizes, SHA-256 hashes, dataset inventory hash, and approval status.

Each bundle has a synthetic tenant and repository, members and consent metadata, issues, pull requests, reviews, commits, comment metadata, and PR file metadata. Relationships use deterministic UUIDv5 IDs. `last_activity_at` is a synthetic event-derived metric input; `updated_at` remains a sync timestamp and is deliberately independent. Missing values remain `null` or missing observations. Comments contain only `body_length` and `has_code_block`; commits contain only a short synthetic `message_subject`. The revert edge case uses a synthetic revert-like subject, because the shipped rules do not consume revert metadata.

## Ground truth and evaluation units

The versioned scenario plan in `backend/app/benchmark/generator.py` declares the intended label and evaluation unit before evaluation. Ground-truth labels come from those declarations, not from predicates copied from production rules; incidental threshold crossings remain visible as false positives or false negatives. The generator does not import or invoke production rules, metrics, or the evaluator. Labels are `positive`, `negative`, or `unobservable`; the missing-data edge explicitly marks review latency and review concentration unobservable. For standard rule evaluation, exclude unobservable labels from confusion-matrix counts and retain them in coverage reporting.

| Rule | Unit | Label coverage |
|---|---|---|
| `stale_pr@v1` | Team at fixed `as_of` | One per team |
| `stale_issue@v1` | Team at fixed `as_of` | One per team |
| `wip_limit@v1` | Team at fixed `as_of` | One per team |
| `review_concentration@v2` | Team at fixed `as_of` | One per team; missing-data edge is unobservable |
| `review_latency@v2` | Team at fixed `as_of` | One per team; missing-data edge is unobservable |
| `review_too_fast@v1` | Pull request | One per PR |
| `module_coverage_risk@v1` | Observed module within team | One per observed module |

`baseline-v1.2.0/` preserves the original 60-team dataset byte-for-byte: seven proposed archetypes with eight teams each, plus one noisy, missing-data, bot-heavy, and revert-heavy edge team. Its manifest retains the original seed and SHA-256 values.

The root dataset is the additive `1.3.0-proposed` regression extension: those same 60 baseline teams followed by ten deterministic instances across six scenario types:

| Scenario type | Instances | Purpose |
|---|---:|---|
| `review_latency_jitter` | 3 | Hand-calculated medians at 47.5, 48.0, and 49.0 hours against the shipped `> 48h` rule. |
| `wip_boundary_triplet` | 3 | Five, six, and seven open non-draft PRs against the shipped `> 5` rule. |
| `deadline_week_burst` | 1 | Eight PR arrivals in the final seven-day span, with otherwise healthy rule signals. |
| `partial_missing_review_timestamps` | 1 | Two missing timestamps and six observed reviews, exactly the shipped minimum sample. |
| `sparse_low_volume_noisy` | 1 | Two widely spread review observations; latency and concentration are unobservable below n=6. |
| `mixed_signal_stale_pr` | 1 | One stale open PR among otherwise recently active or merged work. |

Scenario expectations are declared in the generator before evaluation and remain proposed, pending human review. Context-only patterns do not receive invented labels for rules the product does not ship. The runner's scores are synthetic regression results, not real-world validity or effectiveness evidence.

## Generate and validate

Run from `backend/` with Python 3.12:

```powershell
py -3.12 -m app.benchmark.generator --seed 20261001 --output ..\benchmark\baseline-v1.2.0
py -3.12 -m app.benchmark.runner --seed 20261001 --dataset-dir ..\benchmark\baseline-v1.2.0
py -3.12 -m pytest tests/benchmark -q
```

To regenerate the additive root dataset, use `--extended`:

```powershell
py -3.12 -m app.benchmark.generator --seed 20261001 --extended --output ..\benchmark
py -3.12 -m app.benchmark.runner --seed 20261001 --dataset-dir ..\benchmark
```

To evaluate the preserved comparison baseline, point the runner at `..\benchmark\baseline-v1.2.0`. Do not overwrite that directory when regenerating the extension.

Generation is offline and uses only the Python standard library. Output paths do not enter artifact bytes. Repeated runs with the same generator version, integer seed, and same Python runtime produce byte-identical UTF-8/LF artifacts. This implementation was exercised locally on CPython 3.12; CI uses CPython 3.12 and runs the same subprocess repeatability test. Cross-version and cross-operating-system byte identity are not claimed.

The manifest hashes the exact UTF-8 bytes (including final LF) of each JSONL file. `dataset_sha256` is SHA-256 of the UTF-8 concatenation of sorted entries in the form `relative-name NUL lowercase-file-sha256 LF`. The manifest does not hash itself; downstream reports may compute a separate SHA-256 over its exact bytes.

The Issue #75 runner loads one JSON object per JSONL line, joins by stable IDs, respects `evaluation_unit`, `rule_id`, and `rule_version`, and verifies each file hash plus `dataset_sha256` before evaluation. Its report includes the manifest observation window and cites [`ADR-010`](../docs/adr/ADR-010-level5-evidence.md), as required by the ADR. The displayed dataset SHA-256 is the inventory hash recorded in the manifest, not a hash of the manifest file itself. Per-rule precision, recall, F1, false-positive rate, confusion counts, and versioned false-positive/false-negative units are recorded in `docs/04-quality/benchmark-results.md`. The confidence field is categorical rather than a calibrated probability, so calibration scores are not reported. Rule-version mismatches stop evaluation.

## Limits

The taxonomy, intended labels, and observation-window choices require reviewer/team approval before interpreting these data as approved ground truth. Generated activity is synthetic metadata and does not model real students. No individual scores or rankings are present. The generator does not access GitHub, an LLM, credentials, Docker, databases, source code, comment bodies, or patches.
