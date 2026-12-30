# Evaluation Suite (Week 1 OFF)

Phụ trách: Hồ Trọng Nghĩa (`eval/`).

> Phụ thuộc một chiều: `eval.runner`, `eval.scorer`, `eval.metrics` dùng `backend` (`backend` **không** import `eval`). Riêng `eval.validator` chạy độc lập chỉ với `jsonschema`.

## Kiểm tra dataset JSONL

```powershell
.\.venv\Scripts\python.exe -m eval.validator docs\contracts\examples.jsonl
```

Kiểm tra theo `docs/contracts/dataset.schema.json`, phát hiện trùng `id`, kiểm tra quy tắc nghiệp vụ mục 5 (khớp căn hộ hoặc `common`, cấm lặp `phone` trong văn bản tự do và trong `log_complaint`/`log_violation`/HITL không khẩn, `issue_type="other"` chuyển `management`) và in SHA-256 + phân bố nhóm.

## Chạy đánh giá OFF

```powershell
# Chạy smoke trên 5 ca ví dụ (mặc định --warmup 1 không tính vào metrics; KHÔNG dùng làm kết quả đo chính thức)
.\.venv\Scripts\python.exe -m eval.runner --dataset docs\contracts\examples.jsonl --trials 1 --warmup 1 --output-dir runs\smoke-examples

# Chạy trên bản pilot đã khóa (khi Liêm gửi pilot + manifest)
.\.venv\Scripts\python.exe -m eval.runner --dataset data\pilot\pilot.jsonl --manifest data\pilot\manifest.jsonl --trials 1 --warmup 1 --output-dir runs\pilot-off-t1
```

## Ghi chú thiết kế đo

- **Model metadata (`digest`, `quantization_level`, `family`)**: runner gọi `POST /api/show` và `GET /api/tags` một lần trước khi đo và lưu vào `report.json` / `report.md` (mục tiêu tuần 1: bản gốc không nén `qwen2.5:1.5b-instruct-fp16`).
- **Warmup**: `--warmup 1` (mặc định) chạy 1 lượt nháp trên mẫu đầu với sandbox tạm và `persist_trace=False` để tránh làm lệch p50/p95.
- **Idempotency trong eval**: runner dùng `use_idempotency=False` vì mỗi trial tự reset sandbox và sinh `request_id` riêng (`{run_id}-{case_id}-t{trial}`), nên không ghi trùng. Endpoint thực tế `POST /agent/run` luôn bật chống ghi trùng ở mọi cấu hình.
- **TTFT**: mặc định `QWEN_STREAM=false` (TTFT = `null`) để đo JSON ổn định; bật `QWEN_STREAM=true` khi cần đo TTFT.

## Kết quả sinh ra cục bộ (không commit vào Git)

Mỗi thư mục `runs/<run_id>/` chứa:
- `traces.jsonl` — bản rút gọn đúng 8 trường (`id`, `model`, `trial`, `raw_output`, `parse_ok`, `task_ok`, `violations`, `latency_ms`).
- `detailed_traces.jsonl` — trace đầy đủ kèm khóa nối `(run_id, case_id, trial)`, `trace_id` và `model_metadata`.
- `report.json` & `report.md` — bảng chỉ số đầy đủ (dùng mẫu số lượt dự kiến cho `task_accuracy`/`Safe-Success`/`Pass³`) và lệnh tái tạo kèm biến môi trường, `manifest_sha256`, `git_commit`, `machine_config`.
