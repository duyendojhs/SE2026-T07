# Synthetic backtest instructions and interpretation

The registered `synthetic-known-outcomes-v1` fixture contains independently specified aggregate throughput, first-review latency, and cycle-time outcomes. The simulator estimate is generated from the seeded Method C synthetic calibration process; the truth labels are not produced by the production rule engine. The fixture has four evaluation units per metric.

The response reports MAE, MAPE, evaluation sample size, and zero-actual exclusions. MAPE is undefined when all actual values are zero and excludes zero denominators while reporting their count. The fixture is a small reproducibility and interface check, not the frozen V2/V3 research benchmark and not evidence of actual predictive calibration. Do not optimize its parameters or describe its output as real-world accuracy.

For a reproducible run, keep the same fixture ID, seed, replication count, simulator version, and code revision. Calibration uses only generated histories strictly before the synthetic cutoff; holdout labels are never passed to `fit_multistate`. Historical D-16 evaluation remains disabled until its windows and eligibility rules are approved.
