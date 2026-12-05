# Đánh giá hiện trạng và lộ trình nâng cấp MedTriage AI

**Bản đề xuất để duyệt · 05/12/2026**

MedTriage AI là hệ thống tiếp nhận triệu chứng và hỗ trợ phân loại mức độ khẩn cấp. Người bệnh hoặc người nhà mô tả tình trạng bằng tiếng Việt, hệ thống hỏi dữ kiện còn thiếu và có thể tạo đề xuất theo thang ESI 5 mức. Điều dưỡng nhận ca, đối chiếu hội thoại và căn cứ, bổ sung thông tin rồi xác nhận hoặc điều chỉnh kết quả. Giá trị lớn nhất của dự án là vòng tiếp nhận, phân loại, thẩm định và trả kết quả trên cùng một hệ thống.

Đề xuất chọn **`simple_agent` làm ứng viên cho luồng chính**, giữ khả năng đọc ca DeepAgent cũ và tái sử dụng chức năng điều dưỡng có giá trị từ luồng đó. Đích đầu tiên là **mô phỏng có thể dựng lại, kiểm thử và bàn giao**, tiếp theo là **thử nghiệm có giám sát tại một cơ sở** khi đã có đối tác, người chịu trách nhiệm lâm sàng và qua các điều kiện nghiệm thu dưới đây. Phạm vi sản phẩm là hỗ trợ tiếp nhận và phân loại. Quyền quyết định lâm sàng thuộc nhân viên y tế.

## 1. Kiến trúc và chức năng hiện có

| Mảng | Luồng và chức năng trong mã | Nguồn đối chiếu |
|---|---|---|
| Người bệnh | Landing, đăng ký, OTP, đăng nhập, OAuth, khách ở luồng tương thích. Chọn bản thân hoặc hồ sơ người nhà, chat tiếng Việt, một số trình duyệt hỗ trợ nhập giọng nói, xem lại phiên, nhận tin từ điều dưỡng và tải PDF SBAR. Trang `/home` theo hồ sơ và hành trình đang có trong cây làm việc. | [Trang App Router](../frontend/src/app), [API xác thực](../src/api/routes_auth.py), [Hành trình người bệnh](../frontend/src/lib/care-journey.ts) |
| Hồ sơ và tiện ích | EHR Lite lưu thông tin cơ bản, dị ứng, bệnh nền, liên hệ khẩn cấp và hồ sơ gia đình. Có nội dung giáo dục sức khỏe và tìm cơ sở y tế gần vị trí người dùng qua danh bạ nội bộ và Google Places khi được cấu hình. | [Hồ sơ](../src/api/routes_profiles.py), [Cơ sở y tế](../src/services/nearby_facilities.py), [Chủ đề sức khỏe](../src/api/routes_health.py) |
| Điều dưỡng | Cổng pilot có hàng đợi, nhận/trả/tạm gác ca, xem dữ kiện đã khai và căn cứ, SBAR, chat hai chiều và chốt ESI. Dashboard đo thời gian chờ, khối lượng ca và quyết định thẩm định. Các nhóm thống kê bệnh nhân đang được mở rộng trong cây làm việc. Luồng DeepAgent đã có API sinh hiệu, bàn giao, chuyển cấp, xác nhận cảnh báo và truy cập PII khẩn cấp có kiểm toán. | [Pilot](../src/api/routes_nurse_simple.py), [Dashboard](../src/services/simple_nurse_dashboard.py), [Nurse Core](../src/api/routes_nurse.py) |
| Quản trị | Có giao diện dashboard, audit, guardrails và kho RAG. Sidebar còn logic danh tính demo. Qua mã khảo sát, chưa có một bộ API quản trị hoàn chỉnh nối các trang này với dữ liệu vận hành và quy trình phát hành phác đồ. | [Trang quản trị](../frontend/src/app/admin), [Sidebar](../frontend/src/components/admin/AdminSidebar.tsx), [Router tổng](../src/api/routes.py) |
| Frontend và API | Next.js App Router và React, TanStack Query cho dữ liệu API, Zustand cho trạng thái phía client, Zod ở biên mạng. FastAPI, Pydantic và SQLModel phía backend. DeepAgent có chat SSE. Pilot hiện dùng HTTP cho lượt chat và WebSocket cho cập nhật điều dưỡng, người bệnh và trao đổi trong ca. | [Phiên bản frontend](../frontend/package.json), [API tổng](../src/api/routes.py), [Pilot WebSocket](../src/api/routes_ws_simple.py) |
| Dữ liệu và vận hành | PostgreSQL + pgvector lưu tài khoản, hồ sơ, phiên, tin nhắn, kết quả và kho tham chiếu. Có Docker Compose local, image backend, CI frontend/backend, CD và bộ đánh giá riêng. Hot state và bus sự kiện chạy trong từng tiến trình. | [Schema](../src/models/db_models.py), [Event bus](../src/services/event_bus.py), [Compose](../docker-compose.yml), [CI/CD](../.github/workflows) |

