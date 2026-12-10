# Sequence Diagrams — GitHub Project Coach (SE2026-T07)

**Related:** [`architecture.md`](architecture.md) · [`data-model.md`](data-model.md) · [`../01-requirements/use-cases.md`](../01-requirements/use-cases.md)

## 1. UC-02 — Cài GitHub App (verify installation_id)

```mermaid
sequenceDiagram
  actor Lead
  participant Web as Next.js
  participant API as FastAPI auth/
  participant GH as GitHub API
  participant DB as PostgreSQL
  Lead->>Web: Mo trang ket noi repo
  Web->>API: GET /auth/github/install
  API-->>Lead: Redirect sang GitHub App (setup_url)
  Lead->>GH: Cai App tren repo duoc chon
  GH-->>API: Callback kem installation_id (setup_action=install)
  API->>GH: GET /user/installations (token cua user)
  alt installation_id khong thuoc user
    GH-->>API: Khong co installation nay
    API-->>Lead: 403/400 - khong tao tenant/repo
  else installation_id hop le
    API->>DB: Luu Installation + Repository gan tenant_id
    API-->>Lead: Hien thi repo da cap quyen, sync_status=pending
  end
```

Điểm an toàn: không tin `installation_id` trên URL; chỉ lưu sau khi GitHub xác nhận installation thuộc user hiện tại. Chưa có credential GitHub App → sync trả `503`, không fallback PAT.

## 2. UC-03a — Backfill 90 ngày + strip trước DB/log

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
  loop Tung trang (ETag/cursor, rate budget)
    CL->>GH: GET issues / pulls / reviews / commits
    GH-->>CL: Payload co the chua patch/diff/body/diff_hunk
    CL->>NM: Chuyen payload
    NM->>NM: Tinh message_subject, body_length, has_code_block truoc
    NM->>NM: strip_payload() - bo field cam
    alt La PR nam trong ket qua issues endpoint
      NM->>DB: Khong luu vao issues (tranh dem trung)
    else metadata hop le
      NM->>DB: Upsert issues/pull_requests/pr_reviews/commits
    end
  end
  CL-->>API: 403/429 -> backoff theo Retry-After, khong retry 401/404
  API->>DB: Cap nhat sync_cursor, last_synced_at
  API-->>Lead: sync_status + so luong da ingest
```

## 3. UC-03b — Webhook idempotent

```mermaid
sequenceDiagram
  participant GH as GitHub
  participant WH as POST /webhooks/github
  participant DB as PostgreSQL
  participant Q as Queue/ingestion
  GH->>WH: Event kem X-Hub-Signature-256 + X-GitHub-Delivery
  WH->>WH: Verify chu ky HMAC
  alt Chu ky sai
    WH-->>GH: 401 - khong xu ly
  else Chu ky dung
    WH->>DB: INSERT processed_deliveries(delivery_id)
    alt delivery_id da ton tai
      DB-->>WH: Trung lap
      WH-->>GH: 200 - bo qua (idempotent)
    else Moi
      WH-->>GH: 202 Accepted
      WH->>Q: Xu ly bat dong bo (normalize + strip nhu backfill)
    end
  end
```

## 4. Audit hash chain — verify (UC-09)

```text
entry[n] = H( canonical_json(entry) || prev_hash = entry[n-1].entry_hash )
verify:    duyet toan chuoi theo tenant -> sap/xoa entry bat ky -> FAIL
           doi chieu checkpoint neo ngoai DB  -> lech           -> FAIL
```

Trạng thái hiện tại: chain + `/audit/verify` đã có (S1); canonical JSON và checkpoint neo ngoài DB là phần còn thiếu trước S5 (xem `docs/traceability.md` mục FR-11/FR-19).
