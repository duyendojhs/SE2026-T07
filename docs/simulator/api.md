# Simulator API contract

## Scenario run

`POST /api/v1/tenants/{slug}/simulator/scenario-runs`

```json
{
  "repository_id": "<tenant-owned UUID>",
  "calibration_mode": "synthetic",
  "seed": 20261223,
  "replications": 100,
  "weeks": 8
}
```

Unknown fields are rejected. Seed is 0–2,147,483,647, replications are 10–500, and weeks are 2–12. `calibration_mode` is `synthetic` or `historical`. Historical returns HTTP 200 with `status: unavailable`, reason `chronology_not_approved`, and no fabricated substitute. Invalid schema or bounds produce 422. Missing session yields 401, insufficient role or tenant mismatch yields 403, and absent or cross-tenant repository yields 404.

Available synthetic responses include the simulator version, scenario definition, synthetic calibration count, future-data-exclusion flag, seed, paired replications, aggregate metric percentiles, aggregate censoring/exclusion counts, limitations, and research disclosures. No tenant/repository UUID, PR number, event trace, reviewer identity, or record-level output is serialized.

## Synthetic backtest

`POST /api/v1/tenants/{slug}/simulator/backtests` accepts a registry-known fixture ID (`synthetic-known-outcomes-v1`), seed, and bounded replications. Clients cannot submit records or labels. It returns metric MAE, MAPE, MAPE sample counts, and zero-actual exclusions for the fixed synthetic evaluation fixture. This local harness is a mechanics demonstration, not historical predictive validation.
