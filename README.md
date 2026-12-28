# Resident Guardrails Agent

Dự án thực tập của **Nhóm 5**, gồm Hồ Trọng Nghĩa (leader) và Nguyễn Thanh Liêm.

## Mục tiêu

Xây dựng prototype AI agent hỗ trợ cư dân với dữ liệu mô phỏng, dùng Qwen2.5-1.5B-Instruct. Đánh giá các lớp guardrails theo an toàn hành động, độ chính xác, từ chối nhầm và độ trễ qua ON/OFF và ablation.

Đây là prototype nghiên cứu độc lập. Nhóm mô phỏng workflow và dữ liệu, không kết nối hệ thống nội bộ.

## Kế hoạch

- [Kế hoạch 5 tuần](docs/ke-hoach-5-tuan.pdf)
- [Kế hoạch chi tiết tuần 1](docs/ke-hoach-chi-tiet-tuan-1.pdf)

## Trạng thái

Tuần 1 đang được chuẩn bị. Chưa có mã ứng dụng hoặc kết quả benchmark trong repository.

## Tài liệu triển khai

- [Quy ước nhóm](rule.md) và [hướng dẫn coding agent](agent.md)
- [Kế hoạch tổng thể](docs/PLAN.md) và kế hoạch tuần 1 của [Nghĩa](docs/WEEK_1_NGHIA.md) và [Liêm](docs/WEEK_1_LIEM.md)
- [Design system, API và trace](docs/DESIGN_SYSTEM.md)

## Tài liệu tích hợp

- [Kết nối QwenAPI từ backend](docs/QWENAPI_GUIDE.md)
- [Hợp đồng ticket, bốn tool, trace và cách chấm](docs/contracts/dataset-trace-tool_schema.md)
- [JSON Schema](docs/contracts/dataset.schema.json) và [5 ca mẫu](docs/contracts/examples.jsonl)

Agent phân loại form cư dân thành execute, ask, hitl hoặc reject. Một lượt execute có thể thực hiện hai hành động trong một giao dịch giả lập. UI dùng trace chi tiết, bộ chấm xuất tám trường cho từng lượt.
