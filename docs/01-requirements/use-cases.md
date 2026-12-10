# Use Cases — GitHub Project Coach (SE2026-T07)

**Status:** đặc tả use case cho SRS; module `metrics/`, `rules/`, frontend dashboard thuộc sprint S2/S3 (xem trạng thái từng UC).
**Related:** [`product-brief.md`](product-brief.md) · [`mvp-acceptance.md`](mvp-acceptance.md) · [`../02-architecture/architecture.md`](../02-architecture/architecture.md) · [`../adr/ADR-009-no-individual-score.md`](../adr/ADR-009-no-individual-score.md)

## 1. Actors

| Actor | Mô tả |
|---|---|
| Team lead | Cài GitHub App, quản trị workspace; không có quyền xem dữ liệu cá nhân thêm |
| Member | Xem dashboard/finding/contribution map; quản lý consent của mình |
| GitHub App / GitHub API | Nguồn metadata + webhook; không cấp nội dung code |
| LLM provider (tùy chọn) | Chỉ diễn giải facts đã kiểm duyệt; có mock thay thế |

## 2. Use Case Diagram

```mermaid
flowchart LR
  LEAD([Team lead])
  MEM([Member])
  GH([GitHub App / API])
  LLM([LLM provider - optional])
  subgraph COACH[GitHub Project Coach]
    UC1([UC-01 Dang nhap OAuth])
    UC2([UC-02 Cai App va chon repo])
    UC3([UC-03 Dong bo metadata])
    UC4([UC-04 Xem dashboard va finding])
    UC5([UC-05 Xem contribution map])
    UC6([UC-06 Xem bao cao tien do])
    UC7([UC-07 Xem weekly summary])
    UC8([UC-08 Quan ly/rut consent])
    UC9([UC-09 Kiem chung audit])
  end
  MEM --- UC1
  LEAD --- UC1
  LEAD --- UC2
  GH --- UC2
  GH --- UC3
  MEM --- UC4
  MEM --- UC5
  UC5 -. "doi xung cho moi member" .-> MEM
  MEM --- UC6
  MEM --- UC7
  LLM -. "chi nhan facts da loc" .-> UC7
  MEM --- UC8
  LEAD --- UC8
  MEM --- UC9
  LEAD --- UC9
  UC3 --> UC4
```

## 3. Danh sách use case

| ID | Tên | Actor | FR | Trạng thái |
|---|---|---|---|---|
| UC-01 | Đăng nhập GitHub OAuth | Lead, Member | FR-01 | Đã có (S1) |
| UC-02 | Cài GitHub App, chọn repo | Lead | FR-02 | Một phần — code + test offline; live install chưa xác nhận |
| UC-03 | Đồng bộ metadata (backfill + webhook) | Hệ thống / Lead bấm sync | FR-03, FR-04, FR-05 | Đã có (S1) |
| UC-04 | Xem dashboard và finding | Member, Lead | FR-08, FR-09 | Sẽ làm (S2 API, S3 UI) |
| UC-05 | Xem contribution map | Member, Lead | FR-16 | Sẽ làm (S2–S3) |
| UC-06 | Xem báo cáo tiến độ | Member, Lead | FR-24 | Sẽ làm (S2 backend, S3 UI) |
| UC-07 | Xem weekly summary | Member, Lead | FR-10 | Sẽ làm (S3) |
| UC-08 | Quản lý / rút consent | Member | FR-11 | Một phần — PRIVACY.md có; luồng rút consent trên web chưa |
| UC-09 | Kiểm chứng audit & transparency | Lead, Member | FR-19 | Một phần — `/audit/verify` đã có |

## 4. Chi tiết các UC cốt lõi

### UC-02 — Cài GitHub App và chọn repo

- **Precondition:** user đã đăng nhập OAuth (UC-01).
- **Main flow:** lead cài App trên repo → GitHub chuyển về setup URL kèm `installation_id` → hệ thống gọi `GET /user/installations` bằng token của user và **chỉ lưu khi installation thuộc user hiện tại** → tạo/gắn repo vào tenant → hiển thị repo đã cấp quyền.
- **Alternative:** `installation_id` trên URL không thuộc user (bị giả mạo) → từ chối `403`/`400`, không tạo tenant/repo. Chưa có credential GitHub App → endpoint sync trả `503`, **không fallback sang PAT**.
- **Postcondition:** repo có trong workspace, `sync_status = pending`, chưa có dữ liệu nào bịa.

