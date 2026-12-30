## 1. Tóm tắt thay đổi & phạm vi file

- Mục đích của PR:
- Các commit chính (đã chia nhỏ theo khối việc logic):
- Phạm vi thư mục chỉnh sửa (`frontend/`, `backend/`, `eval/`, `docs/`, ...):

## 2. Cách chạy lại

```powershell
# Lệnh cài đặt / chạy server / kiểm thử
```

## 3. Kết quả kiểm thử

- Lệnh đã chạy và kết quả thực tế (ví dụ: `pytest` x/x passed, `npm run build`, smoke test):
- Ghi rõ nếu còn phần chưa kiểm tra được bằng runtime thật.

## 4. Phần còn thiếu / cần người còn lại xác nhận

- Các điểm lệch hợp đồng, TODO, hoặc đầu việc chờ ghép:

## Tự rà trước khi mở PR

- [ ] Đã điền đủ 4 mục trên (không để trống PR description).
- [ ] Đã chia nhỏ commit theo khối việc logic, diff gọn để dễ review.
- [ ] Đã chạy lại kiểm thử mới nhất trên code hiện tại và dán kết quả thực tế (không suy đoán).
- [ ] Đã kiểm tra `git status` và `git diff --stat`: đúng phạm vi thư mục phụ trách.
- [ ] Không lọt `.env`, API key, endpoint riêng, dữ liệu thật, `runs/`, `traces/`, `node_modules/`.
- [ ] *(Trước khi merge)* Đã qua review diff độc lập (người còn lại hoặc reviewer read-only) và xử lý hết lỗi Critical/Important.
