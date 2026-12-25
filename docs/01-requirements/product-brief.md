# SE2026-T07 — GitHub Project Coach

## Hồ sơ sản phẩm

| | |
|---|---|
| **Mã đề tài** | AI-03 — GitHub Project Coach cho nhóm sinh viên |
| **Nhóm** | SE2026-T07 — Entropy |
| **Phiên bản** | 1.2 — 2026-12-10 |
| **Loại tài liệu** | Hồ sơ sản phẩm: yêu cầu gốc, tính năng, hạ tầng, dữ liệu, AI, đầu ra, tiêu chí đạt |
| **Bản kế hoạch chi tiết** | `docs/02-topics/SE2026_T07-Entropy.md` |
| **Nguồn sự thật kỹ thuật** | `docs/04-implementation/SE2026_T07_Implementation-Guide.md` v2.0 |
| **Bản contract chuẩn** | `docs/SE2026_T07_BUILD-CONTRACT.md` (bản trong workspace). Bản `docs/BUILD-CONTRACT.md` trong repo là bản sao đồng bộ, không sửa trực tiếp |
| **Chính sách riêng tư** | `projects/own/SE2026-T07/PRIVACY.md` |

> **Cách đọc.** Tài liệu này mô tả **sản phẩm cần đạt được**, không mô tả tiến độ làm việc. Mọi nhãn sprint, trạng thái code và nhật ký sửa đổi nằm ở bản kế hoạch chi tiết. Nếu có mâu thuẫn với yêu cầu gốc của giảng viên, yêu cầu gốc thắng.

---

## 1. Yêu cầu gốc (nguyên văn từ file Excel của giảng viên)

**Nguồn:** `SE2026_Topic-List-and-Teams.xlsx` → sheet **Danh sách đề tài**, dòng 19 (cột A–N).
**Đối chiếu phân bổ nhóm:** sheet **Nhóm đã phê duyệt**, dòng 28–31, cập nhật 12/10/2026.

| Trường | Giá trị nguyên văn |
|---|---|
| **STT** | 14 |
| **Mã đề tài** | AI-03 |
| **Lĩnh vực** | AI |
| **Tên đề tài** | GitHub Project Coach cho nhóm sinh viên |
| **Bài toán / mục tiêu** | Công cụ đọc issue/PR/commit metadata của repo được cho phép và tạo báo cáo tiến độ, rủi ro collaboration, không tự động kết luận điểm. |
| **MVP bắt buộc** | GitHub OAuth/App; dashboard; stale issue/PR detection; contribution map; weekly summary; explainable rules. |
| **Công nghệ gợi ý** | GitHub API; Node/Python; PostgreSQL; optional LLM summary |
| **Độ khó** | Nâng cao |
| **Tối đa nhóm** | 1 |
| **Quy mô team** | 3–5 sinh viên |
| **GitHub evidence bắt buộc** | API mocks; rule tests; rate-limit handling; audit log; privacy statement. |
| **Nhóm đã xác nhận** | 1 |
| **Số chỗ còn lại** | 0 |
| **Trạng thái** | Closed |

**Phân bổ nhóm:**

| Mã SV | Họ và tên | Team ID | Tên nhóm | Vai trò | Mã đề tài | Kết quả phân bổ |
|---|---|---|---|---|---|---|
| 23001819 | Hoàng Khánh An | SE2026-T07 | Entropy | Thành viên | AI-03 | Nguyện vọng 1 |
| 23001829 | Trương Thế Anh | SE2026-T07 | Entropy | Thành viên | AI-03 | Nguyện vọng 1 |
| 23001851 | Bàn Khánh Duy | SE2026-T07 | Entropy | Thành viên | AI-03 | Nguyện vọng 1 |
| 23001857 | Đỗ Minh Duyên | SE2026-T07 | Entropy | Nhóm trưởng | AI-03 | Nguyện vọng 1 |

> **Ghi chú hành chính (đã xác nhận với giảng viên — 2026-12-26):** cột **GitHub repository** trong sheet gốc ghi `https://github.com/duyendojhs/SE2026-15-1`; repo gốc đã được đổi tên sang `https://github.com/duyendojhs/SE2026-T07` (GitHub tự động redirect vĩnh viễn từ `SE2026-15-1` sang `SE2026-T07`) và đã được xác nhận với giảng viên làm repo nộp bài chính thức.

---

## 2. Sản phẩm là gì, dành cho ai

### 2.1 Bài toán

Nhóm sinh viên làm đồ án bằng GitHub thường:

- Không biết PR nào đang bị ngâm, issue nào bị bỏ quên.
- Không thấy việc review đang dồn vào một hai người.
- Không có báo cáo tiến độ dựa trên dữ liệu, chỉ dựa vào cảm giác.
- Khi dùng AI viết code, code được merge nhưng không ai trong nhóm thật sự hiểu để trả lời vấn đáp.
- Không có bằng chứng rằng công cụ theo dõi không đọc source code.

Sản phẩm đọc **metadata** của repo GitHub mà nhóm cấp quyền, tính chỉ số, phát hiện dấu hiệu tắc nghẽn, giải thích bằng dẫn chứng và đề xuất hành động. Sản phẩm **không đọc source code**; nội dung văn bản như commit message hay body chỉ được **xử lý tạm thời** để tạo metadata dẫn xuất, không lưu. Sản phẩm **không chấm điểm**, **không xếp hạng thành viên**.

