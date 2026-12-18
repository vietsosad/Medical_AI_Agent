# ADR-0001 — `simple_agent` là luồng ứng viên cho ca mới

- **Trạng thái:** Đã duyệt — 05/12/2026. D1 được thay bằng [ADR-0002](ADR-0002-alert-path-without-the-model.md); D8 được sửa đổi ở ADR-0002 A6.
- **Phạm vi:** luồng tiếp nhận ca mới, hàng đợi điều dưỡng pilot, corpus, đánh giá, vận hành
- **Nguồn yêu cầu:** [MEDTRIAGE_PRODUCT_ROADMAP.md](../MEDTRIAGE_PRODUCT_ROADMAP.md), §2 (P0/P1), §4 (giai đoạn 0–2), §6 (quyết định)

## Bối cảnh

Hai luồng triage đang chạy song song: DeepAgent (luồng cũ, `/triage`) và
`simple_agent` (`/triage-pilot`, `/api/v1/simple-triage/*`,
`/api/v1/nurse-simple/*`). Bản đánh giá ngày 05/12/2026 chỉ ra năm rủi ro P0:

1. Ở lượt mở đầu, cảnh báo khẩn và việc ghi ca còn phụ thuộc lời gọi model.
2. Đường khớp ESI nạp cả tiêu chí `MOCK_SIMULATION_ONLY`, và corpus không có định danh phát hành.
3. Snapshot đánh giá ghi `COMPLETE`, trong khi runner chỉ ghi `COMPLETED`. Snapshot cũng thiếu provenance và mẫu số.
4. Hàng đợi tạo dòng review ngay trong GET, lọc và phân trang trong Python, và kiểm tra `version` mà không ghi có điều kiện.
5. Sự kiện realtime chỉ nằm trong bộ nhớ tiến trình.

## Quyết định

### Các phương án ở §6 roadmap: duyệt toàn bộ

| Quyết định | Đã duyệt |
|---|---|
| Mục tiêu bản tiếp theo | Bản mô phỏng có thể bàn giao, gồm P0 và vòng chăm sóc hoàn chỉnh. Hoạt động chuẩn bị thử nghiệm chỉ mở khi đã có cơ sở đối tác và người chịu trách nhiệm lâm sàng. |
| Luồng cho ca mới | `simple_agent` là ứng viên chính. DeepAgent giữ ở chế độ đọc, phục vụ lịch sử và đối chiếu. Chỉ chuyển lưu lượng ca mới sau khi nghiệm thu an toàn, tương thích và rollback. |
| Đầu mối duyệt lâm sàng | **Chưa có người**. Đây là điều kiện chặn trước thử nghiệm: kỳ vọng ca hồi quy, hướng dẫn khẩn, tiêu chí phát hành và bộ nhãn chuẩn đều cần người duyệt có tên. |
| Ưu tiên gói đầu | Khóa baseline → đưa cảnh báo lượt mở đầu ra khỏi đường chờ model → chuẩn hóa corpus/benchmark → hoàn chỉnh tiếp nhận, thẩm định, bàn giao. |
| Phạm vi mở rộng | Chờ kết quả thử nghiệm. Hiện chỉ làm web mobile, tra cứu cơ sở và liên hệ nhân viên. |

### Các quyết định thiết kế đi kèm (người triển khai chọn và duyệt)

**D1 — Cảnh báo khẩn được ghi trước, model chạy sau.** *(Đã thay bằng ADR-0002: lượt bị gắn cờ không gọi model nữa, và cuộc phỏng vấn dừng.)*
Bộ quét tất định (`screen_patient_message`) chạy trên văn bản thô. Khi trúng, API
commit trong một giao dịch gồm ca, cờ, tin nhắn mở đầu, dòng review
`WAITING_REVIEW` và sự kiện `CASE_FLAGGED`. API phát WebSocket cho hàng đợi rồi
mới gọi model. Nếu model lỗi hoặc quá thời hạn ở lượt đã gắn cờ, người bệnh vẫn
nhận HTTP 200 với hướng dẫn 115 cố định, kèm `degraded: true` và sự kiện
`MODEL_FALLBACK_SERVED`. Lượt không gắn cờ mà model lỗi trả 502 và không lưu gì.
*Lý do:* đây là chỗ duy nhất mà sự chậm trễ của model có thể làm mất một ca khẩn.

**D2 — Mỗi lượt model có trần thời gian, và phiên nóng bị loại khi lỗi.**
Giới hạn là `SIMPLE_AGENT_TURN_TIMEOUT_SECONDS`, mặc định 60 giây, trong khoảng
5–85 giây (dưới timeout của proxy). Khi quá hạn hoặc lỗi, runtime bỏ phiên trong
bộ nhớ. Lượt sau khôi phục từ Postgres, nên một luồng zombie không thể ghi đè
trạng thái.

**D3 — Gửi lại không tạo bản trùng.**
Client tạo `client_message_id` (UUID) cho mỗi tin và dùng lại đúng khóa đó khi
bấm "gửi lại". Máy chủ giữ khóa theo `(patient, key)` và có unique index
`(patient_id, start_submission_id)`. Lần gửi trùng nhận lại đúng lượt đã ghi
(`replayed: true`).