### UC-03 — Đồng bộ metadata

- **Main flow:** backfill 90 ngày (cấu hình `BACKFILL_DAYS`, có cursor resume) qua GitHub client có rate-limit/retry → `strip_payload()` loại field cấm **trước DB và trước log** → normalizer lưu issue/PR/review/commit; object có key `pull_request` không vào bảng issues → webhook xử lý bất đồng bộ, dedupe theo `delivery_id` (PK `processed_deliveries`), trả `202` ngay.
- **Alternative:** sai `X-Hub-Signature-256` → `401`, không xử lý. Cùng delivery gửi 2 lần → chỉ xử lý 1 lần. Rate limit 403/429 → backoff/`Retry-After`. Payload chứa `patch`/`diff`/`body`/`diff_hunk` → các key bị bỏ, tính `body_length`/`has_code_block` và `message_subject` (≤ 200 ký tự) **trước** khi strip.
- **Postcondition:** DB chỉ chứa metadata đã lọc; cursor/`last_synced_at` cập nhật; audit ghi lại thao tác.

### UC-04 — Xem dashboard và finding

- **Precondition:** repo đã sync (UC-03).
- **Main flow:** mở dashboard → thấy 4 KPI (PR chờ review, issue stale, % milestone, review concentration), biểu đồ tiến độ, 3 việc nên làm → chọn finding → xem `rule_id`/`rule_version`, evidence link, confidence và mục "điều gì làm kết luận sai" → acknowledge finding nếu đã xử lý.
- **Alternative:** chưa đủ dữ liệu → empty state "chưa đủ dữ liệu", không số 0 giả; `n` nhỏ → nhãn "tín hiệu yếu".
- **Giới hạn:** finding chỉ cấp team/module; tiêu đề không nêu tên cá nhân (xem ADR-009).

### UC-05 — Contribution map

- **Main flow:** mở map → ma trận người × hoạt động (PR mở, review, issue đóng, commit); hai thành viên bất kỳ thấy **cùng dữ liệu, cùng mức chi tiết**; lead không có chế độ xem riêng.
- **Alternative:** cột commit ẩn khi dữ liệu không đáng tin (default branch/squash/email mismatch); thành viên rút consent → dòng của người đó bị ẩn.
- **Postcondition:** không có điểm tổng, không xếp hạng, không sắp xếp theo tổng hoạt động.

### UC-06 — Báo cáo tiến độ

- **Main flow:** xem issue đóng/mở theo tuần, PR merge theo tuần, % hoàn thành milestone dạng "x/y issue", cảnh báo `scope_change`.
- **Alternative:** repo không dùng milestone → chỉ throughput + ghi rõ; milestone rỗng → ẩn %, không chia cho 0.

### UC-07 — Weekly summary

- **Main flow:** hệ thống tạo facts JSON từ metric/finding → LLM (hoặc mock) diễn giải thành 3–5 gạch đầu dòng, **mọi câu có số phải có citation** được validator kiểm khớp facts → hiển thị kèm nguồn.
- **Alternative:** thiếu facts → refusal, không sinh summary; LLM lỗi → fallback template cố định; số không khớp facts → bản nháp bị chặn.

### UC-08 — Quản lý / rút consent

- **Main flow:** member xem phạm vi consent hiện tại (ingest metadata, hiển thị trong contribution map đối xứng, cờ AI) → rút một phần/toàn bộ → dữ liệu cá nhân bị xoá/ẩn danh trong 24h và ghi audit.
- **Alternative:** thiếu consent cờ AI (c) của bất kỳ thành viên nào → workspace tự tắt cờ AI; dashboard cấp team vẫn hoạt động.

### UC-09 — Kiểm chứng audit

- **Main flow:** mở Transparency/audit/action → `GET /tenants/{slug}/audit/verify` duyệt hash chain; sửa/xoá entry → verify fail; checkpoint neo ngoài DB lệch → fail.
- **Giới hạn:** audit chỉ chứa `actor_hash` pseudonymous, không login/email.