### 2.2 Định vị một câu

> **GitHub Project Coach giúp nhóm sinh viên nhìn thấy tiến độ, rủi ro cộng tác và mức độ phủ review — kể cả với code do AI viết — mà không biến nhóm thành đối tượng bị giám sát.**

### 2.3 Đối tượng

| Đối tượng | Nhu cầu | Quyền |
|---|---|---|
| **Team lead** | Cài App, quản trị workspace, xem sức khỏe nhóm | Quản trị: cài App, settings, xoá dữ liệu. **Không thấy thêm dữ liệu cá nhân nào so với member** |
| **Member** | Xem việc của mình, cảnh báo chung, contribution map của nhóm | Xem dashboard, finding, contribution map đối xứng; xoá/rút consent dữ liệu của mình |
| **Auditor / giảng viên** (không phải người dùng thường) | Kiểm tra hệ thống không lưu nội dung code | Chỉ xem trang Transparency nếu được cấp link |

Giảng viên **không phải người dùng sản phẩm**. Sản phẩm không có dashboard giảng viên, không có điểm, không có bảng xếp hạng.

### 2.4 Sản phẩm không phải là gì

- Không phải công cụ chấm điểm hoặc đánh giá thành viên.
- Không phải dashboard giám sát của giảng viên.
- Không phải Kanban, công cụ assign task hay chat nội bộ.
- Không phải công cụ phát hiện code do AI viết để kỷ luật.
- Không lưu diff, patch, blob, file content, nội dung issue/PR/comment; nội dung văn bản chỉ được xử lý tạm thời để tạo metadata dẫn xuất.

---

## 3. Kết quả cần đạt được

### 3.1 MVP bắt buộc

| # | Năng lực | Kết quả cần đạt | Giới hạn / ghi chú |
|---|---|---|---|
| 1 | **GitHub OAuth/App** | Người dùng đăng nhập, cài App lên repo, hệ thống lưu installation **sau khi kiểm chứng `installation_id` thuộc user** | Không dùng PAT; không fallback token dài hạn |
| 2 | **Ingest metadata** | Lấy 90 ngày issue/PR/review/commit metadata + nhận sự kiện mới qua webhook | Không lưu file content, patch, diff, body; body/commit message chỉ xử lý tạm thời để tạo metadata |
| 3 | **Chỉ số cấp nhóm** | Cycle time, review latency, WIP, stale, review concentration, throughput | Luôn hiển thị `n`; mẫu nhỏ gắn nhãn "tín hiệu yếu" |
| 4 | **Báo cáo tiến độ** | Issue đóng/mở theo tuần, PR merge theo tuần, % hoàn thành milestone | Nếu repo không dùng milestone: chỉ báo throughput và ghi rõ. Dự báo milestone là **Should**, không thuộc MVP |
| 5 | **Stale issue/PR detection** | Phát hiện issue/PR quá lâu không hoạt động, có evidence link | Phải lọc PR khỏi kết quả endpoint issues để không đếm trùng |
| 6 | **Contribution map** | Ma trận người × loại hoạt động: PR mở, review, issue đóng, commit (cột commit có thể ẩn) | Đối xứng cho mọi thành viên; không điểm, không xếp hạng, không gộp chỉ số |
| 7 | **Explainable rules** | Rule YAML có ID, version, severity, evidence, confidence, action | Mỗi finding có "điều gì sẽ làm kết luận sai" |
| 8 | **Dashboard** | 4 chỉ số chính: PR chờ review, issue stale, % hoàn thành milestone, review concentration; cộng 3 việc nên làm + liên kết finding | p95 ≤ 1,5 s khi cache hit; ≤ 3 s khi cold |
| 9 | **Weekly summary** | 3–5 gạch đầu dòng, mỗi ý có citation; không có số do LLM tự bịa | Có validator; có fallback template khi LLM lỗi |
| 10 | **Audit + privacy statement** | Audit log hash chain verify được; trang privacy nêu rõ đọc gì, không đọc gì, lưu bao lâu, cờ AI là gì | Canonical JSON; checkpoint neo ngoài DB |
| 11 | **Rate-limit handling** | Đọc rate limit, backoff, tôn trọng `Retry-After`, không làm sập khi 403/429 | Có test offline với fixture 403/429 |

### 3.2 Báo cáo tiến độ — phần bắt buộc theo đề

Đề ghi rõ "tạo báo cáo tiến độ". Các chỉ số dòng chảy (cycle time, WIP) **không trả lời** câu "nhóm đã xong bao nhiêu phần việc". Vì vậy sản phẩm phải có thêm:

| Chỉ số | Định nghĩa | Cách hiển thị |
|---|---|---|
| `issues_closed_per_week` | Số issue đóng trong tuần | Số tuyệt đối + `n`; so sánh 4 tuần gần nhất |
| `issues_opened_per_week` | Số issue mở mới trong tuần | Số tuyệt đối; hiển thị cạnh số đóng |
| `prs_merged_per_week` | Số PR merge trong tuần | Số tuyệt đối + `n` |
| `milestone_completion` | Số issue đóng / tổng issue của milestone | % + "x/y issue"; nếu milestone rỗng thì ẩn |
| `milestone_forecast` (**Should**) | Dự báo khả năng xong milestone (ngoài MVP) | Khoảng phân vị P50–P80, không một con số duy nhất |
| `scope_change` | Issue thêm/bớt khỏi milestone trong tuần | Số tuyệt đối; cảnh báo nếu thay đổi lớn |

