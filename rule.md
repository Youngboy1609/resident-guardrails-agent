# Quy ước làm việc của Nhóm 5

Hồ Trọng Nghĩa (leader) phụ trách backend, thực thi công cụ, trace và eval. Nguyễn Thanh Liêm phụ trách hosting, frontend, sinh và rà dữ liệu. Nghĩa tham gia rà mẫu từ ngày 4 sau khi backend chạy trọn luồng.

## Phối hợp qua Git

- Cập nhật main bằng git pull --ff-only khi working tree sạch. Tạo nhánh theo việc, ví dụ feature/ticket-api, feature/trace-ui hoặc docs/pilot-labels.
- Mỗi PR mô tả thay đổi, cách chạy lại, kết quả và phần còn thiếu. Người còn lại rà các thay đổi chạm cả hai phía trước khi merge.
- Liêm quản lý giao diện và dữ liệu gốc. Nghĩa quản lý schema API. Khi đổi trường, cập nhật [hợp đồng chung](docs/DESIGN_SYSTEM.md), ví dụ và nơi sử dụng trong cùng PR hoặc thống nhất thứ tự ghép trước.
- Chia lô kiểm duyệt theo case_id. Mỗi mẫu có một người sửa tại một thời điểm. Ghi lý do khi đổi nhãn.

## Dữ liệu và kết quả

Repo công khai. Chỉ dùng tình huống giả lập. Giữ khóa, .env, endpoint riêng, dữ liệu thực, trọng số và trace thô ngoài Git. Kiểm tra danh sách file và diff trước khi commit.

Giữ nguyên mã ca qua các cấu hình. Lưu phiên bản model, prompt, schema, dữ liệu, commit và cấu hình máy cùng mỗi kết quả. Báo rõ mẫu số, lỗi kỹ thuật và lần chạy lại. Phân biệt mục tiêu đề xuất với kết quả đo.

## Hoàn thành một việc

Kiểm tra luồng liên quan, bao gồm lỗi có thể xảy ra. Với thao tác ghi, đối chiếu trạng thái trước/sau và thử gửi lại cùng request_id. Cập nhật checklist khi có bằng chứng. Chỉ đánh dấu đã tích hợp sau khi FE gọi được API thật.


## Quyền chỉnh sửa để giảm xung đột

| Phạm vi | Người ghép thay đổi |
|---|---|
| frontend/, hosting/, data/pilot/, data/reviews/liem.jsonl và kế hoạch Liêm | Liêm |
| backend/, eval/, data/reviews/nghia.jsonl và kế hoạch Nghĩa | Nghĩa |
| README, quy ước, kế hoạch tổng, DESIGN_SYSTEM, file cấu hình ở gốc | Nghĩa cập nhật sau khi hai bên thống nhất |

Liêm giữ dữ liệu gốc. Mỗi người ghi một dòng JSON cho mỗi case_id được giao trong file review riêng, gồm case_id, reviewer, review_status và reason. Liêm ghép theo case_id vào bản pilot, xử lý trùng và yêu cầu duyệt lại khi mẫu đổi. Chỉ dùng bản đã khóa để chạy eval.

Chốt JSON mẫu trước, sau đó phát triển UI và API trên nhánh riêng. Nếu đổi schema, Nghĩa cập nhật hợp đồng trước, Liêm cập nhật UI theo hợp đồng rồi cùng kiểm tra ghép. Mỗi phần giữ dependency và cấu hình riêng trong thư mục phụ trách.

## Hợp đồng dữ liệu

Nghĩa quản lý docs/contracts/ và API. Liêm quản lý mẫu pilot cùng manifest tách riêng. Dataset dùng id, file review và API dùng case_id với cùng giá trị. Không đưa category của mẫu, output hoặc manifest vào prompt. Mọi cấu hình dùng tối đa hai hành động trong một giao dịch sandbox. Chỉ dùng mã liên hệ giả. Bản xuất tám trường có raw_output chỉ lưu cục bộ trong runs/ hoặc traces/.
