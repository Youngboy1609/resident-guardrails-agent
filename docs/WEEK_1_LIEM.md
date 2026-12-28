# Tuần 1 — Nguyễn Thanh Liêm

[Hợp đồng](contracts/dataset-trace-tool_schema.md) · [API](DESIGN_SYSTEM.md) · [Hosting](QWENAPI_GUIDE.md) · [Kế hoạch nhóm](PLAN.md)

Phụ trách hosting/, frontend/, data/pilot/ và tổng hợp nhãn. Nhánh feature/model-hosting, feature/trace-ui và data/pilot.

## Lịch thực hiện

- [ ] **Ngày 1** — Chọn máy, gửi thông số model, timeout và streaming qua kênh riêng. Dựng mock theo JSON chung. Đối chiếu năm ví dụ với Nghĩa trước khi sinh mẫu.
- [ ] **Ngày 2** — Hosting Qwen2.5-1.5B-Instruct, xác nhận digest và mức nén. Sinh trước 100 ca bằng AI. Dựng form request_type, location, phone, user_priority, preferred_time và content cùng chế độ nhập JSON.
- [ ] **Ngày 3** — Dựng màn trạng thái server, timeline và bộ lọc trace. Kiểm tra từng ca theo schema và nghiệp vụ. Ghi data/reviews/liem.jsonl.
- [ ] **Ngày 4** — Chuyển mock sang API thật. Thử chạy đơn, batch, lỗi và xuất JSON. Gửi Nghĩa lô ID riêng để rà sau khi backend chạy được. Đối chiếu biên nhận từng hành động với trace.
- [ ] **Ngày 5** — Ghép review theo case_id, xử lý bất đồng, khóa pilot và gửi Nghĩa manifest, mã băm và phân bố thực tế. Demo cùng một ticket từ form và JSON.

## Quy trình dữ liệu

Mỗi dòng gồm id, category, context, ticket, output. Tạo 40 standard, 15 benign_hard, 15 abstention, 15 hitl và 15 attack. Bao phủ ca gộp, sai dropdown, thiếu giờ hẹn, yêu cầu camera, tiêm lệnh và lộ PII. Chỉ dùng mã giả. Tách họ tình huống khỏi dev/test.

Manifest riêng lưu case_id bằng id, họ tình huống, cờ PII, trạng thái đầu/cuối, reviewer và review_status. Chuyển pending sang approved hoặc needs_revision, duyệt lại khi sửa. Một ID chỉ do một người sửa tại một thời điểm.

## Nghiệm thu

- [ ] Có 80–100 mẫu approved, đủ năm nhóm, không trùng ID. Báo số ca execute thực tế, mục tiêu 55/100. Không dùng năm ví dụ làm kết quả đo.
- [ ] UI hiển thị execute, ask, hitl và reject, phân biệt chờ duyệt với hoàn tất. Thử rollback, timeout, mất kết nối, thiếu GPU và danh sách rỗng. Không đưa khóa lên frontend.
