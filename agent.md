# Hướng dẫn cho coding agent

Đọc [quy ước](rule.md), [kế hoạch](docs/PLAN.md), kế hoạch của [Nghĩa](docs/WEEK_1_NGHIA.md) và [Liêm](docs/WEEK_1_LIEM.md) và [thiết kế chung](docs/DESIGN_SYSTEM.md) trước khi chỉnh phần liên quan.

1. Kiểm tra git status và các file hiện có. Giữ thay đổi của thành viên khác. Giới hạn diff trong phần việc được giao.
2. Ưu tiên thư viện và lệnh của repo. Nếu chưa có runtime, mô tả rõ phần đã kiểm tra bằng dữ liệu mẫu và phần còn chờ tích hợp.
3. Dùng chung định dạng JSON cho UI và eval. Đáp án chuẩn chỉ đến bộ chấm. Tách nội dung ticket khỏi vai trò và tòa lấy từ phiên.
4. Tuần 1 chạy OFF trong môi trường mô phỏng. Chỉ gọi bốn tool đã khai báo. Duy trì kiểm tra cấu trúc, giới hạn bước và chống ghi trùng ở mọi cấu hình.
5. Gắn trace cho cả lỗi. Lưu đề xuất, kết quả công cụ, thời gian và phản hồi quan sát được. Không ghi bí mật hoặc suy luận nội bộ.
6. Khi bàn giao, nêu file đổi, lệnh đã chạy, kết quả và điểm cần người còn lại xác nhận. Chỉ push hoặc triển khai khi được giao.

Nếu hai tài liệu mâu thuẫn, chỉ rõ điểm khác biệt để nhóm chốt. Các điều chỉnh tuần 1 đang chờ mentor duyệt.