**Cách tính dự báo milestone (Should, ngoài MVP):** Monte Carlo trên throughput issue đóng mỗi tuần, chạy 1.000 lần, trả về khoảng P50–P80 và xác suất xong trước hạn. Với ít hơn 6 tuần dữ liệu, chỉ hiển thị "tín hiệu yếu", không hứa một ngày cụ thể. Phần **bắt buộc** của báo cáo tiến độ chỉ gồm các chỉ số đếm ở trên.

### 3.3 Điểm khác biệt của sản phẩm

Ba tính năng dưới đây không phải "phát minh thuật toán mới", nhưng tạo khác biệt so với GitHub Insights, actions/stale, Swarmia hay RepoSense ở **đối tượng, cách giải thích và giới hạn đạo đức**.

**Mức ưu tiên:** A, B và C đều là **Should**, không thuộc MVP bắt buộc. MVP của đề vẫn đạt nếu chưa có A/B/C. Lý do B là Should: B phụ thuộc việc GitHub trả file path mà không kèm patch. C là Should vì báo cáo tiến độ bắt buộc chỉ cần các chỉ số đếm; dự báo chỉ là phần thêm. Cờ AI của A chỉ bật khi tất cả thành viên đồng ý (c). Đây là các đề xuất định vị; nếu nhóm chốt làm thì phải cập nhật bản kế hoạch chi tiết và acceptance tương ứng.

#### A. Review depth — phát hiện review "đóng dấu cho qua"

**Vấn đề:** khi PR ngày càng lớn và có AI hỗ trợ, review dễ thành thủ tục: approve nhanh, ít comment, không ai thật sự đọc.

**Tín hiệu (toàn bộ là metadata):**

- Kích thước PR: `additions + deletions`, `changed_files`.
- Thời gian từ mở PR đến approve đầu tiên.
- Số comment review / số review submission. Dùng các trường đếm sẵn trong `GET /pulls/{n}`: `review_comments`, `comments`, `changed_files`; **không cần bật** `/pulls/{n}/comments`, nên không phải đọc nội dung comment.
- Dấu hiệu **tự khai** của công cụ AI: tác giả là bot agent, tiền tố tên nhánh (`copilot/`, `claude/`…), trailer `Co-authored-by` trong commit message. Ở **cấp commit** chỉ lưu boolean `commit.ai_coauthored` (đúng nếu commit đó có trailer). Ở **cấp PR** lưu `pr.ai_signal` (boolean) kèm `pr.ai_signal_reason` (`bot` / `branch_prefix` / `trailer`). Không lưu trailer hay nội dung commit.
- Không đọc code; không dùng mô hình đoán code do AI viết.

**Quy tắc bot:**

- Metric theo người và contribution map: **loại tài khoản bot** (`type == "Bot"`, login kết thúc `[bot]`).
- Review depth: **giữ PR do bot agent mở** và gắn cờ AI; bot không được tính vào metric cá nhân hay contribution map.

**Đầu ra:** finding cấp team. Rule "review quá nhanh" **chạy độc lập với cờ AI**: bất kỳ PR lớn nào được approve quá nhanh và không có comment đều bị báo. Cờ AI chỉ là **chú thích thêm** trên finding. Ví dụ: "3/5 PR trên 400 dòng được approve trong dưới 5 phút, 0 comment review; trong đó 2 PR có dấu hiệu AI hỗ trợ." Gợi ý: tách PR nhỏ hơn, review theo cặp, hoặc thêm checklist cho PR rủi ro cao.

**Giới hạn phải ghi trên UI:**

- Chỉ nhận ra AI qua dấu hiệu tự khai. Ai tắt trailer hoặc copy code từ chatbot thì hệ thống **không thấy**.
- Đây **không phải** công cụ phát hiện gian lận AI, không dùng để kỷ luật hay chấm điểm.
- Ngưỡng mặc định: PR **≥ 400 dòng** và approve trong **< 5 phút**, **0 comment review**. Ngưỡng có thể cấu hình; luôn gắn nhãn "tín hiệu tham khảo", không phải kết luận.
- Workspace có thể **tắt cờ AI**; khi tắt, rule review quá nhanh **vẫn chạy**, chỉ không có chú thích AI. Muốn tắt hẳn finding Review depth phải tắt riêng rule đó.

#### B. Bản đồ sẵn sàng vấn đáp

**Vấn đề:** code được merge nhưng không ai trong nhóm hiểu để trả lời vấn đáp, đặc biệt với phần do AI viết.

**Cách làm:** ma trận module × thành viên, đánh dấu ai đã từng **viết** hoặc **review** module đó, dựa trên file path lấy từ metadata (GraphQL chỉ lấy `path`, `additions`, `deletions`; không lấy `patch`). Hiển thị **đối xứng** cho mọi thành viên, không có điểm, không xếp hạng.

**Đầu ra:** finding cấp team, ví dụ: "Module `audit/` mới chỉ 1 người từng chạm; 2 PR có dấu hiệu AI hỗ trợ ở module này chưa có ai review kỹ." Gợi ý: ghép cặp review để lấp chỗ trống trước buổi vấn đáp.

**Giới hạn:**

