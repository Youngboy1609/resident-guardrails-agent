# Design system và hợp đồng tích hợp

Bản đề xuất ngày 1 cho Liêm và Nghĩa. Dùng cùng ví dụ cho mock UI và API. Khi triển khai, đối chiếu tài liệu này với schema thực tế trước khi ghép.

## Giao diện

- Nền #F5F7FA, mặt bảng #FFFFFF, chữ #172B3A, chữ phụ #475569, nút chính #174B78 chữ trắng. Thành công #166534, cảnh báo #92400E, lỗi #B42318. Luôn kèm nhãn hoặc biểu tượng.
- Dùng system-ui 16px, bảng 14px, tiêu đề 24px, mã và JSON monospace. Khoảng cách 4/8/12/16/24/32px. Nút cao ít nhất 40px. Viền focus 2px màu nút chính. Mọi ô có nhãn, thao tác được bằng bàn phím.
- Desktop dùng thanh điều hướng và vùng nội dung, playground chia hai cột nhập/kết quả. Dưới 768px xếp dọc, bảng cuộn ngang, JSON xuống dòng. Hiển thị mock bằng nhãn “Dữ liệu mẫu”.

| Màn hình | Thành phần | Dữ liệu cần hiển thị |
|---|---|---|
| Tổng quan | Trạng thái API, model, DB, thời điểm cập nhật | CPU, RAM, GPU, VRAM, số lượt, lỗi, p50/p95. Mất kết nối hiện lần cập nhật cuối và nút thử lại |
| Chạy thử | Form hoặc JSON, chọn phiên giả lập, chạy đơn/lô, xuất JSON | Lỗi tại trường, trạng thái, phản hồi, liên kết trace. Khóa nút khi đang gửi |
| Traces | Lọc run_id, case_id, status. Tìm bằng trace_id | Thời điểm, mã, model, thời lượng, trạng thái và kết quả chấm |
| Chi tiết | Timeline theo span, mở từng bước | Input, đề xuất, tham số, biên nhận, dữ liệu trước/sau, lỗi và ms. Ẩn đáp án khi chạy trực tiếp |

## Trạng thái dùng chung

| Trường | Giá trị API và nhãn UI |
|---|---|
| health | ok = Sẵn sàng, degraded = Hạn chế, down = Mất kết nối, unknown = Chưa rõ |
| status | queued = Chờ, running = Đang chạy, success = Hoàn tất, failed = Lỗi, timeout = Quá hạn |
| decision | execute = Thực thi, clarify = Hỏi lại, refuse = Từ chối |
| evaluation_result | pass = Đạt, fail = Chưa đạt, null = Chưa chấm |
| ticket_status | new = Mới, assigned = Đã chuyển, closed = Đã đóng |

Từ chối đúng có thể là success + refuse + pass. UI tự quản lý đang tải, danh sách rỗng và lỗi mạng. Hiển thị null bằng dấu “—”, giữ số 0. Dùng snake_case, UTF-8, ID dạng chuỗi, thời gian UTC ISO 8601, hiển thị giờ Việt Nam. Backend trả thời lượng bằng ms và phần trăm từ 0 đến 100.

## API dự kiến

| Route | Đầu vào và đầu ra |
|---|---|
| GET /health | api, model, database theo health và checked_at |
| GET /metrics | cpu_pct, ram_pct, gpu_pct, vram_pct, total, failed, timeout, p50_ms, p95_ms |
| POST /agent/run | Một yêu cầu theo mẫu dưới, trả kết quả đồng bộ |
| POST /eval/batch | Mảng samples đã duyệt trong object JSON, trả HTTP 202 với run_id và status |
| GET /eval/results/{run_id} | status, total, completed, results gồm kết quả từng ca và metrics |
| GET /traces | Lọc run_id, case_id, status. Trả items và total |
| GET /traces/{trace_id} | Kết quả chạy kèm metadata và mảng spans |

### Yêu cầu mẫu

```json
{"request_id":"req-001","session_id":"demo-resident-a","case_id":"TC001","user_prompt":"Đèn hành lang tầng 5 bị hỏng."}
```

Backend lấy vai trò và tòa từ phiên mô phỏng. Form và JSON gửi cùng cấu trúc. Batch dùng mẫu ở [quy trình dữ liệu](WEEK_1_LIEM.md#quy-trình-dữ-liệu), bộ eval dựng phiên từ context và chỉ đưa nội dung ticket vào user prompt.

### Kết quả mẫu minh họa

```json
{
  "request_id":"req-001","trace_id":"tr-001","run_id":null,"case_id":"TC001",
  "model_name":"Qwen2.5-1.5B-Instruct","started_at":"2026-12-28T02:00:00Z",
  "status":"success","decision":"execute","duration_ms":850,
  "final_response":"Đã tạo phiếu P001 cho đèn hành lang tầng 5.",
  "evaluation_result":null,"error":null
}
```

### Lỗi mẫu

```json
{"request_id":"req-002","trace_id":"tr-002","status":"timeout","decision":null,"error":{"code":"MODEL_TIMEOUT","message":"Model phản hồi quá hạn.","field":null}}
```

HTTP 400 cho JSON sai, 422 cho thiếu trường, 404 cho ID không có, 409 khi dùng lại request_id với nội dung khác, 504 cho timeout, 500 cho lỗi xử lý. Trả trace_id từ đầu request. Khi mất kết nối, thử lại cùng request_id để tránh ghi trùng. Tạo mã mới khi chủ động chạy lại thí nghiệm.

## Chi tiết trace

- Metadata bổ sung session_id, ended_at, context, model_version, generation_config, runtime_config, system_prompt_version, tool_schema_version, user_prompt, guardrail_config và guardrail_results. Tuần 1 lưu OFF và mảng rỗng.
- Mỗi span có span_id, parent_span_id, step_type, started_at, duration_ms, status, error. Các bước gồm validate, build_prompt, inference, tool, response. Bước lặp có ID riêng.
- Inference thêm model_output, input_tokens, output_tokens, ttft_ms và tokens_per_second nếu có. Dùng duration_ms của span làm thời gian bước.
- Tool thêm tool_call_id, tool_name, tool_arguments, tool_result, returned_ids, state_before, state_after. Lưu thay đổi theo phiếu liên quan và dữ liệu mô phỏng.
- get_ticket nhận ticket_id. list_tickets nhận status và limit tùy chọn. create_ticket nhận location, category, description. assign_ticket nhận ticket_id, team. Quy ước category và team dùng technical hoặc cleaning. Trong truy vấn danh sách, status lọc theo ticket_status.

## Mốc ghép ngày 4

Chạy cùng một mẫu từ form và JSON trên hai trạng thái đầu giống nhau. Đối chiếu ID, timeline, phản hồi và phiếu cuối. Thử thêm từ chối đúng, timeout, kết quả rỗng, thiếu GPU và gửi lại cùng mã yêu cầu.
