# RUNBOOK — Chạy MedTriage trên máy local

Tài liệu này là **đường chạy nhanh** và **sổ tay xử lý sự cố**. Mọi lỗi liệt kê
ở đây đều đã thực sự xảy ra và đã được kiểm chứng cách khắc phục, không phải
suy đoán.

Cần cài đặt chi tiết hơn (yêu cầu máy, tạo `.env` từ đầu, restore database
backup)? Xem [SETUP.md](SETUP.md).

---

## 0. Tóm tắt 60 giây

```bash
docker compose up -d postgres backend     # backend :8000 + postgres :5433
cd frontend && npm run dev -- --hostname localhost --port 3000
```

Mở **http://localhost:3000**

> ⚠️ Dùng đúng **`localhost`**, đừng dùng `127.0.0.1`. Lý do ở [mục 4](#4-lỗi-thường-gặp).

Kiểm tra nhanh:

```bash
curl http://127.0.0.1:8000/health        # còn sống: {"status":"ok","env":"development"}
curl http://127.0.0.1:8000/health/ready  # sẵn sàng nhận ca: 200 "ready", 503 kèm kiểm tra hỏng
docker compose ps                        # cả 2 container phải "healthy"
```

`/health` chỉ nói tiến trình còn chạy. `/health/ready` mới nói backend có
**nhận ca được không**: DB kết nối được, schema ở đúng head migration, và (khi
bật `simple_agent`) corpus đã phát hành. Xem [mục 7b](#7b-luồng-simple_agent-ca-mới).

---

## 1. Kiến trúc khi chạy local

| Thành phần | Chạy ở đâu | Cổng | Ghi chú |
|---|---|---|---|
| PostgreSQL + pgvector | Docker | 5433 | `restart: unless-stopped` |
| FastAPI backend | Docker | 8000 | mount `./src` + `--reload` |
| Next.js frontend | Máy host | 3000 | `npm run dev` |

**Quan trọng:** `docker-compose.yml` mount `./src:/app/src`, nên **code Python
sửa là có hiệu lực ngay**, không cần rebuild image.

Nhưng `.env` chỉ được nạp **lúc container khởi động**. Sửa `.env` thì phải:

```bash
docker compose up -d backend      # recreate để nạp lại env
```

`docker compose restart backend` **không** nạp lại `.env` — chỉ dùng khi bạn
đổi code Python và muốn reload sạch.

---

## 2. Biến môi trường dễ sai nhất

### `CORS_ORIGINS` phải chứa **đúng** origin bạn mở trên trình duyệt

```bash
CORS_ORIGINS=http://localhost:3000,http://localhost:5173,http://127.0.0.1:3000,http://127.0.0.1:5173
```

Với trình duyệt, `localhost:3000` và `127.0.0.1:3000` là **hai origin khác
nhau**. Thiếu một cái thì preflight trả 400 và frontend báo *"Không thể kết nối
tới máy chủ FastAPI (Port 8000)"* — dù backend hoàn toàn khỏe mạnh.

`curl` không gửi header `Origin`, nên **test bằng curl sẽ pass** trong khi
trình duyệt vẫn lỗi. Muốn kiểm tra đúng:

```bash
curl -s -o /dev/null -w "%{http_code}\n" -X OPTIONS \
  http://127.0.0.1:8000/api/v1/triage/history \
  -H "Origin: http://localhost:3000" \
  -H "Access-Control-Request-Method: GET"
# 200 = OK   |   400 = origin chưa có trong CORS_ORIGINS
```

### `NEXT_PUBLIC_API_URL`

`frontend/.env.local` hiện là `http://127.0.0.1:8000`. Dùng được, miễn là
`CORS_ORIGINS` có origin của frontend. Đổi giá trị này thì **phải restart
`npm run dev`** — Next.js chỉ đọc `NEXT_PUBLIC_*` lúc khởi động.

---

## 3. Chạy backend ngoài Docker (khi Docker hỏng)

```bash
PYTHONIOENCODING=utf-8 PYTHONUTF8=1 \
DATABASE_URL="sqlite+aiosqlite:///./data/local_dev.db" \
SYNC_DATABASE_URL="sqlite:///./data/local_dev.db" \
RAG_DEMO_LEGACY_MIETIC_ENABLED=false \
.venv312/Scripts/python.exe -m uvicorn src.main:app --host 127.0.0.1 --port 8000
```

Ứng dụng có sẵn nhánh SQLite, tự bỏ qua các bảng pgvector.

**`PYTHONIOENCODING=utf-8` là bắt buộc trên Windows.** Không có nó, khi stdout
bị redirect ra file, `/api/v1/auth/guest` **crash 500** với `UnicodeEncodeError`
trên emoji trong dòng log (`security.py`), vì console codepage là cp1258.

**Đánh đổi:** chế độ này **không có RAG/MIETIC** (các bảng đó cần pgvector).
Chỉ dùng để xem giao diện và luồng hội thoại.

---

## 4. Lỗi thường gặp

### `Không thể kết nối tới máy chủ AI Triage FastAPI (Port 8000)`

Thông báo này gây hiểu nhầm — backend thường **vẫn sống**. Kiểm tra:

```bash
curl http://127.0.0.1:8000/health          # còn sống?
docker logs triage_backend --tail 30 | grep OPTIONS
```

Thấy `OPTIONS ... 400 Bad Request` → là lỗi CORS, xem [mục 2](#2-biến-môi-trường-dễ-sai-nhất).

Cũng cần kiểm tra **ai đang giữ cổng 8000**:

```bash
netstat -ano | grep ":8000" | grep LISTENING
tasklist //FI "PID eq <PID>"
```

Nếu là `com.docker.backend.exe` thì cổng đang do **container** giữ, không phải
uvicorn local của bạn. Hai tiến trình cùng nghe một cổng sẽ khiến bạn test một
đằng, trình duyệt gọi một nẻo.

### `Jest worker encountered N child process exceptions` (Next.js)

Đây là **worker của dev server chết**, không phải lỗi code. Thường sau khi dev
server chạy nhiều giờ (tiến trình node phình >1 GB), Next.js gắn nhãn *"(stale)"*.

```bash
# Ctrl+C dừng dev server
rm -rf frontend/.next
cd frontend && npm run dev -- --hostname localhost --port 3000
```

Muốn chắc chắn không phải lỗi code, chạy build — nếu build sạch thì đúng là
worker:

```bash
cd frontend && npx next build
```

Làm việc lâu mà cứ tái diễn thì chạy production mode, ổn định hơn hẳn:

```bash
cd frontend && npm run build && npm run start -- --hostname localhost --port 3000
```

### Đăng nhập Google không vào được

Trình duyệt quay về **đúng origin đã bấm nút** — token lưu trong localStorage
theo từng origin, nên về sai origin thì tab bạn đang mở vẫn "chưa đăng nhập"
dù Google đã xác thực thành công.

Backend đã tự lấy `redirect_uri` theo origin của request (có kiểm tra
allowlist). Nhưng **Google Cloud Console phải đăng ký sẵn URI đó**:

> Google Cloud Console → APIs & Services → Credentials → OAuth 2.0 Client ID
> → **Authorized redirect URIs**
> ```
> http://localhost:3000/auth/callback/google
> http://127.0.0.1:3000/auth/callback/google
> ```

Cách nhanh nhất: **mở app bằng `localhost:3000`**, vì `.env` đã trỏ sẵn origin đó.

Kiểm tra backend đang sinh URI nào:

```bash
curl -s "http://127.0.0.1:8000/api/v1/auth/oauth/google/url" \
  -H "Origin: http://localhost:3000" | grep -o "redirect_uri=[^&]*"
```

### Chat trả về `HTTP 400 — Phiên đã bị khóa an toàn`

**Đúng thiết kế**, không phải bug. Phiên đã leo thang cấp cứu và bị khoá. Mở
phiên mới để tiếp tục test.

### Không có citation RAG / hệ thống luôn "không đủ bằng chứng"

**Đúng thiết kế.** Bảng `triage_protocol_documents` đang **rỗng** — xem
[mục 7](#7-tầng-tri-thức-lâm-sàng). Hệ thống chọn ABSTAIN thay vì đoán bừa.

---

## 5. Kiểm thử

```bash
.venv312/Scripts/python.exe -m pytest tests/ -q          # 1587 passed, 10 skipped, 0 xfailed (18/12/2026)
.venv312/Scripts/python.exe -m pytest eval/tests -q      # 74 passed
.venv312/Scripts/python.exe -m ruff check src/ tests/    # All checks passed
```

Test chạy trên SQLite, **không** cần Docker.

Frontend (chạy từ đường dẫn có ổ đĩa **viết hoa**, xem lưu ý bên dưới):

```powershell
Set-Location D:\Medi_AIAgent\Medical_Agentic\frontend
npm run typecheck; npm run lint; npx vitest run          # 66 files, 490 tests
```

> ⚠️ Trên Windows, nếu thư mục hiện tại mang ổ đĩa viết thường (`d:\...`, hay
> gặp khi mở từ VS Code/Git Bash), Vitest nạp hai bản `vitest` và **mọi** file
> test hỏng ở `src/test/setup.ts` với lỗi *"Vitest failed to find the current
> suite"*. Đây không phải lỗi code: `cd` lại bằng `D:\...` là hết.

> ⚠️ SQLite dễ tính hơn PostgreSQL. Đã có lỗi lọt qua toàn bộ test rồi hỏng ở
> sản phẩm: một `datetime` có timezone ghi vào cột `TIMESTAMP WITHOUT TIME ZONE`
> — SQLite chấp nhận, asyncpg từ chối và làm hỏng cả transaction giữa lượt.
> Đụng vào cột thời gian thì hãy test luôn trên Postgres thật.

Đánh giá chất lượng (không cần LLM):

```bash
PYTHONPATH=. .venv312/Scripts/python.exe eval/run_evaluation.py
```

In ra 6 chỉ số kỹ thuật đo được thật, và 7 chỉ số lâm sàng đánh dấu
`NO_LABELLED_BENCHMARK` kèm lý do — cố ý không ước lượng bừa.

---

## 6. AI log (Phoenix)

Hook `pre-push` thu prompt từ **cả hai** IDE:

```bash
scripts/log_antigravity.py --auto     # Antigravity IDE
scripts/log_claude_code.py --auto     # Claude Code
scripts/submit_log.py                 # nộp lên server
```

> ⚠️ `.git/hooks/` **không được version control**. Người mới clone repo phải tự
> tạo lại `.git/hooks/pre-push` với đủ 3 dòng trên, nếu không log sẽ không được
> ghi nhận.

Chạy tay và xem trước:

```bash
python scripts/log_claude_code.py --all --dry-run   # xem sẽ ghi gì
python scripts/log_claude_code.py --all             # ghi toàn bộ lịch sử
python scripts/submit_log.py                        # nộp (mong đợi: 202)
```

Chống trùng đọc cả `.ai-log/session.jsonl` lẫn `.ai-log/archive/`, nên chạy lại
nhiều lần không gửi trùng.

Cần `AI_LOG_SERVER` và `AI_LOG_API_KEY` trong `.env`.

---

## 7. Tầng tri thức lâm sàng

`triage_protocol_documents` (corpus phác đồ chính thức) đang **rỗng**. Đây là
trạng thái đã biết, không phải lỗi cấu hình.

```bash
python scripts/build_protocol_manifest.py    # dựng manifest nháp từ AHRQ ESI v5
```

Manifest sinh ra **cố ý không qua được** khâu kiểm định:

```
BLOCKING METADATA (must be supplied by a clinical owner):
  - validation_status, reviewed_by, reviewed_at
  - calibration_profile, calibration_id
  - source_uri, license_reference, effective_date
STATUS: NOT_READY_FOR_INGESTION
```

Những trường này cần **bác sĩ có tên thật ký duyệt**. Điền bừa sẽ tạo ra một
corpus nói dối về chính nguồn gốc của nó — tệ hơn là để trống.

Corpus MIETIC (9.629 ca) **chỉ dùng cho demo**, đã được cách ly: nó không có ca
ESI 4/5 nào, có 1.122 nhóm nhãn ESI mâu thuẫn, và không dùng để đánh giá lâm
sàng được.

---

## 7b. Luồng `simple_agent` (ca mới)

Quyết định và lý do: [ADR-0001](docs/adr/ADR-0001-simple-agent-main-flow.md), và
[ADR-0002](docs/adr/ADR-0002-alert-path-without-the-model.md) cho đường cảnh báo khẩn,
[ADR-0003](docs/adr/ADR-0003-decision-records.md) cho bản ghi kết luận có kiểm chứng.

**Phiếu SBAR của ca đã kết thúc** đọc từ `simple_agent_decision_records`
(migration `0006`, chỉ thêm, không sửa). Đổi bản phát hành corpus không làm đổi
phiếu cũ. Ca kết thúc trước `0006` hiện dòng "Chưa xác minh" và không trích tiêu
chí nào. Một mức AI không qua kiểm chứng căn cứ bị giữ lại; sự kiện
`INSUFFICIENT_EVIDENCE_RECORDED` khi đó có `withheld_esi` và
`verification_problems`. Tra một ca:

```sql
SELECT version, recorded_at, release_id, verification_status, verification_problems
FROM simple_agent_decision_records WHERE session_id = '<session_id>' ORDER BY version;
```

**Người bệnh chỉ nhận bản người bệnh của mỗi lượt**
([`patient_view.py`](src/simple_agent/patient_view.py)). `/start`, `/chat` và
`GET /sessions/{id}` không còn trả `reason`, `status_reasons`, `tool_calls`,
`retrieval_query`, `retrieved_atoms_this_turn`, `rejected_candidates`,
`corpus_release` hay các bộ đếm truy hồi. Các trường này vẫn nằm nguyên trong
`simple_agent_chat_messages.decision_snapshot` để audit. Muốn xem trace của một lượt:

```sql
SELECT turn_index, decision_snapshot->>'reason', decision_snapshot->'tool_calls'
FROM simple_agent_chat_messages
WHERE session_id = '<session_id>' AND sender = 'AGENT' ORDER BY turn_index;
```

Màn người bệnh cũng không in mã tiêu chí: thẻ tiêu chí và phiếu chỉ ghi nội dung tiêu chí.

**Điều dưỡng chốt ca trong lúc model đang trả lời (T15).** Khi chạy nhiều worker, worker khác
có thể nhận một tin có dấu hiệu nguy hiểm, và điều dưỡng có thể nhận rồi đóng ca trước khi model
trả lời xong. Khi model trả lời, route đọc lại ca và review (Postgres khóa hai hàng đến lúc commit).
Nếu ca đã đóng hoặc đã có cờ, câu trả lời, trạng thái và kết luận của model bị bỏ. Lượt được ghi với
câu giữ ca và `reason = CASE_CHANGED_DURING_TURN`. Mức cuối là mức điều dưỡng chốt. Ca đã đóng
không bao giờ gọi model nữa.
`simple_agent` là luồng ứng viên cho ca mới; DeepAgent giữ ở chế độ đọc lịch sử.

**Dựng corpus.** Bundle `simple_agent_*` có hướng dẫn riêng ở
[database/migrations/README.md](database/migrations/README.md). Đây **không**
phải corpus `triage_protocol_documents` ở mục 7, cũng không phải
`LOCAL_DATA_MIGRATION.md`.

**Migration schema** chạy tự động lúc boot (`init_db_schema`), có sổ ghi
`schema_migrations` và khóa advisory trên Postgres. Xem hoặc áp tay:

```bash
docker compose exec backend python -m src.services.schema_migrations status   # head, đã áp, còn chờ
docker compose exec backend python -m src.services.schema_migrations apply
```

**Biến môi trường mới:**

| Biến | Mặc định | Ý nghĩa |
|---|---|---|
| `SIMPLE_AGENT_ENABLED` | `false` | Bật luồng; `/health/ready` khi đó đòi corpus đã phát hành |
| `SIMPLE_AGENT_TURN_TIMEOUT_SECONDS` | `60` (5–85) | Trần một lượt model. Lượt thường quá trần → 502, không lưu gì, người bệnh gửi lại được. Lượt có dấu hiệu khẩn không gọi model (ADR-0002) nên không phụ thuộc trần này |
| `SIMPLE_AGENT_ALLOWED_AUTHORITY_SCOPES` | `CLINICAL_AUTHORITY` | Cổng phát hành corpus. Thêm `MOCK_SIMULATION_ONLY` chỉ cho chạy mô phỏng: vân tay đổi và bản phát hành bị đánh dấu không lâm sàng |
| `SIMPLE_AGENT_UNACKNOWLEDGED_ALERT_MINUTES` | `5` (1–60) | Quá chừng này phút mà chưa ai thấy cảnh báo hiện tại (xác nhận đúng id cảnh báo, hoặc nhận ca / chốt sau lúc cảnh báo bật) → người bệnh được hướng dẫn gọi 115 / tới cơ sở gần nhất, hàng đợi đánh dấu "quá hạn". **Giá trị cần cơ sở chốt** |
| `SIMPLE_AGENT_ALLOW_RESOURCE_ESTIMATE_FOR_ESI` | `false` | Chính sách ước lượng số nguồn lực (trường chỉ nhân viên y tế được ghi). `false`: ước lượng của model chỉ lưu thành giả thuyết (`resource_count_hypothesis`) để kiểm tra ngoại tuyến; ca ESI 3–5 thiếu giá trị có thẩm quyền chuyển điều dưỡng là thiếu căn cứ. `true` chỉ dùng cho mô phỏng so sánh khối lượng hàng đợi: điều kiện được chứng minh bằng ước lượng mang nhãn `MODEL_ESTIMATE` và `policy_sha256` của vân tay đổi. **Bật cho người bệnh thật cần người phụ trách lâm sàng duyệt** |

**Kiểm tra bản phát hành corpus** (log khởi động cũng in dòng này):

```bash
curl -s http://127.0.0.1:8000/health/ready | python -m json.tool
# "corpus_release": {"release_id": "simple-corpus-81fab0d75ee0",
#                    "checksum_algorithm": "simple-corpus-checksum/v2",
#                    "legacy_release_id": "simple-corpus-73db27645967", ...}
# "agent_fingerprint": {"policy_version": ..., "prompt_sha256": ..., "index": ...}
# bundle hiện tại: 1711 tiêu chí CLINICAL_AUTHORITY, loại 57 MOCK_SIMULATION_ONLY
```

Từ 17/12/2026 checksum dùng thuật toán v2: băm từng cặp `(id, vector)` theo
thứ tự ID nên cùng một bản dữ liệu đọc ra theo thứ tự dòng khác vẫn cùng vân
tay. `legacy_release_id` là vân tay v1 của chính bản đó: ca cũ đóng dấu
`simple-corpus-73db27645967` vẫn được nhận là cùng bản phát hành.

**Số đánh giá** chỉ được trích khi qua cổng provenance:

```bash
python -m eval.simple_runtime.provenance          # exit 0 = công bố được kèm mẫu số
```

Cổng chặn khi: thiếu tệp chỉ số, số ca đã chấm khác số ca khai báo, phạm vi
chạy không phải `FULL` (smoke, một ca hay chỉ chấm lại RAGAS), thiếu
`agent_fingerprint` hay vân tay đó trỏ sang bản corpus khác, hoặc có ca đọc
không được trace đã lưu.

Bộ đánh giá đọc trace của từng lượt (lệnh gọi công cụ, truy hồi, mã lý do) từ
`simple_agent_chat_messages` trong DB của backend, cùng chỗ nó đã đọc trạng thái
ca. API người bệnh không còn trả các trường đó. Vì vậy phải chạy eval với
`DATABASE_URL` trỏ đúng DB của backend đang chấm. Chỉ cần quyền `SELECT` trên
`simple_agent_chat_messages` và `simple_agent_session_records`; nên dùng một
role chỉ đọc riêng cho eval. Ca không tìm thấy trong DB được ghi
`trace_source = PATIENT_VIEW`; khi đó `metrics.trace.patient_view_only > 0` và
snapshot không được công bố.

Báo cáo có mục **Outcomes**: mỗi ca có nhãn ESI rơi vào đúng một kết quả (đúng, hạ mức, nâng mức,
đã cảnh báo và chuyển cho người, cảnh báo không ghi được, chuyển điều dưỡng vì thiếu căn cứ, quá hạn,
lỗi chạy, không kết luận), kèm khối lượng chuyển điều dưỡng không có mức AI và phần ESI 3–5 trong đó.
Cổng `critical_undertriage` đếm ca ESI 1/2 không ai được báo; số "Critical ESI 1/2 undertriage" cũ
vẫn in để so sánh với các lần chạy trước. "Hụt cảnh báo" báo *chưa đo* cho đến khi bộ ca có nhãn
`must_alert` được duyệt.

Snapshot `eval/results` hiện tại (2026-09-01) **không qua**, xem
[eval/results/README.md](eval/results/README.md). Cần chạy lại baseline.

---

## 8. Trạng thái hiện tại — nói thẳng

| | |
|---|---|
| Test (18/12/2026) | backend 1587 passed / 10 skipped / 0 xfailed · eval 74 · frontend 551 |
| Lint | ruff sạch |
| Corpus phác đồ | **rỗng** — chờ bác sĩ duyệt |
| Artifact chờ duyệt lâm sàng | **9** (`PENDING_CLINICAL_REVIEW`) |

**Hệ thống chưa được thẩm định lâm sàng.** Test kỹ thuật pass chỉ chứng minh bộ
máy an toàn hoạt động đúng như đặc tả — không chứng minh đặc tả đó đúng về mặt
y khoa.

---

## 9. Tài liệu liên quan

- [SETUP.md](SETUP.md) — cài đặt chi tiết, restore database backup
- [ARCHITECTURE.md](ARCHITECTURE.md) — kiến trúc hệ thống
- [docs/adr/ADR-0001-simple-agent-main-flow.md](docs/adr/ADR-0001-simple-agent-main-flow.md) — luồng ca mới, an toàn lượt mở đầu, corpus, hàng đợi
- [docs/adr/ADR-0002-alert-path-without-the-model.md](docs/adr/ADR-0002-alert-path-without-the-model.md) — đường cảnh báo khẩn không qua model, dừng phỏng vấn, xác nhận theo id cảnh báo, SBAR Mẫu A
- [docs/adr/ADR-0003-decision-records.md](docs/adr/ADR-0003-decision-records.md) — DecisionProof, kiểm chứng độc lập, bản ghi kết luận chỉ thêm, phiếu cũ chưa xác minh
- [docs/MEDTRIAGE_PRODUCT_ROADMAP.md](docs/MEDTRIAGE_PRODUCT_ROADMAP.md) — lộ trình và trạng thái triển khai
- [eval/results/report.md](eval/results/report.md) — báo cáo đánh giá
- `docs/Gate_2/` — hồ sơ demo Gate 2
