# ADR-009 — Không individual score/ranking

- **Trạng thái:** Accepted
- **Ngày:** 2026-12-10
- **Người quyết định:** SE2026-T07 — Entropy
- **Liên quan:** invariant I-04 trong `docs/BUILD-CONTRACT.md`; FR-08, FR-16; [`docs/01-requirements/product-brief.md`](../01-requirements/product-brief.md) §5, §9

## Bối cảnh

Đề tài yêu cầu báo cáo tiến độ và rủi ro collaboration nhưng cấm tự động kết luận điểm. Hệ thống lại có đủ dữ liệu metadata để tính các chỉ số theo người (số PR, review, commit...), nên áp lực "điểm hoá" thành viên là có thật — và đó chính là điều sản phẩm phải từ chối về mặt thiết kế, không chỉ về mặt giao diện.

## Quyết định

- **Không có điểm số, xếp hạng, hay finding cấp cá nhân.** Finding chỉ ở cấp team hoặc module, có `rule_id`, evidence và mức độ; không bao giờ có `subject_login`, `individual_score`, `rank` hay tên cá nhân trong tiêu đề.
- **Không có `silent_member` hay cơ chế tương đương** (không suy diễn "im lặng = lười" từ vắng mặt trong dữ liệu).
- **Contribution map là số đếm thô, đối xứng:** người × loại hoạt động (PR mở, review, issue đóng, commit), mọi thành viên thấy cùng dữ liệu cùng mức chi tiết; không điểm tổng, không xếp hạng, không sắp xếp theo tổng hoạt động. Team lead chỉ có thêm quyền quản trị, không có chế độ xem cá nhân riêng.
- **Bot bị loại khỏi metric người và contribution map**; PR do bot agent mở vẫn được xét cho rule Review depth ở cấp team (cờ AI là chú thích, xem ADR-013 khi viết).
- Rule nào sinh finding về một cá nhân được định danh sẽ bị từ chối ở review PR, kể cả khi logic "đúng" về mặt kỹ thuật.

## Hệ quả

- Mọi finding phải diễn đạt lại được thành vấn đề của team/module kèm hành động (tách PR, review theo cặp, bổ sung checklist...) thay vì cáo buộc một người.
- Frontend không có màn hình xếp hạng để vô tình bật lên sau này; thêm màn như vậy cần ADR mới thay thế ADR này.
- Khi một thành viên rút consent, dữ liệu của người đó biến mất khỏi contribution map thay vì nhận điểm 0 — vắng mặt không bao giờ bị diễn giải thành kết luận.
- Đánh đổi chấp nhận: giảng viên/kiểm định không có một "bảng điểm đóng góp" sẵn — đó là chủ đích của đề, và trang Transparency/audit là nơi chứng minh hệ thống có kỷ luật này.
