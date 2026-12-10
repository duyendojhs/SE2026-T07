# Traceability — FR ↔ Module ↔ Test ↔ Acceptance (SE2026-T07)

**Status:** đối chiếu tại thời điểm S1 (main + các PR docs). Trạng thái dùng thang `[ĐÃ CÓ]` / `[MỘT PHẦN]` / `[SẼ LÀM]` / Should-Could-Stretch.
**Related:** [`01-requirements/mvp-acceptance.md`](01-requirements/mvp-acceptance.md) · [`02-architecture/architecture.md`](02-architecture/architecture.md) · [`BUILD-CONTRACT.md`](BUILD-CONTRACT.md) · [`adr/README.md`](adr/README.md)

## 1. Functional requirements

| FR | Yêu cầu | Ưu tiên | Module/file | Test / bằng chứng | Trạng thái |
|---|---|---|---|---|---|
| FR-01 | Đăng nhập GitHub OAuth, tạo workspace | Must | `backend/app/auth/`, `api/auth.py` | `test_auth_session.py` | Đã có |
| FR-02 | Cài GitHub App, verify `installation_id` thuộc user | Must | `github/app_auth.py`, `api/auth.py` | `test_github_app_auth.py` | Một phần — live install chưa xác nhận |
| FR-03 | Backfill metadata 90 ngày, có cursor | Must | `ingestion/backfill.py` | `test_backfill.py` | Đã có |
| FR-04 | Webhook idempotent | Must | `github/webhook.py`, `api/webhooks.py` | `test_webhook.py` | Đã có |
| FR-05 | Chuẩn hoá issue/PR/review/commit, lọc PR khỏi issues | Must | `ingestion/normalizer.py` | `test_normalizer.py`, `test_allowlist.py` | Một phần — thiếu lọc `pull_request` + test |
| FR-06 | Metrics cấp team | Must | `metrics/` (chưa tạo) | — | Sẽ làm (S2) |
| FR-07 | Rule engine (YAML DSL, ADR-004) | Must | `rules/` (chưa tạo) | `backend/tests/rules/` (trống) | Sẽ làm (S2) |
| FR-08 | Findings API + evidence | Must | `models.Finding`, `api` (chưa có endpoint) | — | Sẽ làm (S2) |
| FR-09 | Dashboard tổng quan | Must | `frontend/` (skeleton) | — | Sẽ làm (S3) |
| FR-10 | Weekly summary có citation | Must | `ai/` (chưa tạo) | — | Sẽ làm (S3) |
| FR-11 | Audit log + privacy statement | Must | `audit/`, `PRIVACY.md` | `test_audit.py`, `test_audit_api.py`, `test_fixtures_privacy.py` | Một phần — trang `/privacy` chưa |
| FR-12 | Rate-limit handling + retry | Must | `github/client.py` | `test_rate_limit.py` | Đã có |
| FR-13 | Offline mocks + rule tests | Must | `backend/tests/fixtures/`, `mocks/` | `test_backfill.py`, `test_webhook.py` | Một phần — rule tests chưa |
| FR-14 | Working agreement | Should | `models.Agreement` | — | Sẽ làm (S4a) |
| FR-15 | Intervention ledger | Should | `models.Intervention` | — | Sẽ làm (S4a) |
| FR-16 | Contribution map đối xứng, không điểm (ADR-009) | Must | `contributions/` (chưa tạo) | — | Sẽ làm (S2–S3) |
| FR-16b | Collaboration graph | Should | `graph/` (chưa tạo) | — | Sẽ làm (S3) |
| FR-17 | Simulator + backtest | Could | `simulation/` (chưa tạo) | — | Sẽ làm (S4b) |
| FR-18 | Synthetic benchmark 60 team | Could | `benchmark/` (chưa tạo) | — | Sẽ làm (S5) |
| FR-19 | Transparency + hash chain verify | Should | `audit/service.py`, `api/tenants.py` | `test_audit_api.py` | Một phần — canonical JSON + checkpoint ngoài DB chưa |
| FR-20 | Export Markdown/PDF | Could | `exports/` (chưa tạo) | — | Sẽ làm (S4a) |
| FR-21 | Q&A trên facts | Stretch | `ai/` (chưa tạo) | — | Sẽ xem xét (S5) |
| FR-22 | Pulse survey + Perception Gap | Should | `models.PulseResponse` | — | Sẽ làm (S4a) |
| FR-23 | Repo Replay | Could | — | — | Sẽ xem xét (S5) |
| FR-24 | Báo cáo tiến độ (issue/PR/milestone) | Must | `metrics/` + dashboard | — | Sẽ làm (S2 backend, S3 UI) |
| FR-25 | Review depth, rule độc lập cờ AI | Should | `rules/` + `pr.ai_signal` (chưa có cột) | — | Sẽ làm (S2 rule, S3 UI) |
| FR-26 | Readiness map module × người | Should | `pr_files` (chưa có bảng) | — | Sẽ làm (S3, có điều kiện) |
| FR-27 | Dự báo milestone P50–P80 | Should | `metrics/` | — | Sẽ làm (S3) |

## 2. Evidence bắt buộc của đề

| Evidence | Nơi thể hiện | Trạng thái |
|---|---|---|
| API mocks | `backend/tests/fixtures/github_metadata.json`, `httpx.MockTransport` | Một phần — cần fixture từng edge case |
| Rule tests | `backend/tests/rules/` | Sẽ làm — thư mục đã tạo, chưa có test |
| Rate-limit handling | `github/client.py` | Đã có — `test_rate_limit.py` (403/`Retry-After`, exhaustion) |
| Audit log | `audit/service.py` | Một phần — cần canonical JSON + checkpoint ngoài DB trước S5 |
| Privacy statement | `PRIVACY.md` | Một phần — trang `/privacy` trên web chưa |

## 3. ADR coverage

| ADR | Quyết định | Trạng thái |
|---|---|---|
| ADR-001…006, ADR-008 | Monolith, multi-tenant, metadata-only, rule DSL, LLM narrates, PostgreSQL, audit chain | Accepted (đã merge S0/S1) |
| ADR-009 | Không individual score/ranking | Accepted — PR docs này |
| ADR-007 | Simulator DES | Sẽ viết trước S4 |
| ADR-010…013 | Level 5, pulse, audit archive, contribution map/consent | Sẽ viết trước S4a/S5/S2 theo `docs/adr/README.md` |

## 4. Phần "Một phần" cần đóng trước sprint tiếp theo

1. FR-05: lọc object `pull_request` khỏi bảng `issues` + test đếm trùng.
2. FR-11/FR-19: canonical JSON cho hash chain + checkpoint neo ngoài DB + trang `/privacy`.
3. FR-13: rule tests trong `backend/tests/rules/` khi rule engine ra đời (FR-07).
4. FR-02: xác nhận live install bằng credential App thật (hoặc video ghi nhận `[SẼ LÀM]` nếu chưa có).
5. NFR-12: mở rộng test tenant isolation từ repo list sang mọi bảng có `tenant_id`.
