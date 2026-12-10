# Data Model — GitHub Project Coach (SE2026-T07)

**Status:** khớp schema thật trong `backend/app/models.py` + migration `3ffc12e866fb_initial_s1_schema` tại thời điểm S1. Bảng chưa có trong code được đánh dấu riêng, không vẽ như đã tồn tại.
**Related:** [`architecture.md`](architecture.md) · [`../../docs/BUILD-CONTRACT.md`](../BUILD-CONTRACT.md) §4 · [`../../PRIVACY.md`](../../PRIVACY.md)

## 1. ERD (schema hiện tại)

```mermaid
erDiagram
  TENANTS ||--o{ INSTALLATIONS : has
  TENANTS ||--o{ REPOSITORIES : owns
  TENANTS ||--o{ MEMBERS : has
  TENANTS ||--o{ ISSUES : has
  TENANTS ||--o{ PULL_REQUESTS : has
  TENANTS ||--o{ FINDINGS : has
  TENANTS ||--o{ AUDIT_LOGS : has
  REPOSITORIES ||--o{ ISSUES : contains
  REPOSITORIES ||--o{ PULL_REQUESTS : contains
  REPOSITORIES ||--o{ COMMITS : contains
  REPOSITORIES ||--o{ RAW_EVENTS : receives
  REPOSITORIES ||--o| SYNC_CURSORS : tracks
  PULL_REQUESTS ||--o{ PR_REVIEWS : reviewed_by
  PULL_REQUESTS ||--o{ COMMITS : merged_commits
  PULL_REQUESTS ||--o{ FINDINGS : flagged
  AUDIT_LOGS ||--o{ AUDIT_CHECKPOINTS : checkpointed_by
  TENANTS {
    uuid id PK
    string slug UK
    string name
    string timezone
    datetime deleted_at
  }
  INSTALLATIONS {
    uuid id PK
    uuid tenant_id FK
    int installation_id
    string account_login
    bool suspended
  }
  REPOSITORIES {
    uuid id PK
    uuid tenant_id FK
    uuid installation_id FK
    int github_id
    string full_name
    string default_branch
    string sync_status
    datetime last_synced_at
  }
  MEMBERS {
    uuid id PK
    uuid tenant_id FK
    int github_id
    string login
    string role
    bool active
  }
  ISSUES {
    uuid id PK
    uuid tenant_id FK
    uuid repo_id FK
    int github_id
    int number
    string title
    string state
    string author_login
    json assignee_logins
    json labels
    bool is_stale
  }
  PULL_REQUESTS {
    uuid id PK
    uuid tenant_id FK
    uuid repo_id FK
    int github_id
    int number
    string state
    bool is_draft
    int additions
    int deletions
    int changed_files
    datetime merged_at
  }
  PR_REVIEWS {
    uuid id PK
    uuid tenant_id FK
    uuid pr_id FK
    string reviewer_login
    string state
  }
  COMMENTS {
    uuid id PK
    uuid tenant_id FK
    uuid repo_id FK
    string parent_type
    int parent_id
    int body_length
    bool has_code_block
  }
  COMMITS {
    uuid id PK
    uuid tenant_id FK
    uuid repo_id FK
    string sha
    string message_subject
    uuid pr_id FK
  }
  FINDINGS {
    uuid id PK
    uuid tenant_id FK
    uuid repo_id FK
    string rule_id
    int rule_version
    string severity
    string confidence
    float priority_score
    string status
    json evidence_json
    json metrics_json
    string dedupe_key UK
  }
  AUDIT_LOGS {
    uuid id PK
    uuid tenant_id FK
    string actor_hash
    string action
    string prev_hash
    string entry_hash UK
  }
  AUDIT_CHECKPOINTS {
    uuid id PK
    uuid tenant_id FK
    uuid upto_entry_id FK
    string hash
  }
```

Bảng phụ không vẽ quan hệ ở trên: `raw_events` (payload đã lọc + `payload_hash`), `sync_cursors` (cursor/ETag resume backfill), `processed_deliveries` (PK `delivery_id`, dedupe webhook), `metrics_daily`, `agreements`, `interventions`, `pulse_responses`, `summaries`.

## 2. Mapping tên bảng

| Contract/guide | Code (`__tablename__`) | Ghi chú |
|---|---|---|
| `repos` | `repositories` | Giữ code hiện tại |
| `reviews` | `pr_reviews` | Giữ code hiện tại |

## 3. Field được lưu / cấm lưu

**Cấm lưu tuyệt đối:** `patch`, `diff`, `blob`, `file_content`, `raw_content`, `body`, `body_html`, `body_text`, `comment_body`, `commit_body`, `diff_hunk`, toàn bộ `commit.message` trong cột lưu trữ, `respondent_key` trong API response.

**Chỉ xử lý tạm thời rồi bỏ:** commit message (chỉ giữ `message_subject` ≤ 200 ký tự và boolean `commit.ai_coauthored` khi có trailer), body của issue/PR/comment (chỉ giữ `body_length`, `has_code_block`). `strip_payload()` chạy trước DB và trước log; hai giá trị dẫn xuất được tính **trước** khi strip.

| Nhóm | Lưu | Không lưu |
|---|---|---|
| Issue | ID, number, title, state, author, assignees, labels, timestamps | `body` |
| Pull request | ID, number, title, state, size (`additions`/`deletions`/`changed_files`), base/head SHA, draft/merged timestamps | `body`, `patch`, `diff` |
| Review | State, reviewer, submitted_at | Nội dung review, `diff_hunk` |
| Comment | `body_length`, `has_code_block`, parent ref | Nội dung comment |
| Commit | SHA, timestamp, `message_subject`, `ai_coauthored` | Body/trailer/diff |
| Finding | `rule_id`, `rule_version`, `severity`, `confidence`, `priority_score`, `evidence_json`, `metrics_json`, `dedupe_key` | Login/email người bị nêu; finding cấp cá nhân |
| Audit | `actor_hash` pseudonymous, action, resource, hash chain | Login/email trong audit |

## 4. Tenant isolation

- Mọi bảng nghiệp vụ có `tenant_id` (trừ bảng global như `processed_deliveries` dùng làm PK dedupe toàn cục theo delivery).
- `tenant_id` resolve từ session + URL; không tin giá trị client gửi.
- Test bắt buộc: hai tenant không thấy dữ liệu của nhau. **Trạng thái hiện tại: mới có test phía repo list (Một phần, NFR-12)** — mở rộng test cho issue/PR/review/finding/audit ở S2.

## 5. Retention

| Dữ liệu | Thời hạn |
|---|---|
| Raw event | 30 ngày |
| Issue/PR/review/commit metadata | 1 năm |
| Metric, finding, summary | 1 năm |
| Audit log | 1 năm, archive + checkpoint neo ngoài DB; không xoá lẻ entry |
| Pulse response | 90 ngày, chỉ aggregate khi `n ≥ 3` |
| Dữ liệu cá nhân khi có yêu cầu | Xoá/ẩn danh trong 24h, ghi audit |

## 6. Chưa có trong schema (không vẽ như đã có)

| Bảng/cột | Khi nào thêm |
|---|---|
| `pr_files` (path/additions/deletions từng file trong PR) | S3, chỉ khi làm readiness map (FR-26) |
| `findings.deleted_at` (soft delete) | S4a cùng retention |
| Cột cờ AI `commit.ai_coauthored`, `pr.ai_signal` + `pr.ai_signal_reason` | Khi chốt consent (c) qua ADR-013; hiện chưa có cột |