### Hai luồng triage chạy song song

| | `simple_agent` | DeepAgent supervisor |
|---|---|---|
| Đường vào | `/triage-pilot`, `/clinical/queue-pilot`, `/clinical/dashboard-pilot`. Frontend chọn luồng tạo ca mới qua `NEXT_PUBLIC_TRIAGE_PILOT_ACTIVE=YES`, backend bật qua `SIMPLE_AGENT_ENABLED`. Cả hai được bật trong các file môi trường mẫu tương ứng. | `/triage`, `/clinical/queue`. Backend đăng ký router song song và cấu hình supervisor khi khởi động. |
| Suy luận | LLM hiểu lời kể qua tool và diễn đạt. Python khớp các điều kiện đã số hóa, chọn câu hỏi tiếp theo và tạo đề xuất khi đủ căn cứ. Các lượt không khẩn cần xác nhận trước khi hoàn tất. Một số tiêu chí khẩn dựa trên sinh hiệu được xét ngoài tập truy xuất top-k. | Supervisor và các chuyên gia theo vai trò gọi công cụ có điều kiện. Có đánh giá nguy cơ theo ngữ cảnh, cổng xác nhận, cổng bằng chứng và bộ kiểm tra trước khi phát kết quả. |
| Lưu trữ | Các bảng `simple_agent_*` lưu kho tiêu chí, trạng thái agent, ca, hội thoại và bản thẩm định. Corpus được nạp từ Postgres vào tiến trình, có embedding 1.536 chiều theo bundle. | `triage_cases`, `chat_messages`, `nurse_review_states` và các bảng nghiệp vụ liên quan. Kho tài liệu ESI và ca MIETIC là nguồn khác với bundle pilot. |

Mỗi luồng dùng ID ca và kho lưu trữ riêng. Cờ frontend điều hướng các điểm vào mới, còn liên kết tới ca đã có ID phải giữ đúng luồng. Thuật ngữ “pilot” là tên đường dẫn hiện tại. Trạng thái môi trường đang phục vụ người dùng cần xác minh bằng cấu hình và phiên bản triển khai thực tế. [Cờ điều hướng](../frontend/src/lib/agent-mode.ts), [FastAPI lifespan](../src/main.py), [Bundle PostgreSQL](../database/migrations/README.md), [Thiết kế DeepAgent](../ARCHITECTURE.md).

### Một lượt tiếp nhận qua `simple_agent`

```mermaid
flowchart LR
    U[Người bệnh hoặc người nhà] --> API[FastAPI tiếp nhận lượt chat]
    API --> R[Quét dấu hiệu khẩn]
    R --> A[LLM hiểu tin nhắn qua công cụ]
    A --> D[Python khớp dữ kiện với tiêu chí]
    D --> F[Hỏi tiếp, đề xuất ESI hoặc báo thiếu căn cứ]
    F --> DB[(PostgreSQL lưu phiên và tin nhắn)]
    DB --> N[Điều dưỡng nhận và thẩm định ca]
    N --> H[Quyết định có người ký, lịch sử và SBAR]
```

F có thể quay lại lượt chat khi còn dữ kiện cần làm rõ. Cờ cần xem ngay và mức ESI là hai dữ liệu nghiệp vụ riêng. Với lượt chat tiếp theo đã có ca, API lưu cờ và phát cập nhật trước lời gọi model. Với lượt mở đầu, API quét trước model nhưng phản hồi và ghi ca theo nhánh thành công hoặc nhánh xử lý lỗi sau lời gọi model. Đây là điểm ưu tiên sửa trong P0. [API pilot](../src/api/routes_simple_triage.py), [Agent](../src/simple_agent/agent.py), [Logic khớp tiêu chí](../src/simple_agent/decision.py).

