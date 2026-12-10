# Product Brief — GitHub Project Coach (SE2026-T07)

**Topic:** AI-03 — GitHub Project Coach cho nhóm sinh viên
**Team:** SE2026-T07 — Entropy
**Status:** bản đặc tả trong repo, đồng bộ từ Product Brief workspace v1.2 (2026-12-10). Nội dung kỹ thuật chi tiết nằm ở kế hoạch triển khai; file này trả lời "sản phẩm cần đạt được là gì".
**Related:** [`mvp-acceptance.md`](mvp-acceptance.md) · [`use-cases.md`](use-cases.md) · [`../BUILD-CONTRACT.md`](../BUILD-CONTRACT.md) · [`../../PRIVACY.md`](../../PRIVACY.md) · [`../adr/`](../adr/README.md)

> Nếu có mâu thuẫn với yêu cầu gốc của đề tài, yêu cầu gốc thắng. Invariants kỹ thuật không thể vi phạm nằm ở `docs/BUILD-CONTRACT.md` §2 (I-01…I-14); file này không thay thế chúng.

---

## 1. Yêu cầu gốc của đề (AI-03)

| Trường | Giá trị |
|---|---|
| Bài toán / mục tiêu | Công cụ đọc issue/PR/commit metadata của repo được cho phép và tạo báo cáo tiến độ, rủi ro collaboration, không tự động kết luận điểm |
| MVP bắt buộc | GitHub OAuth/App; dashboard; stale issue/PR detection; contribution map; weekly summary; explainable rules |
| Công nghệ gợi ý | GitHub API; Node/Python; PostgreSQL; optional LLM summary |
| GitHub evidence bắt buộc | API mocks; rule tests; rate-limit handling; audit log; privacy statement |
| Quy mô team | 3–5 sinh viên |

## 2. Định vị một câu

> **GitHub Project Coach giúp nhóm sinh viên nhìn thấy tiến độ, rủi ro cộng tác và mức độ phủ review — kể cả với code do AI viết — mà không biến nhóm thành đối tượng bị giám sát.**

## 3. Bài toán

Nhóm làm đồ án trên GitHub thường không biết PR nào đang "ngâm", issue nào bị bỏ quên, review đang dồn vào một hai người; báo cáo tiến độ dựa trên cảm giác thay vì dữ liệu. Khi dùng AI viết code, code được merge nhưng không ai trong nhóm thật sự hiểu để trả lời vấn đáp. Ngoài ra khó chứng minh công cụ theo dõi không đọc source code.

Sản phẩm đọc **metadata** của repo mà nhóm cấp quyền, tính chỉ số, phát hiện dấu hiệu tắc nghẽn, giải thích bằng dẫn chứng và đề xuất hành động.

## 4. Đối tượng

| Đối tượng | Nhu cầu | Quyền |
|---|---|---|
| Team lead | Cài App, quản trị workspace, xem sức khỏe nhóm | Quản trị: cài App, settings, xoá dữ liệu. **Không thấy thêm dữ liệu cá nhân** |
| Member | Xem việc của mình, cảnh báo chung, contribution map của nhóm | Dashboard, finding, contribution map đối xứng; xoá/rút consent dữ liệu của mình |
| Auditor / giảng viên | Kiểm tra hệ thống không lưu nội dung code | Chỉ xem trang Transparency nếu được cấp link |

Giảng viên **không phải người dùng sản phẩm**: không có dashboard giảng viên, không có điểm, không có bảng xếp hạng.

## 5. Sản phẩm không phải là gì

- Không phải công cụ chấm điểm/xếp hạng thành viên.
- Không phải dashboard giám sát của giảng viên.
- Không phải Kanban, công cụ assign task hay chat nội bộ.
- Không phải công cụ phát hiện code do AI viết để kỷ luật.
- Không lưu diff, patch, blob, file content, nội dung issue/PR/comment. Nội dung văn bản (commit message, body) chỉ được **xử lý tạm thời trong bộ nhớ** để tạo metadata dẫn xuất rồi bỏ ngay — phải nói rõ điểm này trong privacy statement.

## 6. MVP bắt buộc

