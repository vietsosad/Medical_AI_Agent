# ADR-0005 — Chốt mức trên mọi tiêu chí, tìm kiếm chỉ chọn câu hỏi

- **Trạng thái:** Đã áp dụng trong mô phỏng — 24/12/2026. Chưa có người duyệt lâm sàng.
- **Phạm vi:** bước B (luật tất định) của agent phỏng vấn, số nguồn lực do điều dưỡng nhập, bản ghi căn cứ và phiếu SBAR.
- **Không đổi:** người chốt mức cuối cùng vẫn là điều dưỡng. Mô hình ngôn ngữ vẫn không tham gia chọn mức.

## Bối cảnh

Kho có 1.711 tiêu chí ESI. Trước đây mỗi lượt agent tìm 8 tiêu chí gần nghĩa nhất
với bệnh cảnh, rồi chỉ xét mức trên những tiêu chí từng tìm thấy cộng ba nhóm chung.
Một tiêu chí đã đủ điều kiện mà tìm kiếm không đưa lên thì không được xét.

Lỗi này đã xảy ra ba lần, mỗi lần được vá bằng một nhóm "luôn xét" mới:

| Ngày | Người bệnh kể | Tiêu chí bị bỏ qua |
|---|---|---|
| 28/08/2026 | "tôi bị đau tay" | luật ESI 4 chung |
| 16/09/2026 | SpO2 78, thở 42 lần/phút | ba tiêu chí ESI 1, ca ra ESI 2 |
| 06/11/2026 | câu trả lời về tự hại | tiêu chí ESI 2 về an toàn bản thân |

Ngoài ba nhóm đó lỗi vẫn còn. "Nôn ra máu" một mình đã đủ ESI 2, nhưng chỉ được
chốt nếu tìm kiếm tình cờ đưa đúng tiêu chí ấy lên. Phép đo cũ không thấy lỗi này vì
nó xét hết kho, tức là đo một thứ khác với thứ đang chạy.

## Quyết định

**E1 — Mức được chốt trên mọi tiêu chí mà dữ kiện của ca chạm tới.**
`decision.py: criteria_about` lấy các tiêu chí có ít nhất một điều kiện nói về một dữ
kiện đã biết. Tiêu chí không có điều kiện nào đã biết thì không thể đủ, nên kết quả
giống hệt xét cả kho. Có kiểm thử giữ tính chất này.

**E2 — Tìm kiếm chỉ quyết định hỏi gì tiếp theo.**
Những tiêu chí tìm được vẫn xếp thứ tự câu hỏi như cũ. Chúng không còn tiếng nói
trong mức ESI.

**E3 — Bản ghi căn cứ trích đúng tiêu chí đã quyết định**, dù tìm kiếm có thấy nó hay không.

**E4 — Sinh hiệu nguy hiểm cũng được chờ số nguồn lực.**
Điểm quyết định C của ESI nâng ca lên mức 2 khi sinh hiệu ngoài ngưỡng và cần từ hai
loại nguồn lực. Trước đây chỉ tiêu chí ESI 3–5 mới làm hiện ô nhập số nguồn lực, nên
một người 68 tuổi sốt, thở 22 lần/phút không có đường lên ESI 2. Nay có.

**E5 — Căn cứ được trích phải nói về đúng than phiền của ca.**
Vài chục tiêu chí nêu tên một than phiền trong câu chữ nhưng không kiểm tra nó: "đau
bụng nhẹ, chỉ cần một nguồn lực" chỉ đòi đau ≤ 4 và một nguồn lực, nên một ca đứt tay
cũng đủ. Mức vẫn đúng, vì tiêu chí ESI 4 chung cho cùng kết quả, nhưng căn cứ thì lạc
đề. `criterion_scope.py` ghi mỗi tiêu chí như vậy viết cho than phiền nào.

- Tiêu chí viết cho than phiền khác không được trích khi còn tiêu chí khác chứng minh mức đó.
- Nếu không còn tiêu chí nào khác, mức vẫn giữ và phiếu SBAR nói rõ tiêu chí ấy viết cho ai.
- Bảng này không bao giờ bỏ một mức. Ca không có mức sẽ đứng cuối hàng đợi, nên bỏ đi là
  làm người bệnh chờ lâu hơn chỉ vì một câu chữ.
- Người đọc và lập bảng là lập trình viên, chưa có người lâm sàng duyệt.

## Kết quả đo

`python -m eval.decision_replay`, trên 506 ca có nhãn của `eval/generated_mock_v2`,
dùng dữ kiện chuẩn đã có cấu trúc
([kết quả đầy đủ](../../eval/results/decision_20261224.json)):

| Cách chốt | Khớp nhãn | Chưa ra mức | Khẩn hơn nhãn | Nhẹ hơn nhãn |
|---|---|---|---|---|
| Chỉ xét tiêu chí tìm được (cũ) | 404 (79,8%) | 99 | 0 | 3 |
| Mọi tiêu chí, chỉ lời khai | 459 (90,7%) | 47 | 0 | 0 |
| Thêm số nguồn lực điều dưỡng nhập | 499 (98,6%) | 7 | 0 | 0 |

Kho đang chạy trên web là bản phát hành sau, đã gộp năm dữ kiện và đổi cách ghi 75 tiêu
chí. `python -m eval.decision_shipped` tính lại nhãn trên chính kho đó: 590/590 nhãn giữ
nguyên, và agent cho cùng kết quả 459 rồi 499 trên 506
([kết quả](../../eval/results/decision_shipped_20261224.json)).

Trong 499 ca có mức, 130 ca có ít nhất một tiêu chí viết cho than phiền khác. Sau E5 còn
10 ca phải trích tiêu chí như vậy vì không có tiêu chí nào khác, và phiếu của các ca đó có
ghi chú.

Nhãn được tính từ chính kho tiêu chí bằng một bản cài đặt độc lập. Con số này nói
rằng máy áp dụng đúng tiêu chí, không nói tiêu chí đúng về lâm sàng. Bảy ca còn lại
là than phiền nhẹ mà tiêu chí duy nhất là chính số nguồn lực; điều dưỡng tự chốt.

## Hệ quả

- Mỗi lần chốt đọc khoảng 280 tiêu chí thay vì khoảng 100. Trên máy phát triển, p95 là 2,7 ms.
- Phỏng vấn dừng sớm hơn khi một tiêu chí ESI 1–2 đã đủ. Khi mô phỏng 350 ca với ba thứ
  tự kể, 19 trên 1.050 lượt dừng ở ESI 2 trước khi chi tiết đủ ESI 1 được kể ra. Cách
  cũ có 13 lượt như vậy. Đổi lại, số lượt không ra mức giảm từ 252 xuống 138.
- Một dữ kiện bị trích sai có nhiều cơ hội khớp tiêu chí hơn. Người bệnh vẫn xác nhận bản
  tóm tắt trước khi ca kết thúc, và điều dưỡng vẫn là người chốt.
- `DECISION_POLICY_VERSION` đổi thành `2026-12-24.every-criterion`. Bản ghi của ca cũ giữ nguyên.
