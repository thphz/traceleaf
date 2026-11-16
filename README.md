<p align="center">
  <img src="assets/traceleft-logo-new.jpg" alt="TraceLeaf Logo" width="480">
</p>

# 🍃 TraceLeaf

> **LLM Observability & Cost-Aware Tracing trên MongoDB**
>
> Theo dõi ngữ nghĩa – Tính đúng chi phí cache-aware – Chặn vòng lặp agent – Phát hiện ảo giác bất đồng bộ.

[![Python 3.12](https://img.shields.io/badge/Python-3.12-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![MongoDB 7.0+](https://img.shields.io/badge/MongoDB-%3E%3D7.0-47A248?logo=mongodb&logoColor=white)](https://www.mongodb.com/)
[![pymongo](https://img.shields.io/badge/pymongo-4.x-4BA758)](https://pymongo.readthedocs.io/)
[![OTel GenAI](https://img.shields.io/badge/OTel-GenAI-blueviolet)](https://opentelemetry.io/)
[![OpenInference](https://img.shields.io/badge/OpenInference-compatible-orange)](https://github.com/Arize-ai/openinference)
[![Status](https://img.shields.io/badge/Status-P0--P7%20completed-green)](./docs/)
[![License](https://img.shields.io/badge/License-MIT-green)](./LICENSE)

📚 Đồ án môn học — *Nghiên cứu kiến trúc nền tảng LLM Observability và quản trị chi phí dựa trên MongoDB* (HUIT, 08/10 – 04/11/2026).

---

## 📖 Mục lục

- [Vì sao TraceLeaf?](#-vì-sao-traceleaf)
- [Tính năng nổi bật](#-tính-năng-nổi-bật)
- [Kiến trúc tổng quan](#️-kiến-trúc-tổng-quan)
- [Mô hình dữ liệu](#️-mô-hình-dữ-liệu)
- [Công thức chi phí cache-aware](#-công-thức-chi-phí-cache-aware)
- [Cấu trúc repo](#-cấu-trúc-repo)
- [Yêu cầu hệ thống](#️-yêu-cầu-hệ-thống)
- [Cài đặt nhanh](#-cài-đặt-nhanh)
- [Chạy demo end-to-end](#-chạy-demo-end-to-end)
- [Dashboard realtime & dùng thật](#️-dashboard-realtime--dùng-thật)
- [Kiểm thử & bất biến](#-kiểm-thử--bất-biến)
- [Hiệu năng & mở rộng](#-hiệu-năng--mở-rộng)
- [Nguồn telemetry thật từ OpenCode](#-nguồn-telemetry-thật-từ-opencode)
- [Roadmap 4 tuần](#️-roadmap-4-tuần)
- [Đội ngũ](#-đội-ngũ)
- [Tài liệu](#-tài-liệu)
- [Giấy phép & đóng góp](#-giấy-phép--đóng-góp)

---

## 💡 Vì sao TraceLeaf?

APM truyền thống chỉ biết **HTTP 200 + độ trễ**, nhưng với LLM:

| Vấn đề thực tế | APM thấy gì? | TraceLeaf thấy gì? |
|---|---|---|
| Trả lời mượt mà nhưng **ảo giác**, sai tài liệu | ✅ 200 OK, 800ms | 🚨 `hallucination.flag=true`, score 0.92 |
| Agent **lặp vô hạn**, đốt tiền | ✅ throughput cao | 🛑 Circuit breaker ngắt ở span #51 |
| Prompt cache hit mà vẫn **tính tiền sai** | ❌ không biết cache | 💰 Tách `cache_read` khỏi `input` (non-double-counting) |
| Đổi giá model theo ngày | ❌ giá cứng | 📅 Pricing theo cửa sổ `effective_from → effective_to` |
| Không biết câu nào tốn bao nhiêu | ❌ chỉ biết tổng bill | 🔍 Cây Trace → Span tới từng tool/LLM call |

**Triết lý:** mọi con số trong báo cáo đều **tái tạo được bằng script** — không có số điền tay. Chuỗi `reset → init → seed → simulate → demo` cho kết quả deterministic với `RANDOM_SEED=42`.

---

## ✨ Tính năng nổi bật

- 🔭 **Distributed tracing chuẩn kép** — OTel GenAI (`gen_ai.*`) + OpenInference (`LLM / AGENT / TOOL / RETRIEVER / CHAIN / EMBEDDING`)
- 💰 **Cost engine cache-aware** — công thức 4.1–4.4, case kiểm chứng `0.00753 USD`, giá động theo thời gian
- 🚦 **Budget 3 tầng** — `50% WARN → 80% WARN → 100% HARD`, chống bắn lặp bằng `triggered[]`, atomic `$inc`
- 🛑 **Circuit breaker & Early Breaker** — ngắt agent loop (≥ 50 spans) + burn-rate theo phút + ngắt sớm bằng System One Model (Jev-1.14 `choice`)
- 🧠 **Hallucination worker bất đồng bộ** — Change Streams → NLI / TypeSafe Jev-1.14 (`noul`/`score`) + LLM-as-a-Judge sampling 10%
- 🤖 **Collector OpenCode** — ingest session agent thật → đối chiếu cost tự tính vs OpenCode báo
- 📊 **Aggregation $percentile & $graphLookup** — P50/P95/P99 latency + TTFT theo model (t-digest) + duyệt đồ thị đệ quy cây trace
- 🗄️ **Kỹ nghệ NoSQL & Schema Validator** — `$jsonSchema` strict (bắt mã lỗi 121) + 5 chỉ mục compound/partial/TTL + Explain Plan trực quan đối chứng COLLSCAN vs IXSCAN
- 📈 **Lịch sử chi phí và chất lượng** — materialized view `history_daily` tổng hợp mọi loại span theo ngày UTC, workspace, loại span và model; làm mới thủ công, tách chi phí chưa tính và evaluator.
- 🔎 **Toàn vẹn dữ liệu** — kiểm tra chỉ đọc trên snapshot MongoDB, đối chiếu trace/span, tham chiếu, materialized view, trạng thái xử lý và ngân sách; xuất kết quả JSON.


---

## 🏗️ Kiến trúc tổng quan

```mermaid
flowchart LR
    SIM["simulator.py - 200 traces mo phong"] --> SPANS[("spans - pending")]
    OC["opencode_collector.py - session agent that"] --> SPANS
    SPANS -- "change stream: insert" --> WORKER["eval_worker - NLI + Judge"]
    WORKER -- "$set completed / flag" --> SPANS
    SPANS -- "usage + model + time" --> COST["cost_engine 4.1-4.4"]
    COST -- "$set cost_usd, $inc trace" --> TRACES[("traces - total_cost_usd")]
    COST -- "charge()" --> ALERT["budget_alert 50/80/100"]
    ALERT --> BUDGET[("budgets + alerts")]
    SPANS --> PIPE["model_report / trace_tree"]
    TRACES --> PIPE
    PIPE --> DEMO["run_demo.py"]
```

**Luồng sự kiện:** các module trao đổi qua MongoDB; `cost_engine` gọi `budget_alert` để cập nhật chi phí và cảnh báo trong cùng transaction.

```text
simulator --(insert span, status=pending)--> db.spans
opencode_collector --(insert span that, tag=opencode)--> db.spans
db.spans --(change stream + quet pending, claim nguyen tu)--> eval_worker --> completed/flag
cost_engine: doc usage + model + time -> transaction [span + trace + budget + alerts]
thieu bang gia: span giu cost_usd=null, bo sung gia roi chay lai
```

---

## 🗃️ Mô hình dữ liệu

Database **`traceleaf`** — toàn bộ dùng **Regular Document Collections**.

| Collection | Vai trò | Trường chính |
|---|---|---|
| `traces` | Một phiên agent hoàn chỉnh | `workspace_id`, `conversation_id`, `total_tokens{input, output, cache_read, cache_write, reasoning}`, `total_cost_usd`, `has_hallucination`, `tags[]` |
| `spans` | Từng mắt xích (LLM/TOOL/AGENT) | `trace_id`, `parent_span_id`, `span_kind`, `usage{5 loại token}`, `cost_usd`, `evaluations{hallucination, status}` |
| `model_pricing` | Bảng giá động theo thời gian | `provider`, `model_pattern` (regex), `effective_from/to`, `rates{...}` |
| `budgets` | Ngân sách theo workspace | `budget_limit_usd`, `current_spend_usd`, `triggered[]`, `circuit_breaker_open` |
| `alerts` | Lịch sử cảnh báo (sinh runtime) | `level: WARN_50 / WARN_80 / HARD_100 / CIRCUIT_BREAKER` |
| `history_daily` | Báo cáo dẫn xuất tạo khi làm mới | Bucket theo ngày UTC, workspace, loại span, provider, model và evaluator; metadata lần tổng hợp |

> `alerts` **không có validator và không thuộc 4 collections tạo ở P1**. `history_daily` là collection dẫn xuất có validator riêng, được dashboard tạo khi làm mới báo cáo, không thuộc P1 và không thay thế dữ liệu nguồn.

---

## 🧮 Công thức chi phí cache-aware

> Nguyên tắc **non-double-counting** (OTel): `cache_read` là **tập con** của `input` — phải trừ ra trước khi nhân giá uncached. `cost_engine` raise `ValueError` nếu `cache_read > input`.

```text
(4.1)  C_span   = C_input + C_output (+ C_tool neu co)
(4.2)  C_input  = T_uncached * P_uncached + T_cache_read * P_cache_read + T_cache_write * P_cache_write
               voi T_uncached = T_input - T_cache_read
(4.3)  C_output = T_output * P_standard_output + T_reasoning * P_reasoning_output
(4.4)  C_trace  = SUM C_span(i), i = 1..k
```

Lookup giá: `model_pattern` khớp regex **VÀ** `effective_from <= start_time < effective_to` (null = vô hạn) — nhiều bản ghi thì lấy bản mới nhất.

**Case kiểm chứng** (gpt-4o, kỳ Q3: uncached 2.50 / cache_read 1.25 / output 10.00):

```text
input=2100, cache_read=1536, output=420
T_uncached = 2100 - 1536 = 564
C_input  = (564 * 2.50 + 1536 * 1.25) / 10^6 = 0.00333
C_output = 420 * 10.00 / 10^6                = 0.00420
C_span ~ 0.00753 USD  (unit test assert +-1e-5)
```

Làm tròn **5 chữ số thập phân**, dung sai đối chiếu trace `1e-6`.

Tính phí cần MongoDB replica set hoặc mongos: span, tổng trace, ngân sách và cảnh báo được ghi trong cùng transaction. Span đã có `cost_usd` từ phiên bản cũ được coi là đã tính; nếu dữ liệu cũ từng ghi dở, cần đối chiếu và phục hồi thủ công.
Khi OpenCode cập nhật usage/model của span đã tính phí, hệ thống giữ contribution đã áp dụng và chỉ cập nhật chênh lệch chi phí/token trong transaction. Khoản giảm không xóa cảnh báo đã phát hoặc tự đóng/mở lại breaker; dữ liệu cũ từng mất dấu khoản đã charge cần đối soát thủ công.

---

## 📁 Cấu trúc repo

```text
traceleaf/
├── README.md                    # <-- bạn đang đọc
├── requirements.txt             # phiên bản phụ thuộc trực tiếp
├── .env.example                 # MONGO_URI, DB_NAME, RANDOM_SEED, ...
├── .gitignore
├── AGENTS.md                    # quy tắc làm việc cho AI agent
├── LICENSE                      # MIT
├── assets/                      # logo TraceLeaf
├── run_demo.py                  # orchestrator end-to-end (P6, ĐÃ CÓ)
├── run_dashboard.py             # launcher dashboard và OpenCode
├── mongo/
│   ├── 00_reset.js              # drop database (P1)
│   ├── 01_collections.js        # createCollection + $jsonSchema (P1)
│   ├── 03_seed.js               # model_pricing 2 kỳ + giá glm-5.3-flash (P2b) + 4 giá openrouter (15/10) + budget 5 USD + trace tĩnh
│   └── 02_indexes.js            # compound + partial + TTL (P5, ĐÃ CÓ)
├── src/
│   ├── __init__.py              # package marker (P2)
│   ├── config.py                # đọc .env, hằng số ngưỡng (ĐÃ CÓ)
│   ├── simulator.py             # sinh trace/span + 4 ca đặc biệt (P2)
│   ├── opencode_collector.py    # thu session thật từ OpenCode server (P2b)
│   ├── cost_engine.py           # công thức 4.1-4.4 (P3)
│   ├── budget_alert.py          # 3 tầng cảnh báo + circuit breaker (P4a)
│   ├── eval_worker.py           # worker NLI/judge bất đồng bộ (P4b)
│   ├── history_report.py        # báo cáo lịch sử materialized và benchmark cách ly
│   ├── data_integrity.py        # kiểm tra snapshot chỉ đọc và demo cách ly
│   └── dashboard.py             # dashboard Flask + SSE realtime (P7, ĐÃ CÓ)
├── pipelines/
│   ├── model_report.js          # $percentile theo model (P5, ĐÃ CÓ)
│   └── trace_tree.js            # tái lập cây trace (P5, ĐÃ CÓ)
├── templates/
│   └── dashboard.html           # UI dashboard 9 trang
├── static/
│   ├── dashboard.css            # style ops-console Light-first + dark mode (P7)
│   └── dashboard.js             # fetch JSON + SSE realtime + router hash (P7)
├── tests/
│   ├── test_opencode_collector.py # 7 case mapping + idempotency + cursor + re-ingest (P2b, ĐÃ CÓ)
│   ├── fixtures/                # snapshot API v2 thật (session + messages)
│   ├── test_cost_engine.py      # 4 case (P3)
│   ├── test_eval_worker.py      # NLI deterministic + live Jev-1.14 (P4b, ĐÃ CÓ)
│   ├── test_dashboard.py        # API + SSE + NoSQL engine stats/explain (P7, ĐÃ CÓ)
│   ├── test_dashboard_regressions.py # retry ingest và sandbox
│   ├── test_history_report.py   # báo cáo lịch sử, API và refresh cách ly
│   ├── test_data_integrity.py   # kiểm thử đối soát snapshot và API
│   ├── test_run_dashboard.py    # timeout và dừng tiến trình
│   └── test_budget_alert.py     # ngưỡng 50/80/100 + breaker + semantic loop Jev (P4a, ĐÃ CÓ)
├── results/                     # kết quả chạy phục vụ báo cáo (P5-P6)
└── docs/                        # nghiên cứu, kế hoạch, đề cương
```

> Trạng thái hiện tại (W2–W4): Hoàn thành toàn bộ code P0–P7 (15/10/2026). P1 xong; P2b xong (`opencode_collector.py`, OpenCode v2.0.26, `model_pricing.countDocuments() = 7`, live 155 spans tag `opencode`). P2 xong (`--traces 200` trên MongoDB thật: 803 spans, ca `agent_loop` đúng 60 span, deterministic). P4a xong (`src/budget_alert.py` + 10 tests pass trên MongoDB thật, 3 mốc cảnh báo không lặp, circuit breaker ngắt theo span count/burn rate và ngắt sớm semantic loop qua TypeSafe Jev-1.14, xong 13/10-15/10). P3 xong 15/10 (`src/cost_engine.py` + `tests/test_cost_engine.py`: pass 19/19 trên MongoDB thật, C1 = 0.00753; hook `charge()` đã nối P4a; `ws_test_p3` sạch, `ws_banking` nguyên vẹn). P4b xong 15/10 (`src/eval_worker.py` + `tests/test_eval_worker.py`: pass 15/15 trên MongoDB thật, span `pending→completed`, trace cha `has_hallucination:true`, tích hợp TypeSafe Jev-1.14). P5 xong 15/10 (`mongo/02_indexes.js`, `pipelines/model_report.js`, `pipelines/trace_tree.js`, explain before/after chứng minh `totalDocsExamined` giảm rõ rệt, kết quả lưu `results/*.sample.json`). P6 xong 15/10 (`run_demo.py` chạy trọn 10 bước, checklist bước 9 PASS liên tiếp 3 lần). P7 xong 15/10 (dashboard Flask + SSE realtime 7 trang: Overview/Traces/Ảo giác/Ngân sách/Bảng giá/Tối ưu NoSQL/Trực tiếp, API đọc + ghi hạn chế có xác nhận). Toàn bộ 76 unit/integration tests pass.


**Vì sao tách `traces` / `spans`?** Một phiên agent dài có hàng trăm span — nhét chung sẽ chạm giới hạn **16MB BSON**.

---

## 🖥️ Yêu cầu hệ thống

| Thành phần | Yêu cầu | Ghi chú |
|---|---|---|
| MongoDB Community Server | **>= 7.0** (cần `$percentile`) | Khuyến nghị 8.x, chạy service local |
| mongosh | bản mới | chạy script init/seed |
| Python | **3.12** | `pip install -r requirements.txt` |
| OpenCode (tùy chọn, P2b) | v2.0.26 (pin) | agent coding OSS = nguồn telemetry thật |

> BẮT BUỘC: **single-node replica set** — Change Streams (eval worker) KHÔNG chạy trên standalone.

---

## 🚀 Cài đặt nhanh

### 1. MongoDB single-node replica set

```powershell
# 1. Cài MongoDB Community 8.x (MSI), giữ service MongoDB (port 27017)
# 2. Thêm vào C:\Program Files\MongoDB\Server\8.0\bin\mongod.cfg:
# replication:
#   replSetName: rs0

# 3. Khởi động lại service (PowerShell Admin):
Restart-Service MongoDB

# 4. Khởi tạo replica set + smoke test:
mongosh --quiet --eval "rs.initiate()"
mongosh --quiet --eval "db.hello().isWritablePrimary"  # phải trả true
```

### 2. Python + repo

```bash
cd /d/TraceLeaf
python -m venv .venv && source .venv/Scripts/activate
pip install -r requirements.txt

cp .env.example .env
python -c "from src.config import MONGO_URI; print(MONGO_URI)"
```

8 biến lõi nằm trong `.env.example`; `OPENROUTER_API_KEY` và `ENABLE_EXTERNAL_EVAL=false` là tùy chọn. Jev mặc định tắt; chỉ bật khi có key và chấp nhận gửi telemetry ra ngoài. Evaluation và semantic có hạn mức riêng: tối đa 3 yêu cầu/60 giây/process mỗi luồng. Demo dùng mock deterministic.

### 3. Khởi tạo database (P1)

```bash
mongosh "$MONGO_URI" mongo/00_reset.js
mongosh "$MONGO_URI" mongo/01_collections.js
mongosh "$MONGO_URI" mongo/03_seed.js
mongosh --quiet --eval "db.model_pricing.countDocuments()"   # kỳ vọng: 7 (2 kỳ gpt-4o + 1 glm z.ai + 4 openrouter 15/10)
```

---

## 🎬 Chạy demo end-to-end

```bash
python run_demo.py            # trọn kịch bản
python run_demo.py --step 3   # chạy riêng bước 3 để debug
```

| Bước | Việc làm | Kỳ vọng |
|---|---|---|
| 1 | `reset` + `init` + `seed` | 4 collections + 7 dòng giá + budget 5 USD |
| 2 | Worker + `simulator.generate(200)` | ~600-900 spans; ca loop đúng 60 span |
| 3 | `cost_engine` duyệt span | In 5 trace đắt nhất; SUM span = trace total |
| 4 | Budget timeline 50/80/100 | Các mốc đã đạt được cảnh báo đúng một lần; demo mặc định chạm 50% |
| 5 | Circuit breaker | Trace `agent_loop` bị chặn (~span #51) |
| 6 | Worker | Span `pending -> completed`; trace có `has_hallucination` |
| 7 | Aggregation | Bảng P50/P95/P99 + cost theo model |
| 8 | Index before/after | Bảng so sánh `explain()` |
| 9 | Tổng kết | Checklist PASS/FAIL |
| 10 (live) | Collector OpenCode | Cây trace thật + đối chiếu cost |

**Bốn ca đặc biệt** (lọc qua `tags`):

| Ca | tags | Mô tả | Kích hoạt gì |
|---|---|---|---|
| Thường | `normal` / `cached` | cache hit/miss trộn lẫn | Công thức 4.2 |
| Lặp vô hạn | `agent_loop` | 60 span (50 OK + 10 `CIRCUIT_OPEN`) liên tiếp ~120s | Circuit breaker ngắt từ span #51 |
| Ảo giác | `hallucination` | 5 span mâu thuẫn ngữ cảnh | Worker gắn cờ |
| Biên giá | `pricing_boundary` | 2 span giống hệt trước/sau `2026-10-01` | Giá động Q2 > Q3 |


---

## 🖥️ Dashboard realtime & dùng thật (P7)

```powershell
.venv\Scripts\python -m src.dashboard --port 5000   # mở http://127.0.0.1:5000
```

Dashboard chỉ bind loopback. Mọi POST phải dùng JSON và header `X-TraceLeaf-Request: 1`; nếu có Origin, Origin phải khớp. Đây không phải xác thực: tiến trình cục bộ vẫn có thể gọi API.

9 trang:
1. **Tổng quan** — 6 KPI cards, 4 biểu đồ Chart.js (P50/P95/P99 latency, tokens composition, workload LLM vs Tool, chi phí model), quản trị ngân sách đa workspace, thước đo Trust Score.
2. **Traces** — Waterfall Gantt Chart (Smart Scale / Real time), Split Inspector 4 tabs (I/O, Tokens & Chi phí công thức 4.1–4.4, Ảo giác, Raw JSON).
3. **Ảo giác** — Hàng đợi span bị gắn cờ bởi NLI / TypeSafe Jev-1.14 kèm thẩm định Người dùng (Đúng / Sai).
4. **Ngân sách** — Giám sát 3 tầng cảnh báo 50% / 80% / 100%, trạng thái Circuit Breaker và mở lại mạch an toàn.
5. **Bảng giá** — Định mức 7 cấu hình giá động theo thời gian kèm Máy tính mô phỏng tương tác (Interactive Cost Playground).
6. **Tối ưu NoSQL** — Phân tích nén WiredTiger, RAM Partial Index, Explain Plan trực quan đối chứng COLLSCAN vs IXSCAN, Sandbox $jsonSchema strict (mã lỗi 121), và giám sát Oplog Change Streams.
7. **Trực tiếp** — Tự động bắt telemetry từ phiên OpenCode đang chạy, tính phí và đối chiếu số liệu thời gian thực.
8. **Lịch sử** — làm mới thủ công materialized view, lọc ngày UTC/workspace/loại span/provider/model, xem chi phí đã tính, token, cache và chất lượng theo evaluator.
9. **Toàn vẹn dữ liệu** — kiểm tra chỉ đọc theo workspace hoặc toàn hệ thống; xem chi tiết và xuất JSON kết quả đang xem.

Trung tâm đối soát phân biệt **khớp**, **cần làm mới**, **chênh lệch cần kiểm tra** và **chưa đủ dữ liệu kết luận**. Các kết quả dựa trên dữ liệu còn lưu tại một snapshot, không tự sửa dữ liệu. Ngân sách không có sổ charge nên không thể chứng nhận đúng/sai theo chu kỳ từ tổng span; orphan không thể quy về một workspace khi thiếu trace cha.
Đối soát lịch sử kiểm tra cả dimension trong `_id` và các field top-level dùng để lọc/hiển thị, không xác nhận khớp khi hai biểu diễn này mâu thuẫn.

```powershell
.venv\Scripts\python -m src.data_integrity --demo --output results/data_integrity.sample.json
```

Demo tạo và dọn database tạm riêng, không thay đổi database ứng dụng.

Báo cáo Lịch sử tính trên dữ liệu nguồn còn lưu, không cập nhật thời gian thực và không phải sổ kế toán hoặc bản sao lưu. Span chưa có chi phí được đếm riêng; dữ liệu thay đổi hoặc bị TTL xóa sẽ phản ánh sau lần làm mới tiếp theo. Mốc hiển thị là thời điểm bắt đầu tổng hợp, không phải snapshot nhất quán tại một thời điểm.
Khi có tối đa 4 ngày dữ liệu, biểu đồ dùng cột kèm giá trị để dễ so sánh; ngày không có dữ liệu không được nội suy.

```powershell
.venv\Scripts\python -m src.history_report --benchmark --output results/history_report.sample.json
```

Benchmark tạo database tạm cách ly, so sánh số liệu và thời gian đọc nguồn với materialized view; không sửa DB ứng dụng.

Dùng thật với session live:

```powershell
opencode serve                                        # server REST 127.0.0.1:4096 (tự sinh password, xem log)
$env:OPENCODE_SERVER_PASSWORD="<password trong log serve>"
.venv\Scripts\python -m src.dashboard --port 5000   # trang Trực tiếp → Theo dõi đúng session ID
```

 ingestion tự tạo budget `ws_opencode`, tính cost, chấm worker và đối chiếu với số OpenCode tự báo. DB hiện tại đã xóa dữ liệu demo — chạy lại `python run_demo.py` để khôi phục khi cần.

---

## ✅ Kiểm thử & bất biến

```bash
pytest tests/ -v
python run_demo.py
```

| Cấp | Phạm vi | Ngưỡng đạt |
|---|---|---|
| Unit | `span_cost` 4 case, `charge` ngưỡng + không lặp, `nli_score` deterministic | 100% pass, < 5s |
| Integration | `reset->seed->generate(50)->cost->alerts->worker`; collector 1 session thật | Không exception |
| E2E | `run_demo.py` toàn bộ | PASS 3 lần liên tiếp |

**Checklist tự động:** validator strict, cấu hình 5 index và `$percentile` · mọi span được tính phí và SUM cost span = `total_cost_usd` (+-1e-6) · alert đúng các ngưỡng đã đạt, không lặp · không còn span `pending`/`processing` · agent loop có 50 span OK và 10 span `CIRCUIT_OPEN`.

Ba ngưỡng 50/80/100 được kiểm thử trên workspace tạm tại bước 9 và trong `tests/test_budget_alert.py`; ngân sách demo 5 USD không nhất thiết chạm đủ ba ngưỡng. Checklist không đo thời gian hoàn tất từng span.

---

## ⚡ Hiệu năng & mở rộng

```javascript
db.traces.createIndex({ workspace_id: 1, start_time: -1 });
db.spans.createIndex({ trace_id: 1, start_time: 1 });
db.spans.createIndex({ "evaluations.hallucination.flag": 1, start_time: -1 },
  { partialFilterExpression: { "evaluations.hallucination.flag": true } });
db.spans.createIndex({ "status.code": 1, start_time: -1 },
  { partialFilterExpression: { "status.code": { $in: ["ERROR", "CIRCUIT_OPEN"] } } });
db.spans.createIndex({ created_at: 1 },
  { expireAfterSeconds: 1209600, partialFilterExpression: { tags: "staging" } });
```

- **Phân vị t-digest:** `$percentile` p `[0.5, 0.95, 0.99]` cho latency + TTFT theo model.
- **Lưu trữ phân tầng:** nóng 30 ngày → ấm 90 ngày (Atlas Online Archive) → lạnh S3 Parquet; demo local dùng TTL index.
- **Bằng chứng:** `results/explain_before.json` vs `explain_after.json` → chương 6 báo cáo.

---

## 🤖 Nguồn telemetry thật từ OpenCode

Điểm nhấn của đồ án: ngoài dữ liệu mô phỏng còn ingest **session agent AI thật**.

```bash
npm install -g opencode@2.0.26      # pin version (API v2 doi shape message)
opencode serve                      # REST 127.0.0.1:4096 — API prefix /api/*
python -m src.opencode_collector --session <id>
```

| Ánh xạ | OpenCode | → TraceLeaf |
|---|---|---|
| 1 session | `session.id` | 1 trace (`workspace_id: ws_opencode`) |
| 1 message assistant | `model.id` + `tokens{input,output,reasoning,cache.read,write}` + `cost` | 1 span LLM (`operation_name: chat`) |
| 1 tool-call trong `content[]` | tên tool + `state.input/output/error` | 1 span TOOL (con của span LLM) |

- **Idempotent:** span `_id = "oc_" + messageID/partID` — chạy lại không nhân đôi.
- **Đối chiếu cost:** cost OpenCode lưu vào `io.metadata.opencode_reported_cost`; chênh lệch chỉ đến từ bảng giá.
- **NLI chấm nội dung thật** qua change streams như thường lệ.
- **Semantics tokens:** OpenCode v2 báo `input` **không** gồm `cache.read` (khác convention OTel) → collector ghi `input_tokens = input + cache.read`: giữ đúng tổng token tính phí khi đối chiếu cost, vẫn thỏa bất biến `cache_read ≤ input_tokens`.
- **Biến tùy chọn khi runtime** (ngoài 8 biến lõi): `OPENCODE_BASE_URL` (mặc định `http://127.0.0.1:4096`), `OPENCODE_SERVER_USERNAME`/`OPENCODE_SERVER_PASSWORD` (HTTP basic auth khi mở server ra ngoài máy cục bộ).

> OpenCode v2 đổi shape message (phẳng, không còn `{info, parts}`) + prefix `/api/*` — collector viết theo API v2.0.26 đã đối chiếu thật. Fallback luôn sẵn: simulator.


---

## 🗓️ Roadmap 4 tuần

```text
P0 moi truong -> P1 schema+seed -> P2 simulator --> P3 cost engine --+
                                +-> P2b collector ------------------+-> P4 alerts+worker -> P5 index -> P6 demo
```

| Phase | Tuần | PIC | Nghiệm thu |
|---|---|---|---|
| P0 Môi trường | W1 08-09/10 | Phát | `print(MONGO_URI)` in URI |
| P1 Schema + seed | W2 15-16/10 | Phát | `model_pricing.countDocuments() = 2` (lúc nghiệm thu P1; sau P2b = 3; sau seed OR 15/10 = 7) |
| P2 Simulator | W2 16-18/10 | Vinh | `spans ~ 600-900`, loop đúng 60 span |
| P2b Collector | W2 18-19/10 | Phát | span khớp message + tool part |
| P3 Cost engine | W2 18-20/10 | Phát | `pytest` pass, case 0.00753 |
| P4a Budget | W3 22-24/10 | Vinh | log đúng 3 mốc, không lặp (xong 13/10) |
| P4b Eval worker | W3 | Phát | pending → completed trong < 2s |
| P5 Index + pipeline | W4 | Quân | bảng P50/P95/P99 + explain (xong 15/10) |
| P6 Demo + duyệt | W4 04/11 | Phát | PASS 3 lần liên tiếp (xong 15/10) |

---

## 👥 Đội ngũ

| Thành viên | Vai trò | Phụ trách |
|---|---|---|
| **Nguyễn Thành Phát** | Lõi kỹ thuật + tổng hợp | Lược đồ + cost engine + collector + worker + chương 3-5 |
| **Trương Hoàng Phước Vinh** | Mô phỏng & cảnh báo | Simulator + budget 3 tầng + breaker + sơ đồ kiến trúc |
| **Nguyễn Văn Quân** | Nghiên cứu nền, hiệu năng & minh chứng | Đặc tả + data dictionary + chương 1 · Index + `$percentile` + explain + chương 6 · chương 7 + `results/` + slide + checklist nộp |

Quy ước Git: nhánh `feat/<phase>-<module>` → PR vào `dev` → `dev` merge vào `main` tại mỗi tag tuần (`w1…w4`); `main` luôn chạy được · commit conventional.

---

## 📚 Tài liệu

| Tài liệu | Nội dung |
|---|---|
| `docs/LLM Observability Với MongoDB.md` | Nghiên cứu nền: OTel vs OpenInference, 4 chiều viễn thám, lược đồ, bảng giá động |
| `docs/Quan_B1.1_B1.2_LLM_Observability_MongoDB.md` | Nghiên cứu B1.1–B1.2 (Quân): OTel GenAI vs OpenInference, Document vs Time Series, data dictionary 4 chiều |
| `docs/Kế hoạch chi tiết - LLM Observability với MongoDB.md` | Mục tiêu, bố cục 7 chương, lộ trình 4 tuần, đặc tả module, DoD |
| `docs/ke-hoach-trien-khai-code.md` | Implementation plan: cấu trúc repo, 6 phase, hợp đồng dữ liệu, test |
| `docs/Huong-dan-chay.md` | Hướng dẫn chạy: cài đặt, demo, dashboard, dùng thật, sự cố thường gặp |
| `docs/Đề cương - LLM Observability với MongoDB.pdf` (+ `.docx`) | Đề cương chính thức nộp khoa |

Tham khảo: [OTel GenAI](https://opentelemetry.io/docs/specs/semconv/gen-ai/) · [OpenInference](https://github.com/Arize-ai/openinference) · [MongoDB $percentile](https://www.mongodb.com/docs/manual/reference/operator/aggregation/percentile/) · [Change Streams](https://www.mongodb.com/docs/manual/changeStreams/) · [OpenCode](https://opencode.ai/)

---

## 📄 Giấy phép & đóng góp

- **License:** MIT — dùng tự do cho học tập/nghiên cứu, ghi nguồn TraceLeaf.
- **Đóng góp:** mở issue / PR theo nhánh `feat/*` vào `dev`; mọi số liệu mới phải kèm script tái tạo trong `results/`.

---

<p align="center">
  🍃 <b>TraceLeaf</b> — <i>thấy điều APM không thấy, tính đúng đồng tiền LLM đốt.</i><br/>
  <sub>Reset → Init → Seed → Simulate → Demo · deterministic với seed 42 🌱</sub>
</p>