- Nếu GitHub không trả file path mà không kèm patch, tính năng này bị bỏ hoặc hạ xuống cấp "module chưa xác định".
- Không dùng để kết luận "người này không biết gì"; chỉ là bản đồ phủ review.

#### C. Dự báo milestone

**Vấn đề:** nhóm không biết có kịp xong milestone hay không.

**Cách làm:** Monte Carlo trên throughput issue đóng; đầu ra là khoảng xác suất, không phải một ngày cam kết.

**Giới hạn:** dữ liệu nhỏ cho khoảng rất rộng; phải hiển thị `n` và "tín hiệu yếu"; không dùng để đánh giá cá nhân.

### 3.4 Mở rộng không bắt buộc

Các phần sau **không** nằm trong MVP bắt buộc của đề. Chỉ làm nếu còn thời gian và không ảnh hưởng MVP.

| Mở rộng | Giá trị | Điều kiện |
|---|---|---|
| Working agreement | Nhóm tự đặt cam kết (review SLA, WIP limit) | Có dashboard ổn định |
| Intervention ledger | Ghi hành động và đo lại hiệu quả | Có đủ dữ liệu trước/sau |
| Pulse survey 3 câu/tuần | Đo cảm nhận của nhóm | Aggregate `n ≥ 3`; consent riêng |
| Collaboration graph | Ai review ai, module nào rủi ro | Có file path; ẩn centrality khi N < 6 |
| Simulator | "Nếu review trong 24h thì sao" | Có dữ liệu lịch sử đủ |
| Benchmark 60 team synthetic | Đo precision/recall của rule | Có ground truth do người thiết kế |
| Export Markdown/PDF | Chia sẻ báo cáo | Không xuất dữ liệu cá nhân thô |
| Repo Replay | Xem lại timeline | Không đọc code |
| Q&A trên facts | Hỏi đáp có citation | LLM chỉ gọi hàm cho sẵn |

---

## 4. Hạ tầng

### 4.1 Sơ đồ tổng thể

```
Người dùng (team lead / member)
        │
        ▼
┌──────────────────────────────┐
│ Frontend: Next.js            │
│ dashboard, findings, map     │
└──────────────┬───────────────┘
               │ REST
               ▼
┌──────────────────────────────┐
│ Backend: FastAPI (Python)    │
│ api / auth / ingestion       │
│ metrics / contributions      │
│ rules / ai / audit           │
└───────┬──────────────┬───────┘
        │              │
        ▼              ▼
┌──────────────┐  ┌──────────────┐
│ PostgreSQL   │  │ Redis + ARQ  │
│ metadata,    │  │ queue, cache │
│ findings,    │  └──────────────┘
│ audit        │
└──────────────┘
        ▲
        │ GitHub App: REST/GraphQL + webhook
        │ LLM API (tuỳ chọn, có mock)
```

### 4.2 Thành phần

| Thành phần | Công nghệ | Trách nhiệm |
|---|---|---|
| **Frontend** | Next.js | Dashboard, findings, contribution map, readiness map, weekly summary, transparency |
| **Backend** | FastAPI, Python | REST API, xử lý nghiệp vụ, rule engine, tính metric |
| **Database** | PostgreSQL 16 | Lưu metadata đã lọc, metric, finding, audit, consent |
| **Queue/cache** | Redis + ARQ | Xử lý webhook bất đồng bộ, cache dashboard |
| **GitHub** | GitHub App, REST/GraphQL, webhook | Nguồn metadata; quyền tối thiểu; không PAT |
| **LLM** | API bên ngoài hoặc mock | Chỉ diễn giải facts; không tính số |
| **Deploy** | Docker Compose (demo), Fly.io/Render (public) | Chạy demo và public |
| **CI** | GitHub Actions | Test, lint, build, privacy scan |

### 4.3 Nguyên tắc hạ tầng

- **Một khối backend** (modular monolith), không microservices.
- **Multi-tenant** theo `tenant_id`; mỗi nhóm một workspace.
- **Không lưu source code**; PostgreSQL chỉ chứa metadata đã lọc.
- Redis **không phải** nơi lưu chính; chỉ queue/cache.
- LLM **không bắt buộc**; sản phẩm vẫn chạy đủ với mock/template.
- Audit checkpoint **neo ngoài DB** để chống sửa toàn bộ chuỗi.

---

## 5. Sản phẩm có lưu dữ liệu không

### 5.1 Có, lưu trong PostgreSQL

Mỗi bản ghi nghiệp vụ đều có `tenant_id`. Dữ liệu được lưu:

| Nhóm dữ liệu | Lưu gì | Không lưu |
|---|---|---|
| Repo / installation | ID, tên repo, trạng thái sync | Token dài hạn, PAT |
| Issue | ID, number, title, state, assignee, label, timestamp | `body`, nội dung issue |
| Pull request | ID, number, title, state, size, base/head sha, timestamp | `body`, `patch`, `diff` |
| Review | Review state, timestamp, author | Nội dung review, `diff_hunk` |
| Comment | `body_length`, `has_code_block` | Nội dung comment |
| Commit | SHA, timestamp, `message_subject` (dòng đầu), `ai_coauthored` (boolean: commit có trailer `Co-authored-by`) | Toàn bộ commit message, nội dung trailer, diff |
| Pull request — cờ AI | `ai_signal` (boolean), `ai_signal_reason` (`bot` / `branch_prefix` / `trailer`) | Không lưu nội dung để suy đoán AI |
| File path (nếu có) | `path`, `additions`, `deletions` | Nội dung file, `patch` |
| Metric / finding | Chỉ số, evidence, rule, confidence, priority | Dữ liệu cá nhân thô |
| Audit | Hash chain, `actor_hash` pseudonymous | Login/email trong audit |
| Consent | Phiên bản, timestamp, phạm vi | Không lưu văn bản consent chứa dữ liệu thừa |

