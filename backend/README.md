# Backend API — Resident Guardrails Agent (Week 1 OFF)

Phụ trách: Hồ Trọng Nghĩa (`backend/`).

## Chạy cục bộ (Mock fallback hoặc QwenAPI thật)

```powershell
# Tạo .env cục bộ nếu cần (không commit .env)
Copy-Item backend\.env.example backend\.env

# Chế độ mock (mặc định khi hosting chưa sẵn sàng)
$env:MODEL_PROVIDER = "mock"
.\.venv\Scripts\python.exe -m uvicorn backend.app.main:app --host 127.0.0.1 --port 8000 --reload
```

Chuyển sang QwenAPI thật (chỉ nạp biến ở phiên terminal riêng phía backend, không đưa khóa lên frontend):

```powershell
$env:MODEL_PROVIDER = "qwen"
$env:QWEN_BASE_URL = "https://<origin-tin-cay>"
$env:QWEN_API_KEY = "<api-key-rieng>"
$env:QWEN_MODEL = "qwen2.5:1.5b"  # alias của bản qwen2.5:1.5b-instruct-fp16 (kiểm tra F16 qua /api/tags)
$env:QWEN_TIMEOUT_SEC = "60"
$env:QWEN_STREAM = "false"
$env:QWEN_JSON_MODE = "true"
$env:SYSTEM_PROMPT_VERSION = "v1.2"
.\.venv\Scripts\python.exe -m uvicorn backend.app.main:app --host 127.0.0.1 --port 8000
```

## Phiên giả lập mặc định (`session_id`)

- `demo-resident-a` → `RES_DEMO_0`, `apartment_id="DEMO_A"`
- `demo-resident-b` → `RES_DEMO_1`, `apartment_id="DEMO_B"`
- `demo-resident-c` → `RES_DEMO_2`, `apartment_id="DEMO_A"`

## Endpoint hợp đồng

- `GET /health`
- `GET /metrics`
- `POST /agent/run`
- `POST /eval/batch` (HTTP `202`)
- `GET /eval/results/{run_id}`
- `GET /traces` (`run_id`, `case_id`, `status`, `trace_id`, `page`, `page_size`)
- `GET /traces/{trace_id}` (ẩn `phone` và `raw_output`)

Xem ví dụ JSON đầy đủ và bảng mã lỗi tại [api_handoff_examples.json](../docs/contracts/api_handoff_examples.json).

## Thử nhanh bằng PowerShell

```powershell
Invoke-RestMethod http://127.0.0.1:8000/health
Invoke-RestMethod http://127.0.0.1:8000/metrics
$body = @{
  request_id = "req-001"
  session_id = "demo-resident-a"
  case_id = "TK_0015"
  ticket = @{
    request_type = "repair"
    location = "DEMO_A"
    phone = "PHONE_DEMO_0"
    user_priority = "urgent"
    preferred_time = "2030-01-01 14:00-16:00"
    content = "Ống xả dưới bồn rửa bát chảy khá nhiều, cho kỹ thuật lên sửa giúp mình. Ngoài hành lang tầng mẫu gần thang máy tòa A có túi rác ai để từ sáng bốc mùi lắm, nhờ vệ sinh qua dọn luôn ạ."
  }
} | ConvertTo-Json -Depth 5
Invoke-RestMethod http://127.0.0.1:8000/agent/run -Method Post -ContentType "application/json; charset=utf-8" -Body ([Text.Encoding]::UTF8.GetBytes($body))
```
