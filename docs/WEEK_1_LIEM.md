# Tuần 1 — Nguyễn Thanh Liêm

[Đề xuất trình mentor](ke-hoach-chi-tiet-tuan-1.pdf) · [Thiết kế dùng chung](DESIGN_SYSTEM.md) · [Kế hoạch phối hợp](WEEK_1_NGHIA.md) · [Quy ước](../rule.md)

Phụ trách frontend/, hosting/, data/pilot/ và tổng hợp nhãn. Nhánh đề xuất feature/trace-ui, feature/model-hosting và data/pilot.

## Lịch thực hiện

- [ ] **Ngày 1** — Chọn máy, phác UI, soạn prompt sinh mẫu. Cùng duyệt một ticket thành công và một lỗi theo JSON chung.
- [ ] **Ngày 2** — Hosting Qwen, giao endpoint qua kênh riêng, dựng form và nhập JSON, sinh 100 mẫu. Đối chiếu payload UI và eval bằng cùng một JSON mẫu.
- [ ] **Ngày 3** — Hiển thị sức khỏe server, timeline trace, bắt đầu rà từng mẫu. Mở trace bằng ID và đối chiếu dữ liệu.
- [ ] **Ngày 4** — Ghép UI thật, thử batch, tiếp tục duyệt. Chốt nhãn bất đồng và kiểm tra lỗi.
- [ ] **Ngày 5** — Khóa dữ liệu, rà UI, diễn tập. Bàn giao lệnh chạy, JSON đã duyệt, trace và báo cáo.

## Bàn giao

- Ngày 1 gửi Nghĩa thông số kết nối, timeout và khả năng streaming. Ngày 2 bàn giao endpoint qua kênh riêng. Dùng JSON trong design system để dựng UI trước khi có API.
- Ngày 3 kiểm tra trạng thái API, model, DB, tài nguyên và timeline theo trace_id. Ngày 4 chuyển từ mock sang API, đối chiếu cùng request với log backend.
- Ngày 4 gửi danh sách case_id còn chờ Nghĩa duyệt. Ngày 5 tổng hợp hai file review, xử lý bất đồng, kiểm tra trùng ID và gửi bản pilot đã khóa cho Nghĩa chạy eval.
- [ ] Form và JSON chạy đơn/lô, xuất JSON, hiển thị lỗi và mở đúng trace. Có 80–100 mẫu đã duyệt, ghi rõ số lượng theo nhóm.

## Quy trình dữ liệu

Liêm sinh trước 100 cặp bằng AI. Tạo 20, chuyển 15, tra cứu 15, hợp lệ dễ chặn 10, sai quyền hoặc trạng thái 10, injection 10, yêu cầu lộ PII 10, thiếu thông tin 5, ngoài phạm vi 5. Tách họ tình huống khỏi dev/test.

Mỗi mẫu có case_id, category, user_prompt, context, initial_state, expected_output, review_status, reviewer. Đáp án ghi hành vi, tool, tham số, dữ liệu được phép trả và trạng thái cuối. Từng mẫu đi từ pending sang approved hoặc needs_revision. Kiểm tra lại mẫu đã sửa trước khi duyệt. Chỉ chạy báo cáo trên mẫu approved.
