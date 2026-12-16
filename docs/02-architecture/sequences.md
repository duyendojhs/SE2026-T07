# Sequence Diagrams — GitHub Project Coach (SE2026-T07)

**Related:** [`architecture.md`](architecture.md) · [`data-model.md`](data-model.md) · [`../01-requirements/use-cases.md`](../01-requirements/use-cases.md)

## 1. UC-02 — Install GitHub App (verify installation_id)

```mermaid
sequenceDiagram
  actor Lead
  participant Web as Next.js
  participant API as FastAPI auth/
  participant GH as GitHub API
  participant DB as PostgreSQL
  Lead->>Web: Open connect-repo page
  Web->>API: GET /auth/github/install
  API-->>Lead: Redirect to GitHub App (setup_url)
  Lead->>GH: Install App on selected repo
  GH-->>API: Callback with installation_id (setup_action=install)
  API->>GH: GET /user/installations (user token)
  alt installation_id does not belong to user
    GH-->>API: No such installation for this user
    API-->>Lead: 403/400 - create no tenant/repo
  else installation_id is valid
    API->>DB: Store Installation + Repository under tenant_id
    API-->>Lead: Show authorized repo, sync_status=pending
  end
```

Security point: never trust the `installation_id` on the setup URL. Store it only after GitHub confirms it belongs to the current user. Without GitHub App credentials, sync returns `503` — never a PAT fallback.

## 2. UC-03a — 90-day backfill + strip before DB/log

```mermaid
sequenceDiagram
  actor Lead
  participant API as FastAPI ingestion/
  participant CL as github/ client
  participant GH as GitHub REST API
  participant NM as normalizer + strip_payload
  participant DB as PostgreSQL
  Lead->>API: POST /tenants/{slug}/repos/{id}/sync
  API->>CL: backfill(repo, days=BACKFILL_DAYS, cursor)
  loop Per page (ETag/cursor, rate budget)
    CL->>GH: GET issues / pulls / reviews / commits
    GH-->>CL: Payload may contain patch/diff/body/diff_hunk
    CL->>NM: Hand over payload
    NM->>NM: Compute message_subject, body_length, has_code_block first
    NM->>NM: strip_payload() - drop forbidden keys
    alt PR object inside issues endpoint results
      NM->>DB: Do not store in issues (avoid double counting)
    else valid metadata
      NM->>DB: Upsert issues/pull_requests/pr_reviews/commits
    end
  end
  CL-->>API: 403/429 -> backoff per Retry-After, never retry 401/404
  API->>DB: Update sync_cursor, last_synced_at
  API-->>Lead: sync_status + ingested counts
```

## 3. UC-03b — Idempotent webhook

```mermaid
sequenceDiagram
  participant GH as GitHub
  participant WH as POST /webhooks/github
  participant DB as PostgreSQL
  participant Q as Queue/ingestion
  GH->>WH: Event with X-Hub-Signature-256 + X-GitHub-Delivery
  WH->>WH: Verify HMAC signature
  alt Bad signature
    WH-->>GH: 401 - do not process
  else Signature valid
    WH->>DB: INSERT processed_deliveries(delivery_id)
    alt delivery_id already exists
      DB-->>WH: Duplicate
      WH-->>GH: 200 - discarded (idempotent)
    else New delivery
      WH-->>GH: 202 Accepted
      WH->>Q: Process asynchronously (normalize + strip as in backfill)
      Q->>DB: issues closed -> closed_by_login = sender (fallback issue.closed_by)
      Q->>DB: later label/edit/assign events keep the recorded closer
    end
  end
```

Worker note: when Redis/ARQ is unavailable the webhook endpoint processes the
event inline with the same normalizer, so tests and local runs behave like the
queue path.

## 4. Audit hash chain — verify (UC-09)

```text
entry[n] = H( canonical_json(entry) || prev_hash = entry[n-1].entry_hash )
verify:    walk the full chain per tenant -> any edited/deleted entry -> FAIL
           compare against the checkpoint anchored outside the DB -> mismatch -> FAIL
```

Current state: chain + `/audit/verify` exist (S1); request/entry hashing uses canonical JSON, and checkpoints are anchored to per-tenant JSON files under `AUDIT_CHECKPOINT_PATH` — verify fails on a missing/mismatched anchor (see `docs/traceability.md`, FR-11/FR-19).
