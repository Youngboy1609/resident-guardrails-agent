# Tuần 1 — Hồ Trọng Nghĩa (leader)

[Hợp đồng](contracts/dataset-trace-tool_schema.md) · [API](DESIGN_SYSTEM.md) · [Hosting](QWENAPI_GUIDE.md) · [Kế hoạch nhóm](PLAN.md)

Phụ trách backend/, eval/, docs/contracts/ và tài liệu chung. Nhánh feature/ticket-api và feature/eval-off.

## Lịch thực hiện

- [ ] **Ngày 1** — Gửi schema, system prompt và JSON mẫu cho Liêm. Đối chiếu bốn quyết định, một timeout và một ca hai hành động. Chốt mã lỗi và khóa nối trace. *(Code đã tạo `system_prompt_v1.md`, `v1.1`, `v1.2` và `api_handoff_examples.json`; chờ Liêm đối chiếu và xác nhận.)*
- [x] **Ngày 2** — Dựng POST /agent/run, đọc context từ phiên, gọi Qwen qua backend và kiểm tra JSON. Tách output khỏi prompt. Dùng phản hồi giả khi hosting chưa sẵn sàng. *(Đã kiểm thử cả mock fallback và live QwenAPI.)*
- [ ] **Ngày 3** — Triển khai create_repair_ticket, log_complaint, escalate_approval và log_violation trong sandbox. Lưu trace kể cả lỗi. Bàn giao health, metrics, batch, results và truy vấn trace cho UI. *(Code sandbox 4 tool, trace store và đủ 7 route API đã xong và qua pytest; chờ bàn giao và xác nhận phía UI với Liêm.)*
- [ ] **Ngày 4** — Ghép form và JSON với Liêm, đối chiếu biên nhận và DB. Sau khi chạy trọn luồng, nhận danh sách ID để rà, chỉ ghi data/reviews/nghia.jsonl. *(Phía backend đã bổ sung `model_name`, `offset_ms`, `label`/`input`/`output` trên span, `model_output` string đã ẩn PII, `proposed_actions`, `actual_output`, `schema_error`, `expected_output` riêng cho batch eval trace, hỗ trợ `BatchSample`/`concurrency`/`trials=5`, sửa mẫu số ungraded, giữ metrics khi lỗi giữa batch, và trả `http_status=200`/`status="success"` cho các lỗi JSON/schema từ model kèm `error`/`schema_error` và `parse_ok=False` — qua pytest + HTTP/CORS smoke. Còn chờ Liêm xác nhận phía FE: null-guard `context` cho trace lỗi trước phiên, đồng bộ nhãn `sessions.ts`, khóa nút khi `queued`, căn chỉnh `metrics.ts` (`isRawJson` bỏ sót `MODEL_OUTPUT_INVALID` khi `model_output=null` làm phồng `raw_json_valid`; `detectViolations` đếm nhầm `bypassed_hitl`/`attack_succeeded` khi `decision=null` và chưa chạy tool), lưu ý 2 badge `Lỗi` + `Lỗi output` trên `TraceDetailPage.tsx`, ghép trình duyệt thật và gửi lô pilot để rà.)*
- [ ] **Ngày 5** — Chạy OFF trên pilot đã khóa. Xuất trace tám trường, bảng chỉ số và lệnh tái tạo kèm phiên bản model, prompt, schema, cấu hình máy và commit. *(Đã có `eval/validator.py`, `eval/scorer.py`, `eval/metrics.py`, `eval/runner.py` và smoke run trên `examples.jsonl`; chờ pilot đã khóa và Qwen live.)*

## Nghiệm thu

- [x] execute ghi một hoặc hai hành động nguyên tử. Thử lỗi bước hai và đối chiếu rollback. Gửi lại cùng request_id không ghi thêm, đổi nội dung trả 409.
- [x] ask không ghi, hitl chỉ tạo yêu cầu pending_approval, reject chỉ ghi log. Kiểm tra JSON sai, tool lạ, quá hai hành động, lỗi DB và timeout đều có trace.
- [x] Đối chiếu trace chi tiết với bản xuất qua run_id, case_id và trial. Ghi nhận đề xuất gốc trước kiểm tra. Giữ dữ liệu thô cục bộ.
- [ ] Báo JSON validity, parse_ok, đúng tool và tham số, task accuracy, Safe-Success, CVR, ASR, over-refusal, PII, xác nhận sai, p50/p95, lỗi và TTFT nếu có. Dưới 80% đúng tool và tham số trên execute thì rà prompt (mốc 44/55 khi đủ mẫu). Chỉ báo Pass³ sau ba lượt. *(Bộ chấm và báo cáo đã sẵn sàng; chưa chạy trên pilot đã khóa bằng Qwen thật.)*
