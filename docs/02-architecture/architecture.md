# Architecture — GitHub Project Coach (SE2026-T07)

**Status:** tài liệu kiến trúc trong repo. Phân biệt rõ **hiện có hôm nay** (S0/S1) với **hình dạng mục tiêu** (S2–S5) — không mô tả module chưa tồn tại như đã có.
**Related:** [`data-model.md`](data-model.md) · [`sequences.md`](sequences.md) · [`../01-requirements/use-cases.md`](../01-requirements/use-cases.md) · [`../adr/`](../adr/README.md) · [`../BUILD-CONTRACT.md`](../BUILD-CONTRACT.md)

Quyết định nền: [ADR-001 modular monolith](../adr/ADR-001-modular-monolith.md) · [ADR-006 PostgreSQL](../adr/ADR-006-postgresql.md) · [ADR-003 metadata-only](../adr/ADR-003-metadata-only.md).

---

## 1. C4 — System Context

```mermaid
flowchart LR
  LEAD([Team lead])
  MEM([Member])
  subgraph COACH[GitHub Project Coach]
    WEB[Next.js Frontend<br/>dashboard - findings - contribution map]
    API[FastAPI Backend<br/>modular monolith]
    DB[(PostgreSQL 16<br/>metadata - findings - audit)]
    REDIS[(Redis + ARQ<br/>queue - cache)]
  end
  GH[GitHub App / REST / GraphQL<br/>webhooks]
  LLM[LLM provider - tuy chon<br/>chi nhan facts da loc]
  MEM -->|HTTPS| WEB
  LEAD -->|HTTPS| WEB
  WEB -->|REST JSON| API
  API --> DB
  API --> REDIS
  API -->|REST/GraphQL + webhook| GH
  API -.->|facts JSON, khong code| LLM
```

## 2. C4 — Container

```mermaid
flowchart TB
  subgraph BROWSER[Browser]
    FE[frontend/ - Next.js 14 App Router<br/>TypeScript - Tailwind]
  end
  subgraph MONOLITH[Backend modular monolith - FastAPI]
    API2[api/<br/>REST endpoints]
    AUTH[auth/<br/>OAuth - session - tenant]
    GHc[github/<br/>client - rate limit - allowlist]
    ING[ingestion/<br/>backfill - webhook - normalizer]
    AUD[audit/<br/>hash chain - verify]
    FUT[metrics/ contributions/ rules/ ai/<br/>S2-S3 - chua ton tai]
  end
  FE -->|REST| API2
  API2 --> AUTH
  API2 --> ING
  AUTH --> GHc
  ING --> GHc
  ING -. "S2: facts" .-> FUT
  FUT -. "findings" .-> API2
  API2 --> AUD
  API2 --> DB2[(PostgreSQL)]
  ING --> DB2
```

## 3. Hiện có hôm nay vs Mục tiêu

| Area | Hôm nay (main) | Mục tiêu | Vị trí |
|---|---|---|---|
| API (`/health`, `/ready`, `/api/v1/...`) | Có (S1) | Thêm findings/metrics/contribution endpoints (S2) | `backend/app/api/` |
| Auth OAuth + session + tenant resolution | Có (S1) | Giữ nguyên ranh giới | `backend/app/auth/` |
| GitHub client: rate limit, retry, allowlist, ETag | Có | Thêm GraphQL `pr_files` khi cần readiness map (S3, có điều kiện) | `backend/app/github/` |
| Ingestion: backfill 90 ngày, webhook, normalizer + strip | Có (S1) | Bổ sung lọc PR-khỏi-issues + test (FR-05 còn thiếu) | `backend/app/ingestion/` |
| Audit hash chain + verify API | Có (S1) | Canonical JSON + checkpoint neo ngoài DB (trước S5) | `backend/app/audit/` |
| Schema + migration `3ffc12e866fb_initial_s1` | Có (S1) | `findings.deleted_at` (S4a), `pr_files` (S3 khi cần) | `backend/app/models.py`, `backend/alembic/` |
| Metrics / contributions / rules | **Chưa có thư mục** | `[SẼ LÀM]` S2 theo sprint, không tạo rỗng trước | — |
| AI narrate + fallback | **Chưa có** | `[SẼ LÀM]` S3, mặc định mock | — |
| Frontend dashboard | Skeleton `app/layout.tsx`, `app/page.tsx` | Dashboard thật ở S3 | `frontend/` |
| Queue worker ARQ trong compose | Chưa có service worker | Thêm ở S2 khi webhook xử lý async thật | `compose.yml` |
| Web service trong compose | Chỉ chạy local `npm run dev` | Thêm service + Dockerfile trước demo | `compose.yml`, `frontend/` |

