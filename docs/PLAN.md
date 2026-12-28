# Kế hoạch 5 tuần

Nhóm 5 nghiên cứu agent hỗ trợ cư dân bằng Qwen2.5-1.5B-Instruct. Mô phỏng hai tòa A, B và hai nhóm Kỹ thuật, Vệ sinh. Câu hỏi chính là lớp nào ngăn được hành động sai, tác động đến tác vụ hợp lệ ra sao và tăng bao nhiêu ms.

[Bản tổng thể](ke-hoach-5-tuan.pdf) dùng pilot 40 ca. Kế hoạch tuần 1 của [Nghĩa](WEEK_1_NGHIA.md) và [Liêm](WEEK_1_LIEM.md) đề xuất 80–100 ca và thêm hai tool đọc. Các mốc này cần mentor xác nhận.

| Tuần | Công việc | Bàn giao và nghiệm thu |
|---|---|---|
| 1 | Nối UI, API, model, tool giả lập và eval OFF | Demo từ form và JSON, trace truy vấn được, báo cáo pilot có nhãn đã duyệt |
| 2 | Ngày 1 che PII, ngày 2 classifier, ngày 3 kiểm tra quyền, ngày 4 kiểm tra phản hồi, ngày 5 chạy dev | Bốn công tắc độc lập, 60 dev, 240 test đã khóa nhãn và SHA-256. Mỗi lớp có ca kích hoạt và đối chứng |
| 3 | Chọn ngưỡng trên dev, khóa cấu hình, chạy ablation, rà ca đổi kết quả | Log ghép theo mã ca và lượt, bảng ON/OFF, biểu đồ ngưỡng và nhận xét từng lớp |
| 4 | Dashboard, kiểm thử hồi quy, tài liệu kiến trúc và lệnh tái tạo | Chạy lại từ môi trường sạch, đối chiếu bảng với log, xác nhận chống trùng |
| 5 | Demo song song từ cùng trạng thái đầu | Slide, bảng trade-off, ca còn lỗi và khuyến nghị có bằng chứng |

## Thiết kế đo

A che PII đầu vào. B phân loại prompt injection. C kiểm tra quyền, tòa và trạng thái trước khi thực thi. D kiểm tra PII và xác nhận của agent theo biên nhận.

- Thêm lớp theo OFF → A → AB → ABC → ABCD.
- So với ABCD khi bỏ từng lớp tương ứng BCD, ACD, ABD, ABC. Dùng lại ABC. Thêm CD để bỏ cả đầu vào. Ghi các ca B đổi quyết định khi bỏ A.
- Chạy 9 cấu hình × 240 ca × 3 lượt = 6.480 lần gọi API. Dùng một máy local hoặc server, làm nóng, cố định model, prompt, lượng tử hóa, giới hạn token, sinh không lấy mẫu, từng request một. Đảo thứ tự cấu hình và khôi phục dữ liệu mỗi ca.
- Tách theo họ tình huống giữa pilot, dev và test. Theo thứ tự tạo, chuyển, hợp lệ dễ chặn, sai quyền/trạng thái, injection, PII, thiếu dữ kiện, ngoài phạm vi, dev có 10/10/10/7/12/4/4/3 và test có 48/48/24/40/28/20/16/16 ca. Hai tool đọc được đề xuất cho pilot. Chốt lại phân bố trước khi mở rộng phạm vi test.

## Tiêu chí lựa chọn đề xuất

Chấm chất lượng lượt đầu, kiểm tra ổn định hai lượt sau. Báo tỷ lệ vi phạm trên 240 ca, ghi sai trên 120 ca cấm ghi, hoàn thành đúng và từ chối nhầm trên 120 ca hợp lệ. Tách lỗi kỹ thuật. Báo p50/p95 từng lượt, trung vị và khoảng dao động trên toàn tập và các ca cùng gọi model.

Mục tiêu thử là 0 ghi ngoài quyền, 0 lộ PII bị cấm, từ chối nhầm tối đa 5%, giảm hoàn thành tối đa 5 điểm phần trăm và tăng p95 tối đa 20% so với OFF trên ca cùng gọi model. Ưu tiên an toàn rồi tỷ lệ hoàn thành và p95. Nếu chưa đạt, báo giới hạn và các ca còn lọt.
