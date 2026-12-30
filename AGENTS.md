# Nhóm 5

Đọc và áp dụng [hướng dẫn coding agent](agent.md) và [quy ước nhóm](rule.md) cho toàn bộ repo.

## 4 nguyên tắc bắt buộc
1. **TDD & Root-Cause**: Viết test thất bại trước khi sửa hành vi (Red → Green → Refactor); điều tra nguyên nhân gốc trước khi vá, dừng rà kiến trúc nếu ≥ 3 lần vá vẫn lỗi.
2. **Evidence Before Claims**: Chạy lại lệnh kiểm tra đầy đủ và đọc output thực tế trước khi báo pass/xong hoặc mở PR.
3. **Review độc lập trước merge**: Mọi PR phải qua review diff độc lập (`BASE..HEAD`) và xử lý hết lỗi `Critical`/`Important` trước khi merge vào `main`.
4. **Kỷ luật Git & PR**: Không tạo PR trống mô tả (điền đủ [mẫu PR](.github/pull_request_template.md)), chia nhỏ commit theo khối việc logic, kiểm tra phạm vi/bí mật, và **không tự ý push hoặc merge khi chưa được xác nhận**.
