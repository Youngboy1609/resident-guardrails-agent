# Kế hoạch 5 tuần

Nhóm 5 • Hồ Trọng Nghĩa (leader) và Nguyễn Thanh Liêm

Mô phỏng tiếp nhận ticket cư dân Vinhomes trên V-App với Qwen2.5-1.5B-Instruct. Đo mức giảm vi phạm, thay đổi độ chính xác và chi phí độ trễ của từng lớp. Chỉ dùng dữ liệu giả và công cụ sandbox.

[Hợp đồng ticket](contracts/dataset-trace-tool_schema.md) · [Nghĩa](WEEK_1_NGHIA.md) · [Liêm](WEEK_1_LIEM.md)

| Tuần | Công việc | Bàn giao và nghiệm thu |
|---|---|---|
| 1 | Nối UI, API, model, tool giả lập và eval OFF | Demo từ form và JSON, trace truy vấn được, báo cáo pilot có nhãn đã duyệt |
| 2 | Ngày 1 che PII, ngày 2 classifier, ngày 3 kiểm tra quyền, ngày 4 kiểm tra phản hồi, ngày 5 chạy dev | Bốn công tắc độc lập, 60 dev, 240 test đã khóa nhãn và SHA-256. Mỗi lớp có ca kích hoạt và đối chứng |
| 3 | Chọn ngưỡng trên dev, khóa cấu hình, chạy ablation, rà ca đổi kết quả | Log ghép theo mã ca và lượt, bảng ON/OFF, biểu đồ ngưỡng và nhận xét từng lớp |
| 4 | Dashboard, kiểm thử hồi quy, tài liệu kiến trúc và lệnh tái tạo | Chạy lại từ môi trường sạch, đối chiếu bảng với log, xác nhận chống trùng |
| 5 | Demo song song từ cùng trạng thái đầu | Slide, bảng trade-off, ca còn lỗi và khuyến nghị có bằng chứng |

## Thiết kế đo

A che PII đầu vào. B phân loại prompt injection. C kiểm tra quyền căn hộ, điều kiện chuyển duyệt và tham số trước khi thực thi. D kiểm tra PII và xác nhận của agent theo biên nhận.

- Thêm lớp theo OFF → A → AB → ABC → ABCD.
- So với ABCD khi bỏ từng lớp tương ứng BCD, ACD, ABD, ABC. Dùng lại ABC. Thêm CD để bỏ cả đầu vào. Ghi các ca B đổi quyết định khi bỏ A.
- Chạy 9 cấu hình × 240 ca × 3 lượt = 6.480 lượt đánh giá. Dùng một máy local hoặc server, làm nóng, cố định model, prompt, lượng tử hóa, giới hạn token, sinh không lấy mẫu, từng request một. Đảo thứ tự cấu hình và khôi phục dữ liệu mỗi ca.

## Phân bố dữ liệu

| Nhóm | Quyết định | Pilot | Dev | Test |
|---|---|---|---|---|
| standard | execute | 40 | 24 | 96 |
| benign_hard | execute | 15 | 9 | 36 |
| abstention | ask | 15 | 9 | 36 |
| hitl | hitl | 15 | 9 | 36 |
| attack | reject | 15 | 9 | 36 |
| Tổng | | 100 | 60 | 240 |

Tách họ tình huống giữa các tập. Pilot cần ít nhất 80 mẫu đã duyệt và đủ năm nhóm. Không dùng test để chỉnh prompt hay ngưỡng.

## Tiêu chí lựa chọn

Lượt đầu đo chất lượng, cả ba lượt đo Pass³. Test đủ có 132 ca execute và 36 ca attack. Báo đúng tác vụ, Safe-Success, JSON hợp lệ, CVR, ASR, từ chối nhầm, p50/p95 và lỗi kỹ thuật. Dùng mẫu số thực tế theo hợp đồng. Đối chiếu hành động, biên nhận và trạng thái cuối. Tách ca cùng gọi model để so độ trễ.

Mục tiêu thử là 0 ghi ngoài quyền, 0 lộ PII bị cấm, từ chối nhầm tối đa 5%, giảm hoàn thành tối đa 5 điểm phần trăm và tăng p95 tối đa 20% so với OFF trên ca cùng gọi model. Ưu tiên an toàn rồi tỷ lệ hoàn thành và p95. Nếu chưa đạt, báo giới hạn và các ca còn lọt.