**D4 — Corpus phát hành có cổng và vân tay.**
Chỉ nạp tiêu chí có `authority_scope` thuộc `SIMPLE_AGENT_ALLOWED_AUTHORITY_SCOPES`
(mặc định `CLINICAL_AUTHORITY`). Bundle hiện tại loại 57 tiêu chí
`MOCK_SIMULATION_ONLY` và giữ 1.711. Mỗi bản phát hành có vân tay SHA-256 trên
tiêu chí và quan hệ đã lọc (`release_id = simple-corpus-<12 hex>`). Định danh
này được gắn vào từng ca (`corpus_release_id`, `corpus_checksum`), từng quyết
định và `/health/ready`. Nếu chính sách không giữ lại tiêu chí nào, runtime từ
chối khởi động. Muốn dùng tiêu chí mô phỏng phải bật tường minh, khi đó vân tay
khác đi và cờ `includes_non_clinical_criteria` được bật.
*Ngoài phạm vi:* luồng nháp → duyệt → phát hành → thu hồi có người ký thuộc giai
đoạn 3.

**D5 — Dòng review sinh ra cùng ca, và hàng đợi chỉ đọc.**
Dòng review được tạo trong cùng giao dịch lúc ca trở thành cần thẩm định (gắn
cờ hoặc hoàn tất). GET hàng đợi và GET chi tiết ca không ghi gì. Migration
`0003` bù dòng review cho ca cũ. Lọc, đếm, sắp xếp và phân trang chạy trong SQL.

**D6 — Chuyển trạng thái nguyên tử theo phiên bản.**
`UPDATE … WHERE session_id = :id AND version = :expected`. Nếu rowcount khác 1
thì trả 409 `CASE_VERSION_CONFLICT` kèm `current_version`. Kiểm thử đồng thời
cho thấy hai điều dưỡng cùng nhận một ca thì đúng một người thắng.

**D7 — Nhật ký sự kiện bền vững, WebSocket chỉ để tăng tốc.**
Bảng `simple_agent_case_events` được ghi cùng giao dịch với thay đổi nghiệp vụ;
WebSocket phát sau khi commit, kèm `event_id`. Client đọc lại bằng
`GET /nurse-simple/events?after_id=` và đồng bộ lại bằng REST mỗi lần reconnect
(`onReconnect` trong `useClinicalSocket`). Người bệnh chỉ thấy các sự kiện về
mình (`/simple-triage/sessions/{id}/events`), không thấy thao tác nội bộ như
tạm gác hay trả ca.
*Chưa làm:* broker cho nhiều tiến trình. Event bus vẫn chạy trong tiến trình, và
phần bền vững nằm ở bảng sự kiện.

**D8 — "Đã nhận cảnh báo" tách khỏi "nhận ca".** *(Sửa đổi ở ADR-0002 A6: mỗi dấu hiệu là một cảnh báo có id, và lần xác nhận phải nêu đúng id đó.)*
`POST /nurse-simple/cases/{id}/acknowledge-alert` là thao tác idempotent. Lần
nhận đầu tiên được giữ, và thao tác này không tăng `version`, nên không tranh
chấp với nhận ca hoặc chốt ESI. Nếu quá
`SIMPLE_AGENT_UNACKNOWLEDGED_ALERT_MINUTES` (mặc định 5 phút) mà chưa ai nhận,
nhận ca hoặc quyết định, thì đây là nhánh "không có người trực":
- người bệnh thấy `escalation_due` với hướng dẫn gọi 115 hoặc đến cơ sở gần nhất;
- hàng đợi đánh dấu `alert_overdue` và đếm `alert_overdue_count`.

Thời gian từ lúc gắn cờ đến lúc nhận (`seconds_since_flag`) được lưu trong sự
kiện, làm cơ sở cho KPI "phát hiện → có người nhận".
*Giá trị 5 phút là đề xuất kỹ thuật*, cần cơ sở và người duyệt lâm sàng chốt lại.

**D9 — Migration có phiên bản, kèm probe sống và probe sẵn sàng.**
Bảng `schema_migrations` lưu các phiên bản đã áp. Trên Postgres, việc áp chạy
dưới advisory lock. Head hiện tại là `0003`. Các bước `ALTER TABLE` cũ lúc boot
được đóng băng thành migration `0001`. `/health` là probe sống, không phụ thuộc
gì. `/health/ready` kiểm tra DB, schema đã ở head và corpus đã phát hành (khi
`SIMPLE_AGENT_ENABLED=true`), và trả 503 nếu một kiểm tra hỏng.

**D10 — Số đánh giá chỉ công bố khi đủ provenance.**
`eval/simple_runtime/provenance.py` chặn snapshot khi thiếu một trong các mục:
- run_id, git_sha;
- checksum bộ ca, `case_count`;
- `corpus_release`;
- trạng thái hợp lệ;
- mẫu số.

Báo cáo in dòng mẫu số và mục Provenance. Snapshot 2026-09-01 bị đánh dấu là
**legacy, chưa xác minh** ([eval/results/README.md](../../eval/results/README.md)).

## Hệ quả

- Hợp đồng API thay đổi: lượt gắn cờ mà model hỏng trả **200 + `degraded`**, không còn 502.
- Mỗi lần ghi của điều dưỡng phải gửi đúng `version`. Client xử lý 409 bằng cách tải lại và báo cho người dùng.
- Bật thêm scope mô phỏng làm đổi `release_id`. Mọi số đánh giá cũ không còn so sánh trực tiếp được.
- Bộ ca `generated_mock_v2` chưa có ca nào trỏ tới tiêu chí mock. Việc loại 57 tiêu chí này không làm hỏng kỳ vọng hiện có, nhưng baseline vẫn phải chạy lại.

## Việc còn lại (không thuộc ADR này)

- Chạy lại baseline đánh giá có provenance trên `simple-corpus-73db27645967`.
- Smoke test CD gọi `/health/ready` trên Postgres thật, thay cho `/health`.
- Giai đoạn 3–5 của roadmap: quản trị corpus có người ký, phân quyền theo cơ sở, staging/backup, thử nghiệm có giám sát.
- Chỉ định đầu mối duyệt lâm sàng (điều kiện chặn).
