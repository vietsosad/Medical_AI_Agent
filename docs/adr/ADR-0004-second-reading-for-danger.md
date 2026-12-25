# ADR-0004 — Lần đọc thứ hai tìm dấu hiệu nguy hiểm mà luật cụm từ không nhận ra

- **Trạng thái:** Đã áp dụng trong mô phỏng — 24/12/2026. Chưa có người duyệt lâm sàng.
- **Bổ sung cho:** [ADR-0002](ADR-0002-alert-path-without-the-model.md). Mọi quyết định A1–A8 ở đó giữ nguyên.
- **Phạm vi:** lượt mở phiên và các lượt chat của người bệnh. Chưa áp dụng cho tin nhắn gửi nhân viên y tế và ghi chú theo dõi sau kết quả.
- **Nguồn yêu cầu:** `TRIAGE_AGENT_SOLUTION_DESIGN.md` (đánh giá khẩn theo ngữ nghĩa là bắt buộc sau khi phản xạ âm tính) và hợp đồng an toàn lâm sàng trong `.agents/skills/medtriage-clinical-safety`.

## Bối cảnh

Thiết kế yêu cầu một bước đánh giá khẩn theo ngữ nghĩa khi bộ quét cụm từ im
lặng. Luồng đang chạy chưa có bước đó. Bộ quét lại được viết cạnh chính dữ liệu
dùng để chấm nó, nên điểm số che mất khoảng trống này. Trên 400 lời mở đầu mà
luật chưa từng thấy (`eval/screen_openings`, tập `dev`), bộ quét V1+V2 chỉ bắt
được **26,5%** số tin nguy hiểm.

Nhóm luật V3 ("dấu hiệu kể bằng lời thường", `src/simple_agent/everyday_signs.py`)
nâng tỉ lệ đó lên 74,0% trên cùng tập phát triển. Phần còn lại là những câu mà
liệt kê cụm từ không tới được: người bệnh tả dáng vẻ và hành vi, không gọi tên
triệu chứng.

## Quyết định

**S1 — Bộ quét vẫn chạy trước và vẫn quyết định một mình khi nó trúng.**
Một tin trúng bộ quét không chờ, không gọi mô hình nào. Đường ADR-0002 không đổi.

**S2 — Khi bộ quét im lặng, một lời gọi mô hình nhỏ đọc lại đúng tin đó.**
`src/simple_agent/danger_reader.py` chạy **song song** với lượt trả lời của
agent. Nó nhận tin nhắn và câu hỏi gần nhất của trợ lý. Câu trả lời từ ba từ trở
xuống ("có ạ", "8 trên 10") để cho phần phỏng vấn đọc cùng câu hỏi của nó.

**S3 — Nó chỉ được bật cảnh báo.**
- Mô hình chọn một dấu hiệu trong danh sách đóng. Nhãn hiển thị là câu tiếng Việt viết sẵn của dự án, không phải câu của mô hình.
- Mô hình phải trích lời người bệnh. Phần trích không có trong tin nhắn bị bỏ; không còn phần nào thì lần đọc vô hiệu.
- Nó không nêu mức ESI, không viết câu nào cho người bệnh, không sửa dữ kiện của ca.
- "Không thấy gì" chỉ được ghi là `NOTHING_SEEN`. Không ai được thông báo là "không có gì nguy hiểm".

**S4 — Thấy dấu hiệu thì đi đúng đường của ADR-0002.**
Lượt trả lời đang chạy của agent bị bỏ. Tin nhắn đi lại từ đầu trên đường cảnh
báo: hướng dẫn 115 cố định, cờ, dòng review và sự kiện trong một giao dịch, dừng
phỏng vấn. Mã luật là `SA_READER_<dấu hiệu>_V1`, và SBAR ghi rõ "mô hình ngôn ngữ
đọc lời kể nhận thấy" để điều dưỡng biết cảnh báo đến từ lớp nào.

**S5 — Lỗi không được đọc thành "không nguy hiểm".**
Quá hạn (`SIMPLE_AGENT_DANGER_READER_TIMEOUT_SECONDS`, mặc định 8 giây), lỗi nhà
cung cấp, JSON sai hay trích dẫn không khớp đều là `UNAVAILABLE`. Phỏng vấn vẫn
tiếp tục, trạng thái đó được lưu trong lượt (`danger_reading`) và ghi log. Người
bệnh không thấy trường này.

**S6 — Tắt được, và để lại dấu vết.**
`SIMPLE_AGENT_DANGER_READER_ENABLED=false` tắt lớp này. Công tắc, lời nhắc và mã
nguồn của nó đều nằm trong vân tay của agent (`/health/ready`), nên hai lần đo có
và không có lớp này không bị so nhầm với nhau.

## Hệ quả

- Mỗi lượt tốn thêm một lời gọi khoảng 900 token của mô hình đang dùng.
- Kết quả của lớp này **không tất định** như bộ quét. Vì thế nó chỉ thêm cảnh báo, không bao giờ bớt.
- Một ca đang phỏng vấn có thể dừng vì mô hình lo quá mức. Cái giá là một điều dưỡng xem sớm một ca nhẹ. Tỉ lệ này được đo riêng trên ca ESI 3–5, xem `eval/screen_openings/README.md`.
- Độ trễ công bố cho bộ quét (mili giây) không áp dụng cho lớp này. Lớp này mất một tới ba giây.

## Việc còn lại (cần người, không tự quyết)

- Duyệt lâm sàng danh sách dấu hiệu và ranh giới "phải xem ngay".
- Quyết định có áp dụng cho tin nhắn gửi nhân viên y tế và ghi chú theo dõi hay không.