### 5.2 Danh sách cấm lưu

`patch`, `diff`, `blob`, `file_content`, `raw_content`, `body`, `body_html`, `body_text`, `comment_body`, `commit_body`, `diff_hunk`, `commit.message` (trong cột lưu trữ), `respondent_key` (trong API response).

**Cơ chế:** `strip_payload()` chạy trước DB và trước log. Commit message, issue/PR/comment body được đọc **tạm thời trong bộ nhớ** để tạo metadata dẫn xuất (`message_subject`, `body_length`, `has_code_block`, `commit.ai_coauthored`, `pr.ai_signal`) rồi bỏ ngay. Đây là điểm phải nói rõ trong privacy statement: hệ thống **không lưu**, nhưng có **xử lý tạm thời** để tạo metadata. Cả hai trường AI chỉ là boolean (và một enum lý do), không lưu trailer hay nội dung commit.

### 5.3 Thời hạn lưu

| Dữ liệu | Thời hạn |
|---|---|
| Raw event | 30 ngày |
| Issue/PR/review/commit metadata | 1 năm |
| Metric, finding, summary | 1 năm |
| Audit log | 1 năm, archive + checkpoint; không xoá lẻ |
| Pulse response | 90 ngày, chỉ aggregate |
| Dữ liệu cá nhân khi có yêu cầu | Xoá/ẩn danh trong 24h; ghi audit |

### 5.4 Cô lập dữ liệu

- Mọi query đi qua repository layer có `tenant_id` bắt buộc.
- Tenant resolve từ session + URL; không tin `tenant_id` do client gửi.
- Test bắt buộc: hai tenant, hai repo, hai finding; tenant A không thấy dữ liệu B.

---

## 6. Sản phẩm có cần dữ liệu để train/test không

### 6.1 Train: không

Sản phẩm **không train** và **không fine-tune** mô hình nào.

- Rule engine là if-then viết bằng YAML.
- Graph dùng thuật toán đồ thị cổ điển.
- Simulator là mô phỏng sự kiện rời rạc, không phải ML.
- LLM chỉ gọi API có sẵn, không cập nhật trọng số.

### 6.2 Test: có, cần các bộ dữ liệu sau

| Loại dữ liệu | Mục đích | Quy mô tối thiểu | Ai thiết kế |
|---|---|---|---|
| Fixture JSON giả lập GitHub | Test offline, không gọi mạng | Mỗi endpoint/edge case một file | Nhóm |
| Fixture privacy | Chứng minh `patch`/`body`/`diff_hunk` bị strip | Có `patch`, `body`, `diff_hunk`, PR-in-issues | Nhóm |
| Synthetic teams (mở rộng) | Đo precision/recall của rule | 60 team, có ground truth | Nhóm thiết kế nhãn, không để AI tự đặt |
| LLM eval cases | Kiểm tra summary có citation, refusal, không bịa số | 20 case | Nhóm |
| Dữ liệu repo T07 (mở rộng) | Field study, kiểm chứng trên dữ liệu thật | Toàn bộ lịch sử repo | Nhóm |

> **Lưu ý:** synthetic data dùng để **test**, không dùng để train. Ground truth của synthetic phải do người thiết kế; nếu để AI tự sinh cả dữ liệu và nhãn, precision/recall đo được không có giá trị.

---

## 7. AI tham gia vào sản phẩm khi hoạt động không

### 7.1 Có, nhưng chỉ ở một module hẹp

AI **không** tham gia tính metric, phát hiện rule, xếp hạng finding, vẽ graph hay mô phỏng. AI chỉ làm lớp diễn giải ngôn ngữ.

| AI làm | AI không làm |
|---|---|
| Viết weekly summary từ facts JSON | Tự tính số, tự lấy dữ liệu GitHub |
| Giải thích finding bằng ngôn ngữ tự nhiên | Đánh giá con người, chấm điểm |
| Đề xuất hành động từ danh sách finding | Tự tạo/xoá issue trên GitHub |
| Dịch/format báo cáo | Đọc code, diff, comment body chưa lọc |
| Q&A trên facts (mở rộng) | Trả lời khi thiếu dữ liệu |

### 7.2 Module AI và kiểm soát

| Thành phần | Vai trò |
|---|---|
| `ai/prompt.py` | Dựng prompt từ facts đã kiểm duyệt |
| `ai/grounding.py` | Kiểm tra mọi số trong output khớp facts |
| `ai/citation.py` | Kiểm tra citation cho từng câu có số |
| `ai/validator.py` | Chặn tên cá nhân, từ miệt thị, số không có nguồn |
| `ai/mock.py` | LLM giả lập cho test offline |
| `ai/fallback.py` | Template cố định khi LLM lỗi |

**Guardrail:**

