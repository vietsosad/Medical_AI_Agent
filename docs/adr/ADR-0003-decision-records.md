# ADR-0003 — Bản ghi kết luận có kiểm chứng, đọc lại đúng như lúc kết luận

- **Trạng thái:** Đã áp dụng trong mô phỏng — 18/12/2026.
- **Phạm vi:** lượt kết thúc phỏng vấn, chi tiết ca của điều dưỡng, chi tiết ca của người bệnh, PDF SBAR.
- **Nguồn yêu cầu:** kế hoạch tối ưu agent MedTriage, P0-07, §6.3 (`DecisionProof`), §7.1, T16.

## Bối cảnh

Ba đường đọc là chi tiết điều dưỡng, chi tiết người bệnh và PDF. Cả ba dựng lại
phiếu SBAR của một ca đã kết thúc bằng corpus mà tiến trình đang nạp **lúc đọc**.
Đổi bản phát hành corpus vì thế âm thầm viết lại phiếu cũ, gồm câu chữ tiêu chí,
tên trường và cả việc ca có còn được trích dẫn hay không. Trường
`corpus_release_id` chỉ ghi tên bản phát hành, không giữ nội dung. Ngoài ra,
không có bước nào kiểm lại rằng mức đã lưu đúng là mức mà dữ kiện của chính ca
chứng minh.

## Quyết định

**R1 — Mỗi kết luận có một `DecisionProof`.**
Module `src/simple_agent/proof.py` ghi lại:
- bản phát hành và checksum;
- phiên bản chính sách quyết định;
- trạng thái, lý do và mức đề xuất;
- từng tiêu chí chứng minh mức đó: id, mã băm nội dung, mức, nguồn, phạm vi thẩm quyền;
- từng điều kiện đã thỏa cùng giá trị đã chứng minh nó và nguồn gốc giá trị (người dùng khai hay AI ước lượng);
- mã băm của tập dữ kiện dùng để quyết định.

Trích dẫn trên phiếu và bằng chứng trong proof đọc từ **cùng một hàm**
(`proven_evidence`), nên căn cứ điều dưỡng thấy chính là căn cứ đã được kiểm chứng.

**R2 — Kiểm chứng độc lập trước khi lưu.**
`verify_decision_proof` kiểm lại proof theo các bước:
1. đọc lại từng tiêu chí theo id và mã băm;
2. chạy lại từng toán tử trên giá trị đã ghi và trên giá trị hiện có của ca;
3. đánh giá lại nhánh;
4. suy lại mức, và mức phải là mức khẩn nhất được chứng minh (P0-06).

Proof không qua kiểm chứng thì mức bị **giữ lại**:
- ca vào hàng đợi như một phiếu tiếp nhận, trạng thái `INSUFFICIENT_EVIDENCE`, lý do `PROOF_NOT_VERIFIED`;
- sự kiện ghi `withheld_esi` và danh sách lỗi;
- câu trả lời, lượt đã lưu và ca đều nói cùng một điều.

**R3 — Bản ghi chỉ thêm, không sửa.**
Proof và phiếu dựng từ nó được lưu vào `simple_agent_decision_records` trong cùng
giao dịch với kết luận. Migration `0006` cài trigger từ chối `UPDATE` trên cả
Postgres và SQLite. Phiên bản sau của cùng ca là một dòng mới. Xóa dữ liệu ca
vẫn làm được. `content_sha256` bao cả proof lẫn phiếu và được kiểm lại mỗi lần đọc.

**R4 — Ba đường đọc dùng bản ghi.**
Ba đường đọc trả phiếu đã lưu, cộng thêm cảnh báo **đang mở**. Cảnh báo là trạng
thái sống, nên được thêm khi đọc theo đúng cách phiếu mới dựng thêm nó (ADR-0002
A7). Mỗi phiếu có `record` cho biết nguồn, kèm một câu `note` giống hệt trên màn
điều dưỡng và trên PDF:
- `DECISION_RECORD`: bản ghi lúc kết luận, nói rõ đã kiểm chứng, bị giữ lại, hay không có đề xuất;
- `NO_RECORD`: ca kết thúc trước khi có bản ghi, hoặc bản ghi sai mã băm. Mức đã lưu được gọi là **chưa xác minh**, không trích tiêu chí nào và **không dựng lại căn cứ bằng corpus hiện tại** (T16);
- `IN_PROGRESS`: ca chưa kết thúc, nên chưa có kết luận để lưu. Phiếu tạm không thể trích dẫn, vì chỉ lúc kết luận mới có mức.

## Hệ quả

- Đổi bản phát hành corpus không còn làm thay đổi phiếu của ca đã kết thúc (kiểm thử P0-07 đã chuyển từ xfail sang đạt).
- Ca cũ trước `0006` hiển thị là chưa xác minh. Không có proof nào được suy ra hay bịa cho chúng.
- Runtime giả trong kiểm thử đề xuất một mức mà phiên của chúng không chứng minh được thì mức đó bị giữ lại. Hai kiểm thử về SQL hàng đợi và về dấu bản phát hành bỏ qua bước này một cách tường minh (`levels_taken_as_given`).
- Quyết định của điều dưỡng vẫn nằm ở dòng review, chưa tạo phiên bản bản ghi mới. Bảng đã sẵn cột `version` cho việc đó.

## Việc còn lại

- Bản ghi phiên bản 2 khi điều dưỡng đổi mức: quyết định cuối đặt trước, bản AI giữ nguyên có dấu thời gian (§7.1, T15).
- `state_version` cho phiên và xử lý trùng nhiều worker (G3, T20).
- Tách DTO người bệnh khỏi `decision_snapshot` thô. Việc này phải đi cùng việc chuyển bộ đánh giá sang đọc audit có quyền (§6, kế hoạch chạy lại baseline).
- Ký manifest nguồn và thu hồi nguồn (G5). Cần người duyệt.
