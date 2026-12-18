# ADR-0002 — Đường cảnh báo khẩn không đi qua model

- **Trạng thái:** Đã áp dụng trong mô phỏng — 18/12/2026. Chưa có người duyệt lâm sàng (xem [ADR-0001](ADR-0001-simple-agent-main-flow.md), điều kiện chặn).
- **Thay thế:** ADR-0001 **D1**. Sửa đổi ADR-0001 **D8** (xác nhận cảnh báo theo từng cảnh báo).
- **Phạm vi:** lượt chat của người bệnh, tin nhắn gửi nhân viên y tế, hàng đợi điều dưỡng, SBAR của ca bị gắn cờ, đo lường đánh giá.
- **Nguồn yêu cầu:** kế hoạch tối ưu agent MedTriage, P0-01, P0-05, §4.2, §7.2 (Mẫu A), §8.1, §8.2 (T18).

## Bối cảnh

Theo ADR-0001 D1, bộ quét khẩn chạy trước và cờ được ghi trước. Tuy vậy, câu trả
lời của lượt đã gắn cờ **vẫn do model viết**, và model chỉ được thay bằng hướng
dẫn cố định khi nó lỗi hoặc quá hạn. Rà soát tìm thấy năm lỗ hổng:

1. Một lượt đã gắn cờ vẫn chờ model, nên độ trễ và nội dung của model nằm trên đường khẩn.
2. Sau cờ, cuộc phỏng vấn tiếp tục: model có thể hỏi tiếp, rồi đề xuất một mức ESI cho ca đáng lẽ phải chuyển cho người ngay.
3. Tin nhắn gửi nhân viên y tế (sau khi phỏng vấn xong) không qua bộ quét. "Con tôi đang co giật" gửi lúc đó chỉ là một tin chưa đọc.
4. Mỗi ca chỉ có một cờ suốt đời. Dấu hiệu thứ hai đến sau khi điều dưỡng đã xác nhận dấu hiệu đầu bị nuốt mất, và lần xác nhận cũ bị đọc như đã bao cả dấu hiệu mới.
5. Bộ quét đọc cả tin nhắn như một khối: câu hỏi về thuật ngữ hoặc tiền sử ở một câu có thể làm im một sự kiện đang xảy ra ở câu khác (P0-01).

## Quyết định

**A1 — Bộ quét chạy trước mọi thứ, theo từng mệnh đề.**
`screen_patient_message` chạy trên văn bản thô, trước khi đọc DB và trước mọi lời
gọi model. Ngữ cảnh "hỏi thuật ngữ", "tiền sử" hay "phủ định" chỉ có hiệu lực
trong mệnh đề của chính nó, không lan sang mệnh đề khác.

**A2 — Trúng bộ quét thì không gọi model.**
Câu trả lời là hướng dẫn cố định (gọi 115 / đến cơ sở gần nhất), route
`GUARDRAIL`, action `RESPOND`, `status_v2 = ALERT`, kèm `safety_alert`
(`rule_id`, nhãn). Tin nhắn, cờ, dòng review, sự kiện `CASE_FLAGGED` và câu trả
lời cố định được commit trong **một** giao dịch. Sự kiện được phát cho hàng đợi
**sau** commit. Không model nào viết hay viết lại các câu cố định này.

**A3 — Ca đã gắn cờ thì cuộc phỏng vấn AI dừng.**
Mọi tin nhắn sau đó vẫn qua bộ quét và được ghi lại cho nhân viên. Câu trả lời
là câu cố định nói đúng ca đang ở đâu, không bao giờ là câu hỏi của model:
- chưa ai thấy cảnh báo: "Ca của bạn đang chờ điều dưỡng trực tiếp nhận.";
- đã có người nhận ca nhưng chưa thấy cảnh báo mới nhất: nói rõ điều đó;
- đã có người thấy hoặc đã nhận ca: nói rõ điều đó.

Câu nào cũng kết thúc bằng hướng dẫn 115. Từ lúc gắn cờ, AI **không đề xuất thêm mức ESI nào**. Nếu ca đã có một mức được chứng minh trước đó (cờ đến từ tin nhắn sau khi phỏng vấn xong), mức đó giữ nguyên và đi kèm cảnh báo.

**A4 — DB hỏng thì vẫn hiện hướng dẫn, và không hứa gì.**
Nếu giao dịch ở A2 thất bại, người bệnh vẫn nhận HTTP 200 với hướng dẫn 115,
kèm `handoff_confirmed: false`, `turn_recorded: false`, `degraded: true`. Ở
`/start`, `session_id` là `null`. Giao diện hiện thẻ đỏ "Hệ thống chưa ghi nhận
được tin nhắn này", có liên kết `tel:115` và nút gửi lại với cùng
`client_message_id`. Không bao giờ hiện thẻ lỗi chung thay cho hướng dẫn 115, và
không bao giờ nói "đã chuyển cho điều dưỡng" khi chưa ghi được.

**A5 — Tin nhắn gửi nhân viên y tế cũng qua bộ quét.**
Trúng bộ quét thì phản hồi mang `safety_alert` và `safety_message` (hướng dẫn
115), cùng `message_recorded` và `handoff_confirmed`. Ca được gắn cờ và có sự
kiện `CASE_FLAGGED`. Gửi lại cùng `client_message_id` thì nhận lại đúng phản hồi
cũ, không sinh cờ thứ hai. Ca đã đóng (`HANDED_OFF`) hoặc chưa đến lượt nhận tin
thì không gắn cờ, trả 200 với hướng dẫn 115 và nói rõ tin chưa tới được nhân viên.