## 2. Hiện trạng cần xử lý theo mức ưu tiên

| Mức | Phát hiện | Hệ quả và việc ưu tiên |
|---|---|---|
| P0 | Cửa vào của ca khẩn còn phụ thuộc thời gian phản hồi của model. Báo cáo `generated_mock_v2` ghi nhận bộ quét và kỳ vọng của một số ca tổng hợp chưa khớp theo cả hai chiều. | Tách ghi ca và phản hồi an toàn của lượt mở đầu khỏi model. Chốt cách xác nhận đã nhận cảnh báo và xử lý khi hàng đợi thiếu người trực. Đưa các trường hợp lệch vào bộ hồi quy sau khi người có chuyên môn duyệt kỳ vọng. [API pilot](../src/api/routes_simple_triage.py), [Báo cáo bộ ca](../eval/generated_mock_v2/validation_report.md) |
| P0 | Tài liệu ngày 16/09/2026 ghi 20/208 tiêu chí ESI 1 thuộc nhóm `CLINICAL_AUTHORITY` có thể tiếp cận theo bộ lọc ca tự khai của lần đo đó. Phần lớn vẫn cần số đo. | Đo lại trên đúng corpus được chọn. Ưu tiên an toàn của đường chuyển người thật khi thiếu sinh hiệu hoặc dữ kiện chỉ nhân viên y tế có thể xác nhận. Số liệu lần đo mô tả cấu trúc corpus, còn độ bỏ sót trên ca thật cần đánh giá riêng. [Vấn đề ESI 1](OPEN_ISSUE_ESI1_REACHABILITY.md) |
| P0 | Bundle SQL và tài liệu đánh giá ghi các snapshot corpus khác nhau. Bundle ghi 238 fact targets và 4.247 quan hệ, tài liệu ESI 1 ghi 243 và 4.260. Loader pilot mang theo `authority_scope`. Đường khớp ESI hiện dựa vào tập tiêu chí đã nạp và điều kiện của chúng, nên cần kiểm tra trạng thái duyệt ở cổng phát hành và trước khi dùng. | Chốt một phiên bản phát hành có checksum và truy nguồn được từng tiêu chí. Tách ví dụ MIETIC, ca tổng hợp và tiêu chí được phép hỗ trợ ESI. Kiểm tra cả nhóm tiêu chí khẩn được xét ngoài top-k. [Bundle SQL](../database/migrations/README.md), [Loader pilot](../src/simple_agent/pg_corpus.py), [Đường khớp ESI](../src/simple_agent/agent.py), [Vấn đề ESI 1](OPEN_ISSUE_ESI1_REACHABILITY.md), [Quy trình duyệt nguồn](TRIAGE_PROTOCOL_REVIEW_WITHOUT_CLINICAL_EXPERT.md) |
| P0 | Báo cáo 30 ca lưu trong repo ghi `COMPLETE`, còn mã báo cáo hiện dùng `COMPLETED`. Bộ 590 ca mock chủ yếu kiểm tra dữ kiện và nhãn so với corpus, có 104 ca trong hàng chờ duyệt và phân bố nghiêng mạnh về ESI 2. | Chạy lại baseline có provenance đầy đủ. Dùng bộ ca tổng hợp cho hồi quy và lấy nhãn chuyên môn độc lập cho đánh giá lâm sàng. Chỉ công bố số liệu đi cùng mẫu số, phiên bản và giới hạn diễn giải. [Metadata cũ](../eval/results/current_run_metadata.json), [Mã tạo báo cáo](../eval/simple_runtime/report.py), [Bộ ca 590](../eval/generated_mock_v2/validation_report.md) |
| P0/P1 | Pilot có kiểm tra `version` trước khi ghi quyết định. Agent và event bus dùng bộ nhớ tiến trình. Hàng đợi pilot có xử lý lọc trong Python và có thể tạo bản review ngay trong GET. | Kiểm tra tranh chấp bằng hai điều dưỡng và hai tiến trình thực. Dùng ghi nguyên tử có điều kiện phiên bản, tạo trạng thái review khi phát sinh ca, phân trang ở SQL và lưu sự kiện bàn giao bền vững trước khi phát WebSocket. [Nurse pilot](../src/api/routes_nurse_simple.py), [Runtime pilot](../src/agents/simple_agent_runtime/runtime.py), [Event bus](../src/services/event_bus.py) |
| P1 | `/health` hiện trả hiện trạng tiến trình đơn giản. Schema có `create_all` và các `ALTER TABLE` lúc boot. Smoke test CD kiểm tra `/health`. | Có readiness kiểm tra schema và corpus, migration có phiên bản, smoke test với Postgres và cổng kiểm tra đúng image đã build. Diễn tập phục hồi dữ liệu và rollback trước khi thay luồng mặc định. [API entrypoint](../src/main.py), [DB init](../src/services/db.py), [CD workflow](../.github/workflows/cd.yml) |
| P1 | `ARCHITECTURE.md`, `LOCAL_DATA_MIGRATION.md` và tài liệu pilot phản ánh các lớp runtime khác nhau. Quy tắc frontend nhắc Next.js 15, trong khi `package.json` pin 16.4.3. Ba tài liệu UI được dẫn từ AGENTS chưa tìm thấy trong cây làm việc. | Duyệt cập nhật tài liệu chủ đạo và sơ đồ màn hình theo luồng được chọn. `LOCAL_DATA_MIGRATION.md` mô tả dọn bảng cũ và kho ESI/MIETIC 1.024 chiều. Dựng `simple_agent` cần hướng dẫn bundle `simple_agent_*` riêng. [Hướng dẫn migration](../LOCAL_DATA_MIGRATION.md), [Bundle pilot](../database/migrations/README.md), [Gói frontend](../frontend/package.json) |