- Không có facts → không sinh summary; trả `refusals`.
- Mọi câu có số phải có citation.
- Không nhắc tên cá nhân trong ngữ cảnh tiêu cực.
- Không suy ra cảm xúc/burnout.
- Title/issue text là dữ liệu không tin cậy; wrap trong delimiter, truncate 200 ký tự.
- Max token + cost cap; timeout 20 s.
- LLM lỗi → fallback template, sản phẩm vẫn chạy.

### 7.3 Có cần train không

Không. Không có model nội bộ, không có fine-tune, không có embedding huấn luyện. Nếu dùng LLM API, chỉ gửi facts đã lọc, không gửi code.

### 7.4 Danh sách module backend

`api`, `auth`, `github`, `ingestion`, `metrics`, `contributions`, `rules`, `graph`, `coaching`, `pulse`, `simulation`, `ai`, `audit`, `exports`.

Trong đó `contributions` là module bắt buộc của MVP; `graph`, `coaching`, `pulse`, `simulation`, `exports` là mở rộng.

---

## 8. Đầu ra người dùng nhận được

| Đầu ra | Nội dung | Ai thấy |
|---|---|---|
| **Dashboard** | 4 chỉ số chính: PR chờ review, issue stale, % milestone, review concentration; 3 việc nên làm; tiến độ milestone | Mọi thành viên |
| **Finding** | Mức độ, độ tin cậy, evidence link, rule, "điều gì làm kết luận sai" | Mọi thành viên |
| **Contribution map** | Ma trận người × hoạt động: PR mở, review, issue đóng, commit | Mọi thành viên, cùng mức chi tiết |
| **Báo cáo tiến độ** | Issue đóng/mở, PR merge, % milestone; dự báo milestone là **Should** | Mọi thành viên |
| **Readiness map** | Module × thành viên đã viết/review; chỗ trống trước vấn đáp | Mọi thành viên |
| **Weekly summary** | 3–5 gạch đầu dòng có citation | Mọi thành viên |
| **Transparency** | Hệ thống đọc gì, không đọc gì, audit verify | Mọi thành viên; auditor nếu có link |
| **Export** (mở rộng) | Markdown/PDF có citation | Mọi thành viên |

### 8.1 Contribution map — chốt 4 cột

| Cột | Nguồn | Ghi chú |
|---|---|---|
| PR mở | PR do người đó tạo | Số tuyệt đối |
| Review | Review submission của người đó | Không tính comment body |
| Issue đóng | Issue do người đó đóng | Số tuyệt đối |
| Commit | Commit trên nhánh default | **Có thể ẩn cột** nếu dữ liệu không đáng tin |

**Giới hạn của cột commit (phải ghi trên UI):**

- Chỉ tính commit trên **nhánh mặc định**; commit trên nhánh feature chưa merge không được đếm.
- Squash merge làm mất phân bố commit; số commit không phản ánh khối lượng thật.
- Commit có email không khớp tài khoản GitHub sẽ không gán được cho người nào.

Nếu một trong ba vấn đề trên ảnh hưởng lớn, UI **ẩn cột commit** và hiển thị 3 cột còn lại. Không được dùng cột commit để xếp hạng.

### 8.2 Nguyên tắc hiển thị contribution map

- **Đối xứng:** mọi thành viên thấy cùng dữ liệu, cùng mức chi tiết.
- **Không điểm, không xếp hạng, không gộp chỉ số.**
- Không sắp xếp theo tổng hoạt động.
- Không có chế độ riêng để team lead xem số liệu của người khác.
- Finding vẫn chỉ ở cấp team/module; contribution map là dữ liệu mô tả, không phải finding.

---

## 9. Ranh giới đạo đức, riêng tư và consent

### 9.1 Bất biến

- Không finding/score/rank gắn với cá nhân.
- Không dashboard giảng viên, không chấm điểm, không xếp hạng.
- Không lưu source code, diff, patch, blob, body, `diff_hunk`; body/commit message chỉ xử lý tạm thời để tạo metadata, không ghi DB/log.
- Không dùng pulse để suy ra ai không hài lòng.
- Không tự gửi tin nhắn, tự mở issue, tự assign.
- Multi-tenant; dữ liệu nhóm này không rò sang nhóm khác.

### 9.2 Consent và rút consent

- Mỗi thành viên đồng ý rõ ràng cho: (a) ingest metadata hoạt động, (b) hiển thị hoạt động trong contribution map đối xứng, (c) gắn cờ dấu hiệu AI (`pr.ai_signal`) và hiển thị finding Review depth ở cấp team.
- Consent lưu phiên bản + timestamp + phạm vi; không mặc định opt-in.
- **Cờ AI chỉ bật khi tất cả thành viên đồng ý (c).** Nếu thiếu một người, workspace tự tắt cờ AI; finding Review depth vẫn chạy nhưng không có chú thích AI.
- Rút consent bất kỳ lúc nào: dữ liệu cá nhân bị xoá/ẩn danh trong 24h; dòng trong contribution map bị ẩn; cờ AI bị tắt toàn workspace cho đến khi có đủ đồng ý lại.
- Rút consent không chặn dashboard cấp team.

### 9.3 AI detection — giới hạn

Tính năng Review depth **không phải** công cụ phát hiện gian lận AI. Nó chỉ nhận diện dấu hiệu tự khai (bot agent, tiền tố nhánh, trailer commit). Không dùng để kỷ luật, chấm điểm hay buộc tội. Cờ AI là **dữ liệu nhạy cảm trong môi trường học thuật**: privacy statement phải nêu rõ cờ này tồn tại, ai thấy, chỉ bật khi tất cả thành viên đồng ý, và không dùng cho kỷ luật liêm chính học thuật. Finding có evidence link tới PR nên có thể lộ tác giả; vì vậy finding chỉ ở cấp team và không nêu tên trong tiêu đề. Rule "review quá nhanh" tự nó không cần cờ AI và vẫn chạy khi cờ AI tắt.