## 4. Thành phần và trách nhiệm

| Module | Trách nhiệm | Không làm | Trạng thái |
|---|---|---|---|
| `api/` | REST endpoints, validation | Business logic nặng | Một phần |
| `auth/` | OAuth, session, RBAC, resolve tenant | Gọi GitHub API nghiệp vụ | Đã có |
| `github/` | Client, token theo installation, rate limit, retry, field allowlist | Tính metrics | Đã có |
| `ingestion/` | Backfill, webhook, normalize, idempotency | Quyết định rule | Đã có |
| `metrics/` | Chỉ số cấp team, censoring, hiển thị `n` | Gọi LLM | Sẽ làm (S2) |
| `contributions/` | Đếm hoạt động người × loại, đối xứng | Điểm/xếp hạng/gộp chỉ số | Sẽ làm (S2) |
| `rules/` | Rule DSL YAML, evaluator, registry, evidence | Chạm DB trực tiếp (nhận facts) | Sẽ làm (S2) |
| `ai/` | Prompt, grounding, citation, validator, mock, fallback | Tính số, xếp hạng finding | Sẽ làm (S3) |
| `audit/` | Append-only hash chain, verify | Sửa/xoá entry | Đã có |
| `graph/`, `coaching/`, `pulse/`, `simulation/`, `exports/` | Mở rộng S4–S5 | — (xem traceability) | Sẽ làm |

## 5. Dependency rules

1. `frontend/` chỉ nói chuyện với backend qua REST; không gọi GitHub trực tiếp, không giữ token GitHub dài hạn.
2. `github/` là nơi duy nhất chạm GitHub API; module khác dùng qua client này để rate-limit/allowlist áp dụng đồng nhất.
3. `strip_payload()` chạy **trước** khi ghi DB và **trước** khi log (invariant I-01…I-03, I-11).
4. Mọi query nghiệp vụ lọc theo `tenant_id` lấy từ session/URL đã resolve, không tin `tenant_id` client gửi.
5. `rules/` nhận facts, không truy cập DB trực tiếp; `ai/` chỉ nhận facts đã kiểm duyệt, không chạm DB/GitHub.
6. Không microservice, không queue ngoài Redis/ARQ (ADR-001).

## 6. Luồng dữ liệu chính

```text
GitHub webhook --> verify chu ky --> dedupe delivery_id --> queue
Backfill (cursor) --> GitHub client (rate budget, ETag) --+
                                                          v
                                            normalize + allowlist strip
                                                          v
                                            PostgreSQL (metadata da loc)
                                                          v
                                   metrics snapshot --> rule engine --> findings
                                                          v
                                   dashboard / weekly summary (LLM chi narrate)
```

Chi tiết từng luồng ở [`sequences.md`](sequences.md). Ranh giới dữ liệu ở [`data-model.md`](data-model.md).

## 7. Deploy & CI

- Demo: Docker Compose (`compose.yml`); public sau này Fly.io/Render — chưa triển khai.
- CI (`.github/workflows/ci.yml`): governance audit (file cốt lõi tồn tại) · backend Ruff/mypy/Alembic/pytest (PostgreSQL service, offline) · frontend `npm ci` + build · compose config.
- Test offline bằng fixture trong `backend/tests/fixtures/` + `httpx.MockTransport`; CI không gọi mạng ngoài.

## 8. Khác biệt thiết kế vs repo (ghi rõ, không bỏ qua)

| Hạng mục | Contract/guide | Repo hiện tại | Xử lý |
|---|---|---|---|
| Tên bảng | `repos`, `reviews` | `repositories`, `pr_reviews` | Giữ code; mapping ở data-model |
| Worker service | ARQ worker trong compose | Chưa có | Thêm S2 |
| `pr_files` | Bảng cho module graph | Chưa có | Chỉ thêm ở S3 khi cần FR-26 |
| `findings.deleted_at` | Soft delete | Chưa có cột | Migration S4a |
| HTTP mock | Guide ghi respx | `httpx.MockTransport` | Giữ hiện tại |