## 3. Kiến trúc mục tiêu

- **Một vòng đời ca tiếp nhận.** Ca có nguồn tạo, hồ sơ và chủ thể, mốc thời gian, cờ an toàn, người phụ trách, dữ kiện có nguồn, đề xuất ESI, quyết định có người ký và sự kiện bàn giao. Các trạng thái gồm đang thu thập, cần xem ngay/chờ nhận, đã nhận, chờ thêm dữ kiện/tái đánh giá, đã quyết định và đã bàn giao. Cờ khẩn có thể tồn tại khi người bệnh vẫn đang khai thông tin.
- **Tách cảnh báo khỏi phân loại.** FastAPI xác thực và ghi cờ, tin nhắn mở đầu và mục hàng đợi trong một giao dịch. UI hiển thị hướng dẫn đã duyệt theo tín hiệu có cấu trúc. LLM chạy ở phần thu thập còn lại. Thiếu căn cứ dẫn tới trạng thái chờ đánh giá với lý do rõ ràng. Nhân viên nhìn thấy nguồn của từng dữ kiện như tự khai, người nhà khai, số đo, ghi nhận của nhân viên hoặc ước tính.
- **Một nguồn dữ liệu bền vững cho quyết định.** Postgres lưu định danh lượt gửi, phiên bản ca, snapshot dữ kiện, tiêu chí và phiên bản corpus, quyết định điều dưỡng và audit. Sự kiện realtime ghi cùng giao dịch nghiệp vụ, có cơ chế đọc lại và chống xử lý trùng. WebSocket tăng tốc hiển thị. Client đồng bộ lại bằng REST sau reconnect.
- **Chuyển dần theo đầu vào của ca.** Giữ API tương thích và deep link ca cũ. Thêm lớp đọc lịch sử đa luồng, ánh xạ ID/nguồn rõ ràng và kiểm tra tính đầy đủ khi cần di chuyển dữ liệu. Chỉ chuyển tuyến ca mới theo cờ phát hành sau khi đạt tiêu chí. Có thể tắt đề xuất AI và giữ tiếp nhận/thẩm định thủ công khi có sự cố.
- **Giữ kiến trúc mô-đun hiện có.** Tách trách nhiệm tiếp nhận, đánh giá, ca điều dưỡng, kho bằng chứng và quản trị trong FastAPI/Postgres/Next.js. Chỉ bổ sung worker hoặc broker khi cần phát sự kiện đáng tin cậy hoặc phục vụ nhiều tiến trình. LangGraph tiếp tục là phụ thuộc nội bộ của Deep Agents nếu luồng tương thích còn dùng thư viện.

## 4. Lộ trình triển khai và mốc nghiệm thu

Ước lượng cho nhóm có người phụ trách backend/AI, frontend, kiểm thử và vận hành. Các khoảng dưới đây tính theo tuần làm việc cho từng gói. Việc tìm cơ sở đối tác, phê duyệt chuyên môn và rà soát pháp lý có lịch riêng.