### 9.4 Khung pháp lý tham chiếu

Tham chiếu Luật Bảo vệ dữ liệu cá nhân số 91/2025/QH15 và Nghị định 356/2025/NĐ-CP (hiệu lực 01/01/2026), gồm quyền được biết, đồng ý, truy cập, chỉnh sửa và yêu cầu xoá dữ liệu. Cần đối chiếu văn bản có hiệu lực tại thời điểm triển khai; **đây không phải tư vấn pháp lý**.

---

## 10. Tiêu chí sản phẩm đạt yêu cầu

Sản phẩm được coi là đạt khi có đủ các bằng chứng sau:

| # | Tiêu chí | Bằng chứng |
|---|---|---|
| 1 | Cài App và ingest được repo T07 | App cài thật hoặc video + mock; 90 ngày metadata |
| 2 | Dashboard trả lời 3 câu hỏi cốt lõi theo facts | Trang Overview hiển thị 4 chỉ số chính + 3 việc ưu tiên kèm dẫn chứng, được kiểm chứng bằng test API, unit test frontend và Playwright E2E/a11y *(khảo sát 5 người / 30 s không nằm trong yêu cầu gốc của đề nên đã hủy bỏ)* |
| 3 | Rule chạy offline, có test | Bộ test rule: đúng → finding, sai → không finding, edge case |
| 4 | Finding giải thích được | Có rule, metric, evidence link, "điều gì làm kết luận sai" |
| 5 | Contribution map đối xứng | Ma trận người × 3–4 hoạt động (cột commit có thể ẩn); không điểm/rank; có consent |
| 6 | Báo cáo tiến độ | Issue đóng/mở, PR merge, % milestone |
| 7 | Weekly summary có citation | 20 eval case; chạy model thật ít nhất một lần; nếu không đạt ngưỡng thì tắt LLM và chỉ dùng template; validator + fallback |
| 8 | Privacy chứng minh được | Test: không có `patch`, `diff`, `body`, `diff_hunk` trong DB/log |
| 9 | Audit verify được | Sửa/xoá entry → fail; checkpoint ngoài DB lệch → fail |
| 10 | Rate limit an toàn | Test 403/429, `Retry-After`, không retry 401/404 |
| 11 | API mocks đầy đủ | Fixture cho issue, PR, review, commit, webhook, PR-in-issues, body, `diff_hunk` |
| 12 | Privacy statement công khai | Trang `/privacy` + `PRIVACY.md` + consent/rút consent + mô tả cờ AI |
| 13 | Review depth (Should) | Fixture PR 500 dòng, approve sau 3 phút, 0 comment, **không có dấu hiệu AI** → vẫn tạo finding (rule độc lập); thêm trailer AI → finding có chú thích AI; PR cùng kích thước nhưng có 4 comment → không tạo finding |
| 14 | Readiness map (Should) | Fixture 3 module × 4 thành viên; module chỉ 1 người chạm, 0 review, có PR AI → finding; map đối xứng, không điểm |
| 15 | Tắt cờ AI | Khi thiếu consent (c) hoặc workspace tắt cờ, không có `pr.ai_signal`; rule review quá nhanh **vẫn chạy** không kèm chú thích; metric và contribution map vẫn chạy |

**Đo lường:** luôn hiển thị `n`; median dùng order-statistic khi `n ≥ 6`; `n < 6` chỉ hiển thị "tín hiệu yếu", không CI 95%; PR chưa merge bị censored, không tính cycle time = 0.

---

## 11. Rủi ro và giới hạn

| Rủi ro | Ảnh hưởng | Giảm thiểu |
|---|---|---|
| Dữ liệu nhóm nhỏ (3–5 người) | Metric nhiễu, kết luận sai | Hiển thị `n`, nhãn "tín hiệu yếu", không báo % khi mẫu nhỏ |
| AI tự khai không đầy đủ | Review depth bỏ sót PR do AI viết | Ghi rõ giới hạn; không dùng để kỷ luật |
| `/commits` chỉ trả nhánh default | Cột commit và lead time lệch | Ghi rõ; ẩn cột commit nếu cần; lấy commit qua PR |
| Squash/rebase | Phân bố commit sai | Không dùng commit để xếp hạng; map commit → PR |
| Thiếu file path | Readiness map/module graph không chạy | Hạ cấp tính năng; không lấy patch để bù |
| LLM bịa số | Mất niềm tin | Validator + citation + fallback template; eval 20 case |
| Review là nút cổ chai | AI viết nhanh nhưng không ai review kịp | Giới hạn PR size; review theo cặp; không bỏ review |
| Rò dữ liệu chéo tenant | Vi phạm privacy | `tenant_id` bắt buộc; test 2 tenant |
| Log payload chứa `body` | Vi phạm Zero-Code Retention | Strip trước log; test fixture có `body` |
| Ngưỡng rule tự đặt | False positive | Ghi rõ ngưỡng; cho phép acknowledged ownership; benchmark synthetic |

---

## 12. Sản phẩm liên quan và điểm khác