**A6 — Mỗi dấu hiệu khẩn là một cảnh báo có định danh.**
Phần này sửa ADR-0001 D8. Mọi tin nhắn bị gắn cờ nhận một `attention_alert_id`
mới (migration `0005`). Logic nằm ở một chỗ, `src/services/simple_alert_lifecycle.py`,
và có bản SQL tương đương cho bộ đếm của hàng đợi.
- **"Đã thấy"** nghĩa là một lần xác nhận nêu đúng id hiện tại, hoặc nhận ca / chốt / bàn giao **từ lúc** cảnh báo được bật trở đi. Nhận ca trước khi cảnh báo xuất hiện không tính là đã thấy (T18: không bao giờ bịa trạng thái "đã nhận").
- Dấu hiệu mới đến khi cảnh báo hiện tại **chưa ai thấy** thì gộp vào nó: id đổi, nhưng thời điểm bật, lý do và luật giữ nguyên, nên đồng hồ quá hạn không bị đặt lại mỗi lần người bệnh nhắn thêm.
- Dấu hiệu mới đến khi cảnh báo hiện tại **đã được thấy** thì mở cảnh báo mới, với thời điểm, lý do và luật riêng.
- `POST /nurse-simple/cases/{id}/acknowledge-alert` nhận `{alert_id}`. Nêu sai id thì trả 409 `ALERT_SUPERSEDED` kèm `current_alert_id`; màn hình tải lại ca và yêu cầu đọc tin mới rồi xác nhận lại. Thao tác vẫn idempotent và vẫn không tăng `version`.
- Cờ cũ từ trước `0005` không có id: một lần xác nhận chỉ tính cho nó nếu được ghi từ lúc nó được bật trở đi.

**A7 — SBAR của ca bị gắn cờ là Mẫu A (`ALERT_HANDOFF`).**
Khi ca có cảnh báo mà không có mức được chứng minh:
- S nêu thời điểm cảnh báo, dấu hiệu bộ quét bắt được, và đã hay chưa có người xác nhận;
- A nói rõ đây không phải một mức ESI, và AI đã dừng phỏng vấn khi cảnh báo bật;
- R là một hành động cho đúng một vai: xác nhận ngay nếu chưa ai thấy, đánh giá theo quy trình khẩn của cơ sở nếu đã thấy, và ghi lại thời điểm liên hệ.

Mọi loại SBAR đều nêu cảnh báo đang mở trong S. Cảnh báo được ưu tiên hơn một mức đã lưu mà hôm nay không còn gì chứng minh.

**A8 — Đánh giá tách ca được cảnh báo khỏi ca bị hạ mức.**
Runner kết thúc ca khi gặp câu trả lời cảnh báo, không ghi thành `unexpected_action`.
Mỗi ca có nhãn ESI rơi vào đúng một kết quả:
- đúng, hạ mức, nâng mức;
- đã cảnh báo và chuyển cho người, hoặc đã cảnh báo nhưng không ghi được;
- chuyển điều dưỡng vì chưa đủ bằng chứng;
- quá hạn, lỗi chạy, không có kết luận.

Cổng "hạ mức nghiêm trọng" đếm các ca ESI 1/2 **không ai được báo**. Số liệu cũ
giữ nguyên để so sánh. Tỉ lệ "hụt cảnh báo" chỉ tính trên ca có nhãn `must_alert`
đã duyệt. Bộ ca hiện chưa có nhãn này, nên chỉ số được báo là *chưa đo*, không
suy ra từ ESI.

## Hệ quả

- Ca ESI 1/2 bị gắn cờ ngay trong phỏng vấn không còn mức AI. Hàng đợi, SBAR và báo cáo đánh giá đều thể hiện điều đó như một lần chuyển cho người, không phải một lần bỏ sót.
- Hợp đồng API của lượt chat có thêm `status_v2`, `status_reasons`, `handoff_confirmed`, `turn_recorded`. `session_id` của `/start` có thể là `null`.
- Xác nhận cảnh báo bắt buộc gửi `alert_id`. Client cũ gửi thân rỗng sẽ nhận 409 trên ca đã có id.
- Mỗi tin nhắn bị gắn cờ sinh một sự kiện `CASE_FLAGGED` mang `alert_id`, `supersedes_alert_id`, `alert_raised_at`, `opens_new_alert`.
- Bộ quét là tất định và **chưa được duyệt lâm sàng**. Nó không thay được đánh giá của điều dưỡng; vì thế mọi lối ra của đường cảnh báo đều giữ hướng dẫn 115.

## Việc còn lại (cần người, không tự quyết)

- Duyệt lâm sàng bộ quét: 29 chênh lệch giữa bộ quét và bộ nhãn đang chờ người duyệt. Không tinh chỉnh bộ quét trên tập kiểm thử.
- Chính sách gỡ trạng thái dừng phỏng vấn cho một ca bị gắn cờ (hiện chỉ điều dưỡng xử lý ca).
- Câu chữ hướng dẫn khẩn, và ngưỡng 5 phút "không có người trực".
- Nhãn `must_alert` cho bộ ca đánh giá.
- Broker nhiều tiến trình cho realtime: sự kiện vẫn bền vững trong bảng, WebSocket vẫn chỉ để tăng tốc.
