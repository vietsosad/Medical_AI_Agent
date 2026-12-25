# Dữ kiện agent ghi được sau tin nhắn đầu

Câu hỏi được đo: **trong các dữ kiện agent vừa ghi, bao nhiêu dữ kiện đúng với lời người bệnh?**

| | |
|---|---|
| Dữ liệu | 60 tin mở đầu tổng hợp (51 `train`, 9 `validation`) mà bộ quét cụm từ nguy hiểm không chặn. Đây là **bộ phát triển**, không phải bộ mù. |
| Lần chạy | sản phẩm với gpt-4.1-mini, ngày 24/12/2026, mã nguồn tương đương `ba3749b` (`outputs_20261224.jsonl`) |
| Nhãn | nhãn có sẵn của ca. Có 35 dữ kiện agent ghi mà nhãn không nhắc tới, nên phải đọc lại từng tin (`readings.json`). **Chưa có người làm lâm sàng nào duyệt.** |

Mã commit trong tài liệu này là mã lúc đo; commit tương ứng trong lịch sử hiện tại nằm ở
[MEASURED_COMMITS.md](../results/MEASURED_COMMITS.md).

## Kết quả

| | Đúng | KTC 95% |
|---|---|---|
| **Mọi dữ kiện đã ghi** | **180/201 = 89,6%** | 84,6–93,1 |
| Chỉ tính dữ kiện có nhãn | 158/166 = 95,2% | 90,8–97,5 |

Con số để trích dẫn là 89,6%. Con số 95,2% bỏ qua 35 dữ kiện không có nhãn, mà 12 dữ kiện
trong đó là sai. Dữ kiện chưa rõ đúng sai được tính là không đúng.

## Đã sửa gì

Sáu dữ kiện sai thuộc bốn kiểu đọc nhầm lặp lại ở mọi lần chạy, ví dụ vết bầm "tím đen" thành
da tím tái, đủ để tự nó ra ESI 1. `src/simple_agent/misreadings.py` nay từ chối cả bốn kiểu
mà không gọi mô hình. Trên cùng 60 kết quả này, phần còn lại đúng 180/195 = 92,3%.
Luật được viết từ chính các tin này, nên 92,3% **không** dùng làm số đo độ chính xác.
Các luật không từ chối dữ kiện nào trong 7.607 dữ kiện và khái niệm có nhãn của 590 ca.

## Chưa đo

- Dữ kiện agent **bỏ sót**: phần lớn nhãn chỉ được kể ở các câu trả lời sau.
- Những lượt sau lượt đầu, và cả cuộc hội thoại.

## Chạy lại

```bash
python -m eval.first_turn.score    # không gọi mô hình
```