| Sản phẩm | Họ làm gì | Khác gì |
|---|---|---|
| **GitHub Insights / Contributors** | Biểu đồ đóng góp, pulse hoạt động | Không có rule giải thích, không có báo cáo tiến độ theo milestone, không có readiness map |
| **actions/stale** | Tự gắn nhãn issue/PR lâu không hoạt động | Chỉ là bot một việc; không có dashboard, không có finding giải thích |
| **Swarmia** | Working agreement, review SLA, nhắc nhở, phân tích | Hướng quản lý doanh nghiệp; không được thiết kế cho nhóm sinh viên tự dùng |
| **LinearB / Jellyfish** | Quản lý kỹ thuật, đo năng suất | Hướng quản lý; dữ liệu lớn; không phải metadata-only cho nhóm nhỏ |
| **RepoSense / AutoVCS** | Theo dõi đóng góp sinh viên để giảng viên chấm điểm | Phục vụ giảng viên; sản phẩm này phục vụ chính nhóm, cấm chấm điểm |
| **Công cụ AI code review** | Review code, gợi ý sửa | Đọc code; sản phẩm này không đọc code, chỉ đo quy trình |

**Điểm khác cốt lõi:**

1. **Đối tượng:** nhóm sinh viên tự dùng, không phải giảng viên chấm điểm, không phải quản lý doanh nghiệp.
2. **Dữ liệu:** chỉ metadata, có test chứng minh không lưu code/body.
3. **Giải thích:** mỗi finding có rule, evidence và điều kiện làm kết luận sai.
4. **Đạo đức:** không điểm, không xếp hạng, contribution map đối xứng, consent/rút consent.
5. **Hiểu code AI viết:** Review depth + readiness map là góc **chưa tìm thấy công cụ nào làm cho nhóm sinh viên**.

---

## 13. Câu hỏi vấn đáp thường gặp

| Câu hỏi | Trả lời ngắn |
|---|---|
| "Khác GitHub Insights ở đâu?" | Insights chỉ hiển thị số; sản phẩm có rule giải thích, báo cáo tiến độ, readiness map và audit privacy |
| "Khác Swarmia ở đâu?" | Swarmia cho quản lý doanh nghiệp; sản phẩm cho nhóm sinh viên, metadata-only, không chấm điểm |
| "AI ở đâu?" | AI chỉ diễn giải facts; số do code tính; xếp hạng finding là rule deterministic |
| "Có phát hiện code AI viết không?" | Chỉ nhận dấu hiệu tự khai; không phải công cụ gian lận; dùng để cải thiện review, không kỷ luật |
| "Có lưu code không?" | Không. Chỉ metadata; có test chứng minh `patch`/`body`/`diff_hunk` bị strip |
| "Có train model không?" | Không. Không train, không fine-tune; LLM chỉ gọi API hoặc mock |
| "Sao không chấm điểm thành viên?" | Đề cấm; gây hại; contribution map chỉ đếm hoạt động, đối xứng |
| "Dữ liệu ít thì sao?" | Hiển thị `n`, nhãn "tín hiệu yếu", không CI khi `n < 6`, không kết luận nhân quả |

---

## Phụ lục A — Thuật ngữ

| Thuật ngữ | Nghĩa |
|---|---|
| Metadata | Dữ liệu mô tả hoạt động: ID, trạng thái, timestamp, kích thước, người tạo; không phải nội dung code |
| Finding | Một vấn đề do rule phát hiện, có evidence và mức độ |
| Contribution map | Bảng người × loại hoạt động, số đếm thô, không điểm |
| Readiness map | Bảng module × thành viên đã viết/review, dùng để chuẩn bị vấn đáp |
| Review depth | Tín hiệu review nhanh/ít comment trên PR lớn, có dấu hiệu AI hỗ trợ |
| Zero-Code Retention | Nguyên tắc không lưu source code, diff, patch, body |
| Tenant | Một workspace của một nhóm; dữ liệu cô lập theo `tenant_id` |
| Ground truth | Nhãn đúng do người thiết kế, dùng để đo precision/recall |

## Phụ lục B — Quan hệ với các tài liệu khác

| Tài liệu | Vai trò |
|---|---|
| `docs/02-topics/SE2026_T07_Product-Brief.md` | Bản này: hiểu sản phẩm cần gì, đầu ra gì |
| `docs/02-topics/SE2026_T07-Entropy.md` | Kế hoạch chi tiết: kiến trúc, sprint, acceptance, rủi ro triển khai |
| `docs/04-implementation/SE2026_T07_Implementation-Guide.md` | Hướng dẫn kỹ thuật chi tiết |
| `docs/SE2026_T07_BUILD-CONTRACT.md` | Bản contract chuẩn: invariants, quyết định, acceptance checks |
| `projects/own/SE2026-T07/PRIVACY.md` | Chính sách riêng tư của repo |
| `projects/own/SE2026-T07/docs/adr/` | Các quyết định kiến trúc |
| `docs/02-topics/SE2026_T07_SESSION-HANDOFF.md` | Trạng thái phiên, quyết định đã chốt, việc còn mở — đọc file này trước khi mở session mới |

> **Nguyên tắc cuối:** sản phẩm chỉ đọc metadata, không đọc code; không chấm điểm, không xếp hạng; mọi kết luận phải có dẫn chứng và nói rõ khi dữ liệu yếu.
