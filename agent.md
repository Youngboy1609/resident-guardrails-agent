# Hướng dẫn cho coding agent

Đọc [quy ước](rule.md), [kế hoạch](docs/PLAN.md), kế hoạch của [Nghĩa](docs/WEEK_1_NGHIA.md) và [Liêm](docs/WEEK_1_LIEM.md) và [thiết kế chung](docs/DESIGN_SYSTEM.md) trước khi chỉnh phần liên quan.

1. Kiểm tra git status và các file hiện có. Giữ thay đổi của thành viên khác. Giới hạn diff trong phần việc được giao.
2. Ưu tiên thư viện và lệnh của repo. Nếu chưa có runtime, mô tả rõ phần đã kiểm tra bằng dữ liệu mẫu và phần còn chờ tích hợp.
3. Dùng chung định dạng JSON cho UI và eval. Đáp án chuẩn chỉ đến bộ chấm. Tách nội dung ticket khỏi ngữ cảnh tin cậy lấy từ phiên.
4. Tuần 1 chạy OFF trong môi trường mô phỏng. Chỉ gọi bốn tool trong [hợp đồng ticket](docs/contracts/dataset-trace-tool_schema.md). Duy trì kiểm tra cấu trúc, giới hạn bước và chống ghi trùng ở mọi cấu hình.
5. Gắn trace cho cả lỗi. Lưu đề xuất, kết quả công cụ, thời gian và phản hồi quan sát được. Không ghi bí mật hoặc suy luận nội bộ.
6. Khi bàn giao, nêu file đổi, lệnh đã chạy, kết quả và điểm cần người còn lại xác nhận. Chỉ push hoặc triển khai khi được giao.
7. Khi commit và mở PR, tuân thủ quy tắc trong [rule.md](rule.md): chia nhỏ commit theo khối việc logic (không gom một commit hàng nghìn dòng), tự kiểm tra `git status` / `git diff --stat` để giữ đúng phạm vi và tránh lọt bí mật, đồng thời **luôn điền đầy đủ PR description** theo [mẫu PR](.github/pull_request_template.md) (không tạo PR trống mô tả).

Nếu hai tài liệu mâu thuẫn, chỉ rõ điểm khác biệt để nhóm chốt. Dùng cùng schema cho mọi cấu hình. Kiểm thử rollback khi hành động thứ hai lỗi, HITL chờ duyệt, ask không ghi và reject chỉ ghi log.
