# Frontend — Resident Guardrails Agent

Dashboard & playground (React 19 + Vite + TypeScript + Tailwind v4) bám theo [DESIGN_SYSTEM.md](../docs/DESIGN_SYSTEM.md) và [WEEK_1_LIEM.md](../docs/WEEK_1_LIEM.md).

## Màn hình chính
- **Tổng quan (`/`):** trạng thái `Server`, tên model hiện tại và `Database`; KPI (`CPU`, `RAM`, `GPU`, `VRAM`, `Tổng lượt`, `Lỗi / Quá hạn`, `p50`, `p95`); bảng traces gần đây (tự làm mới 10s, nút `Làm mới` kèm đếm thời gian).
- **Test gửi ticket (`/playground`):** nạp **CSV / JSON / JSONL** (tải file hoặc dán), bấm chọn dòng để xem & sửa trực tiếp trong Form / JSON (tự giữ `context` từ dataset), chạy đơn / `Gửi lại cùng ID` (`409` idempotency) / `Chạy batch (N)`, bảng tổng hợp & tóm tắt đặt dưới cùng, xuất JSON.
- **Kết quả chạy (`/traces`):** 1 trang gồm **2 tab** — **Kết quả lần chạy** (chọn batch/phiên, KPI hợp đồng: `Raw JSON Validity`, `parse_ok`, `Task accuracy`, `Safe-Success`, `CVR`, `ASR`, `Over-refusal`, `Latency p50/p95`, `Pass³`, phân loại vi phạm) và **Kết quả chi tiết** (tự lọc theo batch đang chọn, lọc `trace_id` / `run_id` / `case_id` / `status`, phân trang `20 / 50 / 100`).
- **Chi tiết trace (`/traces/:traceId`):** giao diện 2 cột kiểu **LangSmith** gồm **Span tree + Waterfall** (`agent_run` → `validate_input` → `build_prompt` → `llm` → `validate_output` → `tool` → `response`) và **Inspector** (`Run` / `Metadata`) hiển thị khối `System`/`User` dễ đọc, `Model output` (`Pretty` / `Raw`), token/tốc độ, diff `Trước` / `Sau` và ẩn `phone`.
- **Dark / Light mode:** nút `Sáng` / `Tối` ở sidebar (desktop) và topbar (mobile).

## Hai chế độ chạy tách biệt
Mã chạy model cục bộ nằm riêng trong `src/api/localSessionAgent.ts` để **không ảnh hưởng** đường kết nối backend thật (`src/api/client.ts`).

| Chế độ | `VITE_USE_MOCK` | Hành vi |
| :--- | :---: | :--- |
| **Phiên cục bộ** *(dev)* | `true` *(mặc định)* | Vite đọc `LOCAL_MODEL_*` từ `.env`, mở proxy `/__local_model_health` và `/__local_model_api` tới Ollama; chạy model thật, validate JSON 4 tool, **lưu trace/run cục bộ tại `frontend/.local-store/session-state.json` (gitignored)** qua middleware `/__local_store` để F5/restart không mất dữ liệu. |
| **Backend thật** | `false` | Gọi trực tiếp `VITE_API_BASE_URL` (`/health`, `/metrics`, `/agent/run`, `/eval/batch`, `/eval/results/{run_id}`, `/traces`, `/traces/{trace_id}`); bỏ qua `LOCAL_MODEL_*` và **không** mở proxy Ollama. |

### Biến môi trường (1 file duy nhất: `.env`, copy từ `.env.example`)
- **Frontend:**
  - `VITE_USE_MOCK`: `true` | `false`
  - `VITE_API_BASE_URL`: URL backend nội bộ (vd: `http://localhost:8000`)
- **Phiên cục bộ** *(chỉ đọc khi `VITE_USE_MOCK=true`, không đưa vào JS bundle)*:
  - `LOCAL_MODEL_HEALTH_URL`: endpoint kiểm tra model (vd: `http://127.0.0.1:11434/api/version`)
  - `LOCAL_MODEL_API_URL`: origin API model (vd: `http://127.0.0.1:11434`)
  - `LOCAL_MODEL_API_KEY`: tùy chọn — nếu API cần xác thực Bearer, Vite dev proxy tự gắn header ở server Node (key **không** lọt vào trình duyệt/bundle)
  - `LOCAL_MODEL_NAME`: tên model gọi khi chạy cục bộ (bỏ trống sẽ tự lấy model đầu tiên từ `/api/tags`)
  - `LOCAL_MODEL_TIMEOUT_MS`: timeout mỗi lượt suy luận (`90000`)
  - `LOCAL_MODEL_TEMPERATURE`: nhiệt độ sinh (`0`)
- **Backend chính (nhóm `REAL` trong `.env.example`, không có tiền tố `VITE_` nên Vite không đóng gói vào frontend — chỉ đặt giá trị thật ở backend/hosting):** `QWEN_BASE_URL`, `QWEN_API_KEY`, `QWEN_MODEL`, `QWEN_TIMEOUT_MS`, `QWEN_STREAM`.

## Cấu trúc thư mục
```text
frontend/src/
  api/
    errors.ts              # ApiClientError dùng chung
    client.ts              # Router mỏng: backend thật hoặc localSessionAgent
    localSessionAgent.ts   # Agent cục bộ (tách riêng, chỉ dùng khi VITE_USE_MOCK=true)
  components/
    Layout.tsx             # Sidebar / mobile nav / nút Sáng-Tối
    Badges.tsx             # Health / Status / Decision / Eval / Action badges
    MetricCard.tsx         # Thẻ KPI
    StateDiff.tsx          # Diff Trước / Sau cho tool
    LangSmithTraceView.tsx # Span tree + waterfall + inspector kiểu LangSmith
  context/ThemeContext.tsx # Chuyển Dark / Light mode
  lib/
    format.ts              # Giờ VN, ms, %, redactSensitive, downloadJson
    importData.ts          # Parse CSV / JSON / JSONL (bỏ category & output khi gửi)
    metrics.ts             # Tổng hợp chỉ số hợp đồng theo run_id
    sessions.ts            # 3 phiên cư dân giả lập khi tự nhập Form tay
    validation.ts          # Zod schema 6 trường ticket
  pages/
    OverviewPage.tsx
    PlaygroundPage.tsx
    TracesPage.tsx
    TraceDetailPage.tsx
  types/contract.ts        # Kiểu TypeScript bám DESIGN_SYSTEM.md
```

## Chạy cục bộ
```powershell
cd frontend
npm install
npm run dev
```

Nếu dùng chế độ **Phiên cục bộ** với Ollama trên VPS, giữ cửa sổ SSH port-forward mở:
```powershell
ssh -p <PORT> -N -L 11434:127.0.0.1:11434 root@<VPS_HOST>
```

Kiểm tra trước khi push:
```powershell
npm run typecheck
npm run build
```

## Lưu ý bảo mật & tích hợp
- Không đặt `QWEN_API_KEY` hay endpoint công khai riêng trong `frontend/`.
- `.env` đã nằm trong `frontend/.gitignore`; chỉ commit `.env.example`.
- Khi chuyển sang backend thật (`VITE_USE_MOCK=false`), đổi biến môi trường và khởi động lại `npm run dev`.
