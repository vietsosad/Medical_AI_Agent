# Mỗi số đo được đo trên mã nguồn nào

Các số đo ngày 24 và 25/12/2026 được thực hiện trên một nhánh làm việc gồm 55 commit. Trước
khi đưa vào `main`, nhánh được gộp lại thành 20 commit, nên mã commit ghi trong các file kết
quả không tra được trên GitHub. Các file đó giữ nguyên như lúc đo.

Bảng dưới đây chỉ ra commit trong lịch sử hiện tại có **cùng mã nguồn với lúc đo**. Phần mã ở
cột cuối đã được so bằng git và không khác một ký tự nào.

| Kết quả | Mã ghi lúc đo | Commit có cùng mã nguồn | Phần mã đã so |
|---|---|---|---|
| `eval/screen_openings/results/blind.json` | `63ff477` | `9f952f0` | toàn bộ `src/` |
| `eval/screen_openings/results/blind2.json` | `34a3944` | `4650cf8` | bộ quét, mô hình đọc, lời nhắc |
| `eval/screen_openings/results/low_acuity.json` | `7907e11` | `61147cd` | bộ quét, mô hình đọc, lời nhắc |
| `eval/results/screen_latency_20261225.json` | `fe72c35` | `61147cd` | bộ quét |
| `eval/results/decision_20261224.json` | `3252078` | `3a8f84d` | `src/`, trừ bộ quét mà phép đo này không dùng |
| `eval/results/retrieval_20261224.json` | `3252078` | `3a8f84d` | `src/`, trừ bộ quét mà phép đo này không dùng |
| `eval/results/queue_20261224.json` | `7a6fe7e` | `b287204` | toàn bộ `src/` |
| `eval/first_turn/outputs_20261224.jsonl` | `ba3749b` | `ae4d672` | toàn bộ `src/` |
| `eval/results/decision_shipped_20261224.json` | `f68ea9f` | `43436e2` | toàn bộ `src/` |
| `eval/results/first_turn_20261225.json` | `ee8bc70` | `e5a08e0` | luật từ chối đọc nhầm (`misreadings.py`) |
| `eval/patient_replies/results/blind_8548dd8.json` | `8548dd8` | `a3e0504` | bộ lọc (`output_guard.py`) |
| `eval/patient_replies/results/blind2_fe72c35.json` | `65a5f25` | `53cb757` | bộ lọc (`output_guard.py`) |

- `65a5f25` chỉ thêm phép đo thời gian; bộ lọc ở đó là của `fe72c35`, nên tên file mang mã này.
- `97f06f5` là bản trước khi cải tiến và vẫn có trên `main`.
- `30752bd`, được nhắc ở phần sửa sau khi chấm của bộ câu mở đầu, nay nằm trong `61147cd`.

Thứ tự chấm trước, sửa sau vẫn giữ nguyên: mã nguồn được chấm trên một tập mù luôn đứng trước
commit sửa các lỗi mà tập đó cho thấy.

Ba phép đo sau chạy lại được mà không cần gọi mô hình hay cơ sở dữ liệu:

```bash
python -m eval.decision_shipped --out ket_qua.json
python -m eval.first_turn.score
python -m eval.patient_replies.score --set blind2
```
