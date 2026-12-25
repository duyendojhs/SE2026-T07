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

There are 65 teams: seven proposed archetypes with eight teams each (56 teams), and nine edge/borderline control teams — one each for `noisy`, `missing_data`, `bot_heavy`, `revert_heavy`, `near_threshold_jitter`, `bursty_deadline_week`, `partial_missing_review_ts`, `borderline_hhi_split`, and `draft_heavy_wip_boundary` (`edge-057` through `edge-065`, per #283 and `manifest.json`). Near-boundary controls include exactly five open PRs, a 48-hour review delay, a 399-line fast-reviewed PR, and a scenario with no sufficient review sample. The noisy `edge-057` declares only `stale_pr`; noise that incidentally crosses review-latency thresholds stays labeled negative. Edge-only contextual injections are not assigned to a nonexistent production rule.

## Generate and validate

Run from `backend/` with Python 3.12:

```powershell
py -3.12 -m app.benchmark.generator --seed 20261001 --output ..\benchmark
py -3.12 -m app.benchmark.runner --seed 20261001
py -3.12 -m pytest tests/benchmark -q
```

Generation is offline and uses only the Python standard library. Output paths do not enter artifact bytes. Repeated runs with the same generator version, integer seed, and same Python runtime produce byte-identical UTF-8/LF artifacts. This implementation was exercised locally on CPython 3.12; CI uses CPython 3.12 and runs the same subprocess repeatability test. Cross-version and cross-operating-system byte identity are not claimed.

The manifest hashes the exact UTF-8 bytes (including final LF) of each JSONL file. `dataset_sha256` is SHA-256 of the UTF-8 concatenation of sorted entries in the form `relative-name NUL lowercase-file-sha256 LF`. The manifest does not hash itself; downstream reports may compute a separate SHA-256 over its exact bytes.

The Issue #75 runner loads one JSON object per JSONL line, joins by stable IDs, respects `evaluation_unit`, `rule_id`, and `rule_version`, and verifies each file hash plus `dataset_sha256` before evaluation. Its report includes the manifest observation window and cites [`ADR-010`](../docs/adr/ADR-010-level5-evidence.md), as required by the ADR. The displayed dataset SHA-256 is the inventory hash recorded in the manifest, not a hash of the manifest file itself. Per-rule precision, recall, F1, false-positive rate, confusion counts, and versioned false-positive/false-negative units are recorded in `docs/04-quality/benchmark-results.md`. The confidence field is categorical rather than a calibrated probability, so calibration scores are not reported. Rule-version mismatches stop evaluation.

## Limits

The taxonomy, intended labels, and observation-window choices require reviewer/team approval before interpreting these data as approved ground truth. Generated activity is synthetic metadata and does not model real students. No individual scores or rankings are present. The generator does not access GitHub, an LLM, credentials, Docker, databases, source code, comment bodies, or patches.
