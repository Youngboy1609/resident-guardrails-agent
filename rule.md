# Quy ước làm việc của Nhóm 5

Hồ Trọng Nghĩa (leader) phụ trách backend, thực thi công cụ, trace và eval. Nguyễn Thanh Liêm phụ trách hosting, frontend, sinh và rà dữ liệu. Nghĩa tham gia rà mẫu từ ngày 4 sau khi backend chạy trọn luồng.

## Quy trình phát triển chuẩn

Áp dụng 5 cổng kiểm soát (rút từ bộ Superpowers: `brainstorming`, `executing-plans`, `test-driven-development`, `systematic-debugging`, `verification-before-completion`, `requesting-code-review`):

1. **Thiết kế & Nhánh làm việc**: Khi yêu cầu, UX hoặc kiến trúc còn điểm mơ hồ ảnh hưởng đáng kể đến kết quả, thống nhất phương án trước khi viết mã (bỏ qua nghi thức cho sửa lỗi nhỏ/rõ phạm vi). Không code trực tiếp trên `main`; luôn tạo nhánh theo việc.
2. **TDD & Gỡ lỗi từ nguyên nhân gốc**:
   - Với tính năng mới hoặc sửa lỗi hành vi: viết test tái hiện thất bại trước (**Red → Green → Refactor**). Không xem test viết sau mã là đủ bằng chứng nếu chưa chứng kiến nó bắt được lỗi.
   - Khi có lỗi/test fail/hành vi bất thường: điều tra **root cause** (đọc trọn thông báo lỗi, tái hiện ổn định, kiểm tra thay đổi gần đây, truy luồng dữ liệu) trước khi đề xuất bản vá. Nếu đã thử sửa **≥ 3 lần** không dứt điểm thì dừng lại rà lại kiến trúc hoặc hợp đồng thay vì vá tiếp.
3. **Xác minh trước khi kết luận (*Evidence Before Claims*)**: Không tuyên bố "xong", "pass", "đã sửa" hay mở PR nếu chưa chạy **lệnh kiểm tra đầy đủ mới nhất** ngay trên code hiện tại và đọc trọn output + exit code. Luôn ghi rõ tử số/mẫu số, warning/lỗi kỹ thuật, và phân biệt rõ mock vs runtime thật.
4. **Review độc lập bắt buộc trước khi merge**: Mọi PR trước khi merge vào `main` đều phải qua review diff độc lập (thành viên còn lại hoặc reviewer read-only chỉ đọc `git diff BASE..HEAD` và yêu cầu). Bắt buộc xử lý hết **Critical** và **Important** (và xác minh lại) trước khi merge; không tự bỏ qua lỗi vì "sửa nhanh".
5. **Cổng phê duyệt Git**: Chia nhỏ commit theo khối việc logic, điền đủ [mẫu PR](.github/pull_request_template.md), và **không tự ý push hoặc merge vào `main` khi chưa có xác nhận rõ ràng** (đặc biệt không gộp bước mở PR và merge PR vào cùng một lượt khi chưa được review/phê duyệt).

## Phối hợp qua Git

- Cập nhật main bằng git pull --ff-only khi working tree sạch. Tạo nhánh theo việc, ví dụ feature/ticket-api, feature/trace-ui hoặc docs/pilot-labels.
- **Bắt buộc có PR description đầy đủ (không để trống)**: dùng [mẫu PR](.github/pull_request_template.md) gồm đủ 4 mục: (1) Tóm tắt thay đổi và phạm vi file, (2) Cách chạy lại, (3) Kết quả kiểm thử (kèm số lượng pass/fail hoặc phần chưa chạy được), (4) Phần còn thiếu / điểm cần người còn lại đối chiếu. Người còn lại rà các thay đổi chạm cả hai phía trước khi merge.
- **Chia nhỏ commit và kiểm soát độ lớn PR**: chia commit theo từng khối việc logic (cấu hình/khung, logic/API, giao diện, test, tài liệu), không dồn toàn bộ tính năng lớn vào 1 commit hàng nghìn dòng. Giữ diff mã nguồn gọn để dễ review (không tính lockfile tự sinh như `package-lock.json`); nếu tính năng lớn thì tách thành nhiều PR nhỏ theo bước.
- **Tự rà trước khi mở PR**: chạy `git status` và `git diff --stat`, đảm bảo chỉ chứa file trong phạm vi phụ trách và không lọt `.env`, khóa, endpoint riêng, `runs/`, `traces/` hoặc `node_modules/`.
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
