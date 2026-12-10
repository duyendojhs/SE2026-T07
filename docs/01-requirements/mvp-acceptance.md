# MVP Acceptance — GitHub Project Coach (SE2026-T07)

**Status:** acceptance criteria cho MVP bắt buộc + tách riêng nhóm Should. Giá trị đề không quy định được ghi **TBD**, không tự bịa số.
**Related:** [`product-brief.md`](product-brief.md) · [`use-cases.md`](use-cases.md) · [`../../docs/BUILD-CONTRACT.md`](../BUILD-CONTRACT.md) · [`../traceability.md`](../traceability.md)

## 1. MVP được coi là xong khi

Một build chạy được trong Docker Compose, cài GitHub App thật (hoặc video + mock khi chưa có credential), và thỏa cả 11 năng lực ở §6 của [`product-brief.md`](product-brief.md), với bằng chứng ở bảng §2 dưới đây. Tính năng mock/fixture không thay thế được bằng chứng live-install ở tiêu chí 1.

## 2. Tiêu chí đạt và bằng chứng

| # | Tiêu chí | Bằng chứng kiểm chứng | FR |
|---|---|---|---|
| 1 | Cài App và ingest được repo T07 | App cài thật hoặc video + mock; 90 ngày metadata (cấu hình được) | FR-02, FR-03 |
| 2 | Dashboard trả lời 3 câu ≤ 30 s | 5 người thử, ≥ 4/5 trả lời đúng theo facts — **ngưỡng số đề không quy định: TBD trước sprint S3** | FR-09 |
| 3 | Rule chạy offline, có test | Bộ test rule: khớp → finding, không khớp → không finding, edge case | FR-07, FR-13 |
| 4 | Finding giải thích được | Có `rule_id`, `rule_version`, evidence link, confidence, "điều gì làm kết luận sai" | FR-08 |
| 5 | Contribution map đối xứng | Ma trận người × PR mở/review/issue đóng/commit (cột commit có thể ẩn); không điểm/rank; có consent | FR-16 |
| 6 | Báo cáo tiến độ | Issue đóng/mở theo tuần, PR merge theo tuần, % milestone (ẩn khi milestone rỗng) | FR-24 |
| 7 | Weekly summary có citation | 20 eval case; chạy model thật ít nhất một lần; không đạt ngưỡng thì tắt LLM, chỉ dùng template; có validator + fallback | FR-10, FR-11 |
| 8 | Privacy chứng minh được | Test: không có `patch`, `diff`, `body`, `diff_hunk` trong DB/log | FR-11, FR-13 |
| 9 | Audit verify được | Sửa/xoá entry → verify fail; checkpoint ngoài DB lệch → fail | FR-11, FR-19 |
| 10 | Rate-limit an toàn | Test 403/429, `Retry-After`, không retry 401/404 | FR-12 |
| 11 | API mocks đầy đủ | Fixture cho issue, PR, review, commit, webhook, PR-trong-issues, body, `diff_hunk` | FR-13 |
| 12 | Privacy statement công khai | `PRIVACY.md` + trang `/privacy` + consent/rút consent + mô tả cờ AI | FR-11 |

## 3. Nhóm Should (không chặn MVP)

| # | Tiêu chí | Bằng chứng |
|---|---|---|
| 13 | Review depth | Fixture PR 500 dòng, approve sau 3 phút, 0 comment, **không dấu hiệu AI** → vẫn tạo finding (rule độc lập); thêm trailer AI → finding có chú thích; PR cùng cỡ nhưng 4 comment → không finding |
| 14 | Readiness map | Fixture 3 module × 4 thành viên; module 1 người chạm, 0 review, có PR AI → finding cấp module; map đối xứng, không điểm |
| 15 | Tắt cờ AI | Thiếu consent (c) hoặc workspace tắt cờ → không có `pr.ai_signal`; rule review quá nhanh vẫn chạy không kèm chú thích; metric/contribution map vẫn hoạt động |

## 4. Nguyên tắc hiển thị số liệu (áp cho mọi tiêu chí trên)

- Luôn hiển thị `n` cạnh metric; `n < 5` không báo %, chỉ "tín hiệu yếu"; median CI chỉ dùng khi `n ≥ 6`.
- PR chưa merge bị censored, không tính cycle time = 0.
- Mọi metric có `as_of` và tái lập được với cùng dữ liệu + cùng `as_of`.
- Thiếu dữ liệu → empty state "chưa đủ dữ liệu", không hiển thị số 0 giả.

## 5. Câu hỏi còn mở (TBD, chốt trước sprint tương ứng)

| Câu hỏi | Chốt ở |
|---|---|
| Ngưỡng % trả lời đúng cho kiểm thử dashboard (tiêu chí 2) | Trước S3, cả nhóm thống nhất |
| Ngưỡng faithfulness/citation cho LLM eval (mục tiêu ≥ 0,95 cần xác nhận lại) | Trước S3 |
| Room/label retention job (raw event 30 ngày, aggregate 1 năm) đã có trong contract — job thực thi ở sprint nào | S4a |
| Tên bảng `repositories`/`pr_reviews` trong code vs `repos`/`reviews` trong contract | Giữ code hiện tại, ghi mapping ở data-model |
