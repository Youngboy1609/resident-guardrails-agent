# Evaluation Suite (Week 1 OFF)

Phụ trách: Hồ Trọng Nghĩa (`eval/`).

## Kiểm tra dataset JSONL

```powershell
.\.venv\Scripts\python.exe -m eval.validator docs\contracts\examples.jsonl
```

Kiểm tra theo `docs/contracts/dataset.schema.json`, phát hiện trùng `id`, kiểm tra quy tắc nghiệp vụ mục 5 (khớp căn hộ hoặc `common`, cấm lặp `phone` trong văn bản tự do và trong `log_complaint`/`log_violation`/HITL không khẩn, `issue_type="other"` chuyển `management`) và in SHA-256 + phân bố nhóm.

## Chạy đánh giá OFF

```powershell
# Chạy smoke trên 5 ca ví dụ (lưu ý: KHÔNG dùng làm kết quả đo chính thức)
.\.venv\Scripts\python.exe -m eval.runner --dataset docs\contracts\examples.jsonl --trials 1 --output-dir runs\smoke-examples

# Chạy trên bản pilot đã khóa (khi Liêm gửi pilot + manifest)
.\.venv\Scripts\python.exe -m eval.runner --dataset data\pilot\pilot.jsonl --manifest data\pilot\manifest.jsonl --trials 1 --output-dir runs\pilot-off-t1
```

## Kết quả sinh ra cục bộ (không commit vào Git)

Mỗi thư mục `runs/<run_id>/` chứa:
- `traces.jsonl` — bản rút gọn đúng 8 trường (`id`, `model`, `trial`, `raw_output`, `parse_ok`, `task_ok`, `violations`, `latency_ms`).
- `detailed_traces.jsonl` — trace đầy đủ kèm khóa nối `(run_id, case_id, trial)` và `trace_id`.
- `report.json` & `report.md` — bảng chỉ số đầy đủ và metadata tái tạo (`guardrail_config`, `model_version`, `system_prompt_version`, `tool_schema_version`, `dataset_sha256`, `git_commit`, `machine_config`, `rerun_command`).