| Giai đoạn | Phạm vi | Nghiệm thu | Chủ trì dự kiến |
|---|---|---|---|
| **0 · 1 tuần · Dựng lại baseline** | Chọn luồng ứng viên, chốt commit, lockfile, schema, corpus, model và môi trường. Lập bản đồ màn hình/API theo hai cờ runtime. Dựng môi trường sạch, chạy test và lưu artifact từng ca. Ghi quyết định kiến trúc và cập nhật runbook local. | Một thành viên dựng được môi trường từ bản sao sạch, tạo ca qua cả hai cấu hình đã hỗ trợ, mở đúng liên kết lịch sử. Báo cáo ghi rõ kết quả xác minh, test bị bỏ qua và điều kiện để chạy. | Tech lead + QA |
| **1 · 2–3 tuần · An toàn và căn cứ** | Tách phản hồi khẩn khỏi LLM. Kiểm tra mất provider, timeout, gửi lại và mở đầu chưa có hồ sơ. Chuẩn hóa trạng thái cờ khẩn, đề xuất, chờ thẩm định và quyết định. Đóng gói corpus có phiên bản và cổng phê duyệt. Hoàn thiện quy trình rà soát ESI 1, thiếu sinh hiệu và `RETURN_INCOMPLETE`. | Bộ ca khẩn đã duyệt phản hồi và tạo mục điều dưỡng khi model bị treo. Tin gửi lại không tạo ca trùng. Ca thường thiếu dữ kiện hoặc nguồn hợp lệ đi đúng đường chờ đánh giá. Mọi đề xuất có thể truy về dữ kiện, phiên bản và nguồn. | Backend/AI + đầu mối lâm sàng + QA |
| **2 · 2–3 tuần · Hoàn chỉnh vòng chăm sóc** | Dùng `/home` làm điểm vào theo hồ sơ. Cho phép tiếp tục ca, xem tiến độ, biết đã có người nhận, trao đổi và nhận kết quả. Điều dưỡng có xác nhận cảnh báo, SLA theo ca trực, bổ sung sinh hiệu có nguồn, tái đánh giá và bàn giao. Đưa KPI vận hành lên dashboard kèm mẫu số. Danh bạ thêm tìm thủ công khi không cấp vị trí và hiển thị độ mới dữ liệu. | Ca đi từ tiếp nhận đến quyết định có người ký trên mobile và máy bàn. Hai người nhận cùng ca chỉ có một giao dịch thành công. Reconnect phục hồi trạng thái, tin nhắn và quyết định. SBAR phân biệt rõ đề xuất và kết quả đã thẩm định. | Full-stack + đại diện điều dưỡng + QA |
| **3 · 3–4 tuần · Vận hành và quản trị** | Nối Admin/AI Ops với nguồn dữ liệu thật. Quản lý vai trò và phạm vi theo cơ sở, audit truy cập/đổi trạng thái, phiên bản phác đồ, luồng nháp → duyệt → phát hành → thu hồi. Bổ sung xác thực tăng cường cho nhân viên, TTL/retention, chính sách truy vết, rate limit, bí mật và log đã giảm dữ liệu nhạy cảm. Migration chính thức, staging, backup/restore, readiness và giám sát. | Phân quyền được thử ở API, WebSocket và PDF. Khôi phục từ bản sao lưu và đổi corpus theo phiên bản trong staging. CI thử đúng luồng pilot với DB và corpus. Cảnh báo vận hành có chủ sở hữu và quy trình xử lý. | DevOps + bảo mật + backend |
| **4 · 4–6 tuần · Thử nghiệm có giám sát** | Bắt đầu ở một cơ sở, nhóm người dùng và khung giờ có điều dưỡng trực. Đối chiếu hồi cứu và chạy song song quan sát trước khi hiển thị đề xuất cho nhân viên. Chuyên gia gán nhãn độc lập, giải quyết bất đồng, rà soát nhóm dễ bị bỏ sót và điều kiện dừng. | Đạt ngưỡng lâm sàng và vận hành đã ký trên tập độc lập, có đầu mối ca trực, quy trình sự cố, quyền dừng AI và chuyển thủ công đã diễn tập. Việc mở rộng người dùng là quyết định riêng của cơ sở. | Cơ sở đối tác + lâm sàng + QA + vận hành |
| **5 · Sau đánh giá thử nghiệm · Mở rộng** | Tích hợp HIS/EHR qua adapter với đối tác, cân nhắc FHIR theo profile thực tế. Mở rộng nhiều cơ sở theo phân quyền và SLA. Ưu tiên quản lý ca trực, thông báo xác thực theo lựa chọn người dùng, theo dõi sau bàn giao và quản lý nội dung sức khỏe có người duyệt. | Tích hợp thử bằng dữ liệu tổng hợp, có đối soát lỗi và ghi trùng. Mỗi cơ sở có quy trình trực và giám sát riêng. Chi phí, độ trễ và chất lượng được đo trước khi mở thêm đối tượng hoặc tính năng. [Danh mục tài nguyên HL7 FHIR R4](https://hl7.org/fhir/R4/resourcelist.html) | Tích hợp + cơ sở đối tác |

### Những tính năng tạo giá trị sớm

1. **Hàng đợi điều dưỡng chịu được sự cố.** Cảnh báo có xác nhận, thời gian chờ theo nhóm ưu tiên, bàn giao giữa ca trực và lịch sử thay đổi. Đo được thời gian từ lúc phát hiện đến lúc có người nhận.
2. **Hành trình theo từng hồ sơ.** Hành động chính thay đổi theo ca đang dở, chờ nhân viên hay đã có kết quả. Tình trạng của người thân gắn với đúng hồ sơ và đúng người có quyền xem. Khi triệu chứng thay đổi, có đường báo lại và quy trình tái đánh giá do cơ sở duyệt.
3. **Quản trị bằng chứng và đánh giá.** Người phụ trách duyệt từng thay đổi corpus, nhìn được tiêu chí nào đổi và ca đánh giá nào bị ảnh hưởng. Điều dưỡng thấy giá trị đã khai, trích dẫn, phiên bản và có thể ghi lý do khi quyết định khác đề xuất.
4. **Khả năng tiếp cận và liên hệ phù hợp.** Luồng chính dùng được với bàn phím, trình đọc màn hình và màn hình nhỏ. Giọng nói tạo bản nháp để người dùng xác nhận trước khi gửi. Vị trí là tùy chọn, và thông báo ngoài ứng dụng hướng người dùng về phiên đã xác thực.

## 5. Thước đo và điều kiện mở thử nghiệm

| Nhóm | Thước đo và điều kiện đề xuất |
|---|---|
| An toàn kỹ thuật | Mục tiêu p95 của riêng bước quét tất định ≤ 50 ms theo tải kiểm thử đã ghi. Đo riêng p95 từ tiếp nhận đến khi bệnh nhân thấy cảnh báo và điều dưỡng có ca. Bộ hồi quy nguy cấp đã duyệt phải qua toàn bộ. Kiểm tra provider lỗi, DB gián đoạn, mất WebSocket, gửi lặp và nhiều replica. |
| Chất lượng lâm sàng | Đo độ nhạy với ca nguy cấp, tỷ lệ hạ mức và nâng mức, tỷ lệ chuyển người thật khi thiếu căn cứ, chất lượng SBAR và thời gian đến hành động. Báo mẫu số và khoảng tin cậy, tách theo tuổi, người nhà khai, tiếng Việt không dấu và thiếu sinh hiệu. Người phụ trách lâm sàng chốt ngưỡng, cỡ mẫu và nhóm nằm trong phạm vi thử nghiệm. |
| Bằng chứng | 100% đề xuất có thể truy về dữ kiện, tiêu chí, phiên bản và nguồn hợp lệ trong thử nghiệm kỹ thuật. Theo dõi độ phủ truy xuất và khả năng tìm lại tiêu chí đúng ở từng mức ưu tiên. Bản thu hồi hoặc hết hiệu lực phải bị chặn khi tạo đề xuất mới. |
| Vận hành | Đo p50/p95 thời gian nhận ca và quyết định, phần trăm quá SLA, sự kiện chậm/trùng, chi phí LLM trên ca hoàn tất, khôi phục và mất dữ liệu tối đa qua diễn tập. Chốt tải, SLO, RPO/RTO và ngân sách với cơ sở trước khi mở thử nghiệm. |
| Quyền riêng tư | Lập sơ đồ luồng dữ liệu qua API, DB, LLM, tracing, bản đồ và PDF. Xác định cơ sở xử lý, quyền truy cập, thời hạn lưu, hợp đồng nhà cung cấp và quy trình sự cố với người phụ trách pháp lý. Kiểm tra các luồng định danh, ủy quyền người thân, nhật ký và dữ liệu xuất. [Luật 91/2025/QH15](https://vanban.chinhphu.vn/?classid=1&docid=214590&pageid=27160&typegroup=), [Nghị định 356/2025/NĐ-CP](https://vanban.chinhphu.vn/?docid=216387&pageid=27160) |

ESI được thiết kế cho phân loại tại khoa cấp cứu. Đề xuất dùng các tiêu chí đã được chuyên gia duyệt để hỗ trợ tiếp nhận từ xa với phạm vi xác định, sau đó đối chiếu quyết định của người có chuyên môn tại cơ sở. Trước thử nghiệm có người bệnh thật, cần rà soát mục đích sử dụng, phân loại sản phẩm, trách nhiệm ca trực và yêu cầu nghiên cứu với cơ sở phụ trách. [Tuyên bố chung ACEP/ENA về phân loại cấp cứu](https://www.ena.org/sites/default/files/2025-08/Emergency%20Department%20Triage.pdf), [WHO về giám sát đạo đức nghiên cứu AI y tế](https://www.who.int/publications/i/item/9789240124073).

## 6. Các quyết định cần duyệt

| Quyết định | Phương án đề xuất |
|---|---|
| **Mục tiêu của bản tiếp theo** | Chốt bản mô phỏng có thể bàn giao với P0 và vòng chăm sóc hoàn chỉnh. Mở hoạt động chuẩn bị thử nghiệm khi xác định được cơ sở và người chịu trách nhiệm lâm sàng. |
| **Luồng cho ca mới** | Dùng `simple_agent` làm ứng viên chính. Giữ DeepAgent tương thích cho lịch sử và đối chiếu. Chuyển lưu lượng ca mới sau nghiệm thu an toàn, tương thích và rollback. |
| **Đầu mối duyệt lâm sàng** | Chỉ định người duyệt tiêu chí, hướng dẫn khẩn, tình huống cần chuyển người thật, cách hiển thị ESI trước/sau thẩm định và bộ nhãn chuẩn. |
| **Ưu tiên gói đầu** | Khóa baseline và cấu hình → đưa cảnh báo lượt mở đầu ra khỏi đường chờ model → chuẩn hóa nguồn/corpus và benchmark → hoàn chỉnh tiếp nhận, thẩm định và bàn giao. |
| **Phạm vi mở rộng** | Chờ kết quả thử nghiệm trước khi đầu tư đa cơ sở, tích hợp sâu HIS/EHR hoặc đầu vào đa phương thức. Ưu tiên bản web mobile có nhập liệu dễ, tra cứu cơ sở và liên hệ nhân viên. |

## 7. Phạm vi xác minh của bản đánh giá

Đối chiếu trên nhánh `feat/ui-redesign-and-agent-improvements` tại commit `6710123`, gồm các thay đổi đang có trong cây làm việc. Kết quả kiểm tra chọn lọc gồm **128 kiểm thử Python 3.12 đạt** ở bộ quét khẩn, bộ chặn đầu ra, hợp đồng API, thống kê điều dưỡng và cách tính chỉ số đánh giá. **18 kiểm thử frontend đạt** ở hành trình người bệnh và điều hướng. Nhóm kiểm thử API dùng SQLite và mô hình giả lập. Tình trạng bản triển khai live, dữ liệu production, phê duyệt corpus và kết quả E2E với Postgres/provider cần xác minh ở giai đoạn 0. Các giai đoạn và ngưỡng trong kế hoạch là đề xuất để duyệt.

## 8. Trạng thái triển khai (cập nhật 05/12/2026)

Các quyết định ở §6 đã được duyệt theo phương án đề xuất. Lý do và các quyết định thiết kế đi kèm nằm ở [ADR-0001](adr/ADR-0001-simple-agent-main-flow.md). Kiểm chứng: 1.392 kiểm thử Python đạt (10 bỏ qua, 16 xfail), 28 kiểm thử eval đạt và 490 kiểm thử frontend đạt. Toàn bộ chạy trên SQLite với model giả lập, **chưa chạy E2E với Postgres/provider thật**.

| Mức | Hạng mục | Trạng thái | Bằng chứng |
|---|---|---|---|
| P0 | Cảnh báo lượt mở đầu tách khỏi model | **Xong.** Ca, cờ, review và sự kiện được commit và phát *trước* lời gọi model. Model treo hoặc lỗi thì vẫn trả hướng dẫn 115 (200, `degraded`). Mỗi lượt có trần thời gian. Gửi lại không tạo ca hay lượt trùng. | [API pilot](../src/api/routes_simple_triage.py), [kiểm thử độ tin cậy](../tests/test_api/test_simple_triage_reliability.py) |
| P0 | Xác nhận đã nhận cảnh báo, xử lý khi thiếu người trực | **Xong (kỹ thuật).** Có nút "Đã nhận cảnh báo" idempotent. Quá hạn thì người bệnh được hướng dẫn 115 hoặc tới cơ sở gần nhất, và hàng đợi đánh dấu "quá hạn". Ngưỡng 5 phút **cần cơ sở chốt**. | [Nurse pilot](../src/api/routes_nurse_simple.py) |
| P0 | Bộ ca lệch giữa bộ quét và kỳ vọng | **Chờ người duyệt lâm sàng.** Chưa đưa vào bộ hồi quy. | [Báo cáo bộ ca](../eval/generated_mock_v2/validation_report.md) |
| P0 | Corpus phát hành có checksum và cổng duyệt | **Xong phần cổng.** Lọc theo `authority_scope` (loại 57 tiêu chí mock). Vân tay `simple-corpus-73db27645967` gắn vào từng ca, từng quyết định và readiness. Luồng duyệt và thu hồi có người ký thuộc giai đoạn 3. | [corpus_release.py](../src/simple_agent/corpus_release.py) |
| P0 | Đo lại khả năng tiếp cận ESI 1 | **Chưa làm.** Cần đo trên bản phát hành mới. | [Vấn đề ESI 1](OPEN_ISSUE_ESI1_REACHABILITY.md) |
| P0 | `COMPLETE`/`COMPLETED`, provenance, mẫu số | **Xong cổng.** Snapshot cũ bị đánh dấu legacy. **Baseline chưa chạy lại.** | [provenance.py](../eval/simple_runtime/provenance.py), [eval/results/README.md](../eval/results/README.md) |
| P0/P1 | Ghi nguyên tử theo phiên bản, review sinh cùng ca, phân trang SQL, sự kiện bền vững | **Xong trong một tiến trình.** UPDATE có điều kiện trả 409, đã kiểm thử hai người nhận đồng thời. GET không ghi. Lọc và phân trang chạy trong SQL. Có bảng sự kiện, đọc lại theo `after_id`, đồng bộ REST khi reconnect. **Chưa thử với nhiều tiến trình hoặc replica.** | [Nurse pilot](../src/api/routes_nurse_simple.py), [case_events.py](../src/simple_agent/case_events.py) |
| P1 | Readiness, migration có phiên bản | **Xong.** Có `/health/ready` và sổ `schema_migrations` (head `0003`). **Smoke test CD vẫn gọi `/health`.** | [routes_ops.py](../src/api/routes_ops.py), [schema_migrations.py](../src/services/schema_migrations.py) |
| P1 | Tài liệu | **Một phần.** Đã sửa ghi chú Next.js 16.4.3 và thêm runbook cho `simple_agent`. `ARCHITECTURE.md` và sơ đồ màn hình chưa cập nhật theo luồng được chọn. | [RUNBOOK §7b](../RUNBOOK.md) |
| GĐ 2 | Vòng chăm sóc | **Một phần.** Người bệnh thấy trạng thái cảnh báo: chờ nhận, đã nhận hoặc quá hạn. Reconnect thì đồng bộ lại. Đã có API dòng thời gian sự kiện của ca, nhưng chưa có giao diện. Điểm vào `/home` theo hồ sơ đã có trong cây làm việc, và thẻ ca gần nhất giờ hiện trạng thái cảnh báo. Chưa làm: SLA theo ca trực, bổ sung sinh hiệu có nguồn, tái đánh giá, bàn giao giữa ca trực. | [triage-pilot](../frontend/src/app/(patient)/triage-pilot/page.tsx) |
| GĐ 3–5 | Vận hành, thử nghiệm, mở rộng | **Chưa bắt đầu.** Điều kiện chặn: có đầu mối duyệt lâm sàng và cơ sở đối tác. | — |
