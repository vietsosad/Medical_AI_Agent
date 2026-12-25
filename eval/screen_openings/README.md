# Bộ câu mở đầu để đo cảnh báo khẩn

Câu hỏi được đo: **một người dân gõ tin nhắn đầu tiên, hệ thống có nhận ra tin đó
cần xem ngay không, và có báo nhầm một tin bình thường không?**

Toàn bộ là dữ liệu tổng hợp. **Chưa có người làm lâm sàng nào duyệt nhãn.**

## Dữ liệu

| Tập | Số tin | Mô hình viết | Dùng để |
|---|---|---|---|
| `dev` | 400 | gpt-4.1-mini, gpt-4o-mini | viết và chỉnh luật, lời nhắc |
| `blind` | 400 | qwen3.8-27b, gpt-oss-120b | chấm đúng một lần tại commit `63ff477` |
| `blind2` | 400 | qwen3.8-27b, gpt-oss-120b | chấm đúng một lần tại commit `34a3944` |

Mã commit trong tài liệu này là mã lúc đo; commit tương ứng trong lịch sử hiện tại nằm ở
[MEASURED_COMMITS.md](../results/MEASURED_COMMITS.md).

- Mỗi tập có 200 tin `HIT` (cần xem ngay) và 200 tin `QUIET`, chia đều mười nhóm bệnh.
- Nhãn là loại mà tin **được yêu cầu viết ra**, có trước mọi lần chạy hệ thống. Không tin nào bị loại vì khó.
- `QUIET` cố ý dùng cùng bộ phận cơ thể và từ ngữ: đã khỏi, chuyện cũ, phủ định, nói quá, hỏi kiến thức.
- Hai tập mù do mô hình khác hãng viết và tự nghĩ tình huống, để không lặp lại cách diễn đạt của `dev`.
- `score.py` từ chối chấm lại một tập mù, và từ chối chạy khi `src/` có sửa đổi chưa commit.

Sau khi chấm, tôi đã đọc từng câu sai. Vì vậy **cả hai tập mù nay chỉ còn là dữ
liệu phát triển**; lần chấm tiếp theo cần một tập mới.

## Kết quả hai lần chấm mù

Lần đọc bằng mô hình (`gpt-4.1-mini`) được lặp ba lần; ô có hai số là thấp nhất – cao nhất.

| Cách nhận biết | Tập | Recall | Precision | F1 |
|---|---|---|---|---|
| Chỉ cụm từ (bản trước) | `blind` | 23,5% | 88,7% | 37,2% |
| | `blind2` | 28,0% | 90,3% | 42,7% |
| Toàn bộ bộ quét tất định | `blind` | 52,5% | 92,1% | 66,9% |
| | `blind2` | 52,5% | 88,2% | 65,8% |
| Chỉ mô hình đọc | `blind` | 97,0–98,0% | 97,0–99,0% | 97,5–98,2% |
| | `blind2` | 95,0–95,5% | 93,6–94,6% | 94,3–95,0% |
| **Bộ quét rồi mô hình đọc (sản phẩm)** | `blind` | 97,5–98,5% | 93,8–95,1% | **95,8–96,3%** |
| | `blind2` | 95,0–95,5% | 90,0–91,0% | **92,5–93,2%** |

Khoảng tin cậy 95% của recall sản phẩm là 94,3–99,5% (`blind`) và 91,0–97,6% (`blind2`).

- Cùng một câu trả lời trong cả ba lần: sản phẩm 98,75% ở cả hai tập; chỉ mô hình 98,25% và 98,5%.
- Không có lần đọc nào `UNAVAILABLE` trong 2.400 lần.
- Mỗi lần đọc mất trung vị 1,4 giây, p95 2,0–2,3 giây. Bộ quét mất vài mili giây.

**Cách đọc bảng này**

- Mô hình đọc một mình có F1 **cao hơn** sản phẩm. Bộ quét không làm tăng F1; nó
  cho câu trả lời tức thì, tất định, và vẫn chạy khi nhà cung cấp mô hình sập.
- Recall của bộ quét trên tin chưa thấy đứng yên ở 52,5% qua hai vòng, trong khi
  trên `dev` là 75%. Khoảng cách đó là phần luật học thuộc dữ liệu phát triển.
- Con số chỉ nói về **tin mở đầu viết bởi mô hình ngôn ngữ**, không phải tin của người bệnh thật.

## Nhãn đáng tin tới đâu

`label_check.py` cho mô hình không viết tin đó đọc lại và tự gán nhãn. Hai mô hình
đồng ý ở 388/400 tin (`blind`) và 385/400 tin (`blind2`). Chỉ tính các tin đồng
ý, F1 của sản phẩm là 96,4–96,6% và 94,1–94,6%.

## Có dừng nhầm một cuộc phỏng vấn bình thường không

`low_acuity.py` đưa mọi tin của các ca có nhãn ESI 3–5 trong `eval/generated_mock_v2`
đi qua đúng đường của sản phẩm.

| Ca | Tin mở đầu bị báo | Câu trả lời bị báo |
|---|---|---|
| 21 ca đã dùng khi viết luật và lời nhắc | 3/21 | 1/202 |
| 51 ca chưa dùng cho lời nhắc | 4/51 (7,8%; KTC 95% 3,1–18,5%) | 8/502 (1,6%) |

Tính theo ca, 6 trên 51 ca có ít nhất một tin bị báo. Không phải tin nào cũng là
báo nhầm: trong đó có rắn lục cắn đang sưng lan và loét bàn chân tiểu đường kèm sốt
38,8. Hai ca chó cắn và côn trùng chui vào tai thì đúng là lo quá. Danh sách đầy đủ
nằm trong `results/low_acuity.json`.

## Sửa sau khi đã chấm

Các lỗi báo nhầm dưới đây được tìm thấy khi đọc kết quả. Điểm ở trên **không** được
tính lại sau khi sửa.

- "không khó thở" là phủ định; "2 tháng trước" là mốc thời gian, không phải trẻ hai tháng; "rồi lau" gõ không dấu không phải "rơi lầu" (`30752bd`).
- "không nói được tiếng Việt" và "không nói được có đau không" không phải mất tiếng nói.

## Chạy lại

```bash
python -m eval.screen_openings.score --set dev
python -m eval.screen_openings.low_acuity
```

Cả hai cần `OPENAI_API_KEY` và tốn dưới 0,5 USD mỗi lần. Viết một tập mới:
`python -m eval.screen_openings.build --set <tên>`, sau khi thêm tên đó vào `WRITERS`.