| # | Năng lực | Kết quả cần đạt | Ghi chú |
|---|---|---|---|
| 1 | GitHub OAuth/App | Đăng nhập, cài App lên repo, lưu installation **sau khi kiểm chứng `installation_id` thuộc user** | Không dùng PAT, không fallback token dài hạn |
| 2 | Ingest metadata | 90 ngày issue/PR/review/commit metadata + webhook cho event mới | Lọc PR khỏi kết quả endpoint issues để không đếm trùng |
| 3 | Chỉ số cấp nhóm | Cycle time, review latency, WIP, stale, review concentration, throughput | Luôn hiển thị `n`; mẫu nhỏ gắn nhãn "tín hiệu yếu" |
| 4 | Báo cáo tiến độ | Issue đóng/mở theo tuần, PR merge theo tuần, % hoàn thành milestone | Repo không dùng milestone thì chỉ báo throughput và ghi rõ |
| 5 | Stale issue/PR detection | Phát hiện issue/PR quá lâu không hoạt động, có evidence link | Xem rule trong plan §8.6 |
| 6 | Contribution map | Ma trận người × loại hoạt động; **đối xứng, không điểm, không xếp hạng** | Cột commit có thể ẩn khi dữ liệu không đáng tin |
| 7 | Explainable rules | Rule YAML có ID, version, severity, evidence, confidence, action | Finding phải có "điều gì sẽ làm kết luận sai" |
| 8 | Dashboard | 4 chỉ số chính + 3 việc nên làm + liên kết finding | p95 ≤ 1,5 s cache hit; ≤ 3 s cold |
| 9 | Weekly summary | 3–5 gạch đầu dòng, mỗi ý có citation | Validator + fallback template khi LLM lỗi |
| 10 | Audit + privacy statement | Audit log hash chain verify được; nêu rõ đọc gì/không đọc gì/lưu bao lâu | Canonical JSON; checkpoint neo ngoài DB |
| 11 | Rate-limit handling | Đọc rate limit, backoff, tôn trọng `Retry-After`, không sập khi 403/429 | Có test offline với fixture 403/429 |

## 7. Báo cáo tiến độ (bắt buộc theo đề)

| Chỉ số | Định nghĩa | Hiển thị |
|---|---|---|
| `issues_closed_per_week` | Số issue đóng trong tuần | Số tuyệt đối + `n`, so 4 tuần gần nhất |
| `issues_opened_per_week` | Số issue mở mới trong tuần | Số tuyệt đối, cạnh số đóng |
| `prs_merged_per_week` | Số PR merge trong tuần | Số tuyệt đối + `n` |
| `milestone_completion` | Issue đóng / tổng issue của milestone | % + "x/y issue"; milestone rỗng thì ẩn |
| `scope_change` | Issue thêm/bớt khỏi milestone trong tuần | Số tuyệt đối; cảnh báo nếu thay đổi lớn |

Dự báo milestone (Monte Carlo, khoảng P50–P80) là **Should**, không thuộc MVP.

## 8. Tính năng khác biệt (Should — ngoài MVP)

| Tính năng | Ý tưởng | Điều kiện/giới hạn |
|---|---|---|
| Review depth | Phát hiện PR lớn bị approve quá nhanh, 0 comment ("review đóng dấu") | Rule chạy độc lập với cờ AI; cờ AI (`pr.ai_signal`) chỉ là chú thích, chỉ bật khi đủ consent của mọi thành viên; mặc định PR ≥ 400 dòng, approve < 5 phút, 0 review comment |
| Readiness map | Ma trận module × thành viên đã viết/review để chuẩn bị vấn đáp | Cần `pr_files`; không có file path thì hạ cấp tính năng, không lấy patch để bù |
| Milestone forecast | Khoảng xác suất hoàn thành milestone (P50–P80) | Monte Carlo trên throughput; < 6 tuần dữ liệu chỉ báo "tín hiệu yếu" |

Cả ba đều là **Should**: MVP vẫn đạt khi chưa có. Chỉ nhận diện AI qua dấu hiệu tự khai (bot agent, tiền tố nhánh, trailer `Co-authored-by`); không phải công cụ phát hiện gian lận.

## 9. Ranh giới đạo đức, riêng tư, consent

- Không finding/score/rank gắn với cá nhân; finding chỉ cấp team/module.
- Không lưu source code, diff, patch, blob, body, `diff_hunk`.
- Consent lưu phiên bản + timestamp + phạm vi; rút consent → xoá/ẩn danh dữ liệu cá nhân trong 24h, dòng trong contribution map bị ẩn. Cờ AI chỉ bật khi **tất cả** thành viên đồng ý.
- Multi-tenant theo `tenant_id`; dữ liệu nhóm này không rò sang nhóm khác.
- AI chỉ diễn giải facts đã kiểm duyệt; không tính số, không xếp hạng finding.

## 10. Tiêu chí đạt

Xem [`mvp-acceptance.md`](mvp-acceptance.md) — mỗi tiêu chí kèm bằng chứng kiểm chứng được. Sản phẩm đạt khi đủ 15 tiêu chí §10 của brief gốc (gồm cả 3 tiêu chí Should được tách bạch riêng).

## 11. Tài liệu liên quan

| Tài liệu | Vai trò |
|---|---|
| `docs/BUILD-CONTRACT.md` | Invariants (I-01…I-14), decision register, acceptance tối thiểu — bản sao đồng bộ, không sửa trực tiếp tại đây |
| `PRIVACY.md` | Chính sách riêng tư của repo |
| `docs/adr/` | Quyết định kiến trúc (ADR-001…008; ADR-009 trong PR này) |
| `docs/02-architecture/` | Kiến trúc, sơ đồ, data model (PR architecture) |
| `docs/traceability.md` | Ma trận FR ↔ module ↔ test ↔ acceptance |

> **Nguyên tắc cuối:** sản phẩm chỉ đọc metadata, không đọc code; không chấm điểm, không xếp hạng; mọi kết luận phải có dẫn chứng và nói rõ khi dữ liệu yếu.
