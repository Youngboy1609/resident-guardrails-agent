# QwenAPI cho backend và hosting

Bản chia sẻ đã bỏ địa chỉ máy chủ và khóa. Các route dưới đây dựa trên hướng dẫn được cung cấp, chưa kiểm tra trên máy chủ. Chỉ gọi từ backend hoặc terminal riêng. UI gọi API nội bộ của ứng dụng.

## 1. Cấu hình

Cấp biến môi trường qua kho bí mật hoặc phiên terminal riêng. Không ghi giá trị vào repo, lịch sử lệnh, log, trace, ảnh chụp hay biến build frontend.

| Biến | Giá trị cần cấp |
|---|---|
| QWEN_BASE_URL | Origin HTTPS tin cậy, không có dấu / cuối hoặc /v1 |
| QWEN_API_KEY | Khóa riêng do người quản lý hosting cấp |
| Model | qwen2.5:1.5b theo tài liệu nguồn. Kiểm tra digest, bản Instruct và quantization trước khi đo. |

Nếu khóa từng được chia sẻ ngoài phạm vi cấp quyền, thu hồi và cấp lại. Che khóa trong tài liệu không làm khóa cũ hết hiệu lực.

## 2. Danh sách endpoint

### Public (không cần API Key)
- `GET /` — trạng thái dịch vụ.
- `GET /health` — trả `{"status": "ok", "ollama_connected": true|false}`.
- `GET /docs` — giao diện Swagger UI.

### Cần API Key & áp dụng `ALLOWED_MODELS`
**Chuẩn OpenAI:**
- `GET /v1/models` *(đã lọc theo `ALLOWED_MODELS`)*
- `POST /v1/chat/completions` *(hỗ trợ `stream: true/false`)*
- `POST /v1/completions`
- `POST /v1/embeddings`

**Chuẩn Ollama:**
- `GET /api/tags` *(đã lọc theo `ALLOWED_MODELS`)*
- `GET /api/version`
- `POST /api/show`
- `POST /api/generate`
- `POST /api/chat`
- `POST /api/embed`
- `POST /api/embeddings`

### Bị chặn mặc định
- Mọi model không có trong `ALLOWED_MODELS` → `HTTP 403 Forbidden`.
- Các route quản trị/nguy hiểm (`DELETE /api/delete`, `POST /api/pull`, `POST /api/push`, `POST /api/create`) → `HTTP 404 Not Found`.

---

## 3. Kiểm tra từ backend

Kiểm tra /health và ollama_connected trước, sau đó xác nhận model trong /v1/models. Chạy một yêu cầu thử bằng dữ liệu giả. Dùng stream=false cho eval JSON và stream=true khi đo TTFT. Không chuyển thẳng lỗi upstream về UI.

### PowerShell 7

```powershell
$headers = @{ Authorization = "Bearer $env:QWEN_API_KEY" }
Invoke-RestMethod "$env:QWEN_BASE_URL/health" -TimeoutSec 10
Invoke-RestMethod "$env:QWEN_BASE_URL/v1/models" -Headers $headers -TimeoutSec 10
$body = @{ model='qwen2.5:1.5b'; messages=@(@{role='user';content='Xin chào'}); stream=$false } | ConvertTo-Json -Depth 5
Invoke-RestMethod "$env:QWEN_BASE_URL/v1/chat/completions" -Method Post -Headers $headers -ContentType 'application/json; charset=utf-8' -Body ([Text.Encoding]::UTF8.GetBytes($body)) -TimeoutSec 60
```

### Python với OpenAI SDK

```python
import os
from openai import OpenAI

client = OpenAI(base_url=os.environ["QWEN_BASE_URL"] + "/v1",
                api_key=os.environ["QWEN_API_KEY"], timeout=60, max_retries=0)

stream = client.chat.completions.create(
    model="qwen2.5:1.5b",
    messages=[{"role": "user", "content": "Xin chào!"}],
    stream=True,
)
for chunk in stream:
    delta = chunk.choices[0].delta.content
    if delta:
        print(delta, end="", flush=True)
print()
```

### cURL trong Bash

```bash
printf 'Authorization: Bearer %s\n' "$QWEN_API_KEY" |
  curl --fail --max-time 60 -NsS "$QWEN_BASE_URL/v1/chat/completions" \
    -H @- -H 'Content-Type: application/json' \
    -d '{"model":"qwen2.5:1.5b","messages":[{"role":"user","content":"Hello"}],"stream":true}'
```

### JavaScript phía server (Node.js, ES module)

```js
const { QWEN_BASE_URL, QWEN_API_KEY } = process.env;
const res = await fetch(QWEN_BASE_URL + "/v1/chat/completions", {
  method: "POST", redirect: "error", signal: AbortSignal.timeout(60000),
  headers: { "Content-Type": "application/json", Authorization: "Bearer " + QWEN_API_KEY },
  body: JSON.stringify({ model: "qwen2.5:1.5b", messages: [{role:"user", content:"Hello"}], stream:false })
});
if (!res.ok) throw new Error("Qwen HTTP " + res.status);
console.log((await res.json()).choices[0].message.content);
```

## 4. Đo và xử lý lỗi

- Đo bằng đồng hồ đơn điệu. TTFT tính từ lúc gửi đến đoạn content đầu tiên khác rỗng. Với Ollama, lấy eval_count × 10⁹ / eval_duration khi thời lượng trả bằng ns và lớn hơn 0. Thiếu số liệu ghi null. Tách thời gian proxy và thời gian toàn luồng nếu đo được.
- 401/403 kiểm tra quyền và model. 404 kiểm tra route. Với 429, 5xx hoặc timeout, lưu mã lỗi và thời gian, không thực thi tool từ JSON dở dang. Gửi lại cùng request_id khi chưa rõ trạng thái ghi.
- Trace chỉ ghi mã lỗi đã chuẩn hóa, trạng thái và số đo. Không ghi URL riêng, headers hay body lỗi thô. Đối chiếu [hợp đồng UI](DESIGN_SYSTEM.md).
