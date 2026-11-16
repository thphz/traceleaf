# KẾ HOẠCH TRIỾN KHAI CODE (IMPLEMENTATION PLAN)

## TraceLeaf — Demo LLM Observability & Cost-Aware Tracing trên MongoDB

| Thông tin | Nội dung |
| :--- | :--- |
| **Mục đích file** | Kế hoạch **code/triển khai** phần mềm minh họa (sản phẩm B + C của đồ án). Kế hoạch tổng thể (báo cáo, tiến độ, phân công) xem `Kế hoạch chi tiết - LLM Observability với MongoDB.md` |
| **Sản phẩm code** | Repo `traceleaf/`: scripts MongoDB + 5 module Python (gồm **collector thu telemetry thật từ agent OpenCode**) + 2 aggregation pipeline + orchestrator demo end-to-end |
| **Stack** | MongoDB Community **≥ 7.0** (chạy **single-node replica set**), mongosh, Python 3.12 + `pymongo`, Git |
| **Phân công** | **Phát:** P0 môi trường, P1 lược đồ, P2b collector OpenCode, P3 cost engine, P4b eval worker, P6 orchestrator. **Vinh:** P2 simulator, P4a cảnh báo ngân sách. **Quân:** P5 tối ưu + thu minh chứng, review P1 (schema/seed); ngoài code còn chủ trì nghiên cứu nền + minh chứng báo cáo (mục 7 Kế hoạch chi tiết) |

---

## 1. Nguyên tắc phát triển

1. **Chạy lại từ đầu không lỗi:** bất kỳ lúc nào, chuỗi `reset → init → seed → simulate → demo` phải cho ra kết quả như nhau (seed random cố định `RANDOM_SEED=42`). Riêng luồng dữ liệu **thật** từ OpenCode không deterministic — demo tĩnh dùng simulator, demo live dùng collector (mục 5.10).
2. **Mọi số liệu trong báo cáo tái tạo được bằng script** — không có con số "điền tay"; kết quả chạy xuất vào thư mục `results/`.
3. **Idempotent:** script init/seed xóa rồi tạo (drop → create → insert), chạy 2 lần không nhân đôi dữ liệu.
4. **Tách lớp:** simulator (sinh dữ liệu) / cost_engine (tính tiền) / budget_alert (cảnh báo) / eval_worker (chấm điểm) giao tiếp qua MongoDB; ngoại lệ `cost_engine` import `budget_alert` để ghi span, trace, budget và alerts trong cùng transaction.
5. **Config tập trung** ở `.env` + `config.py`; không hardcode URI/tên DB trong module.
6. **Mỗi phase có nghiệm thu bằng lệnh** (mục 4) — xong phase mới sang phase sau.

---

## 2. Môi trường — cài đặt cụ thể (Windows, Git Bash)

### 2.1. MongoDB single-node replica set ⚠️ bắt buộc

**Change Streams (phase 4) chỉ hoạt động trên replica set**, không chạy trên standalone. Vì vậy phải cấu hình ngay từ đầu (cũng mở khóa transactions nếu cần):

1. Cài MongoDB Community 8.x (MSI), giữ service `MongoDB` (port 27017).
2. Sửa `C:\Program Files\MongoDB\Server\8.0\bin\mongod.cfg`, thêm:

   ```yaml
   replication:
     replSetName: rs0
   ```

3. Khởi động lại service (PowerShell **Admin**): `Restart-Service MongoDB`
4. `mongosh --quiet --eval "rs.initiate()"` → chờ ~5s, primary tự bầu.
5. Smoke test: `mongosh --quiet --eval "db.hello().isWritablePrimary"` phải trả `true`.

> Không có replica set thì worker có thể dùng fallback polling; các thao tác tính phí yêu cầu replica set để bảo đảm nhất quán.

### 2.2. Python

```bash
cd /d/TraceLeaf
python -m venv .venv && source .venv/Scripts/activate
pip install -r requirements.txt
```

### 2.3. Khởi tạo repo

```bash
git init && git checkout -b main
# .gitignore: .venv/, __pycache__/, .env, results/*.json (giữ results mẫu)
```

### 2.4. OpenCode — nguồn agent thật (dùng ở P2b, pin v2.0.26)

```bash
npm install -g opencode@2.0.26     # pin version — API v2 đổi shape message giữa các bản
opencode serve                    # server REST mặc định 127.0.0.1:4096
```

- **API v2 (đã đối chiếu thật trên v2.0.26):** mọi endpoint có prefix `/api/*` — `GET /api/session` (danh sách session), `GET /api/session/:id/message` → `{data: [message], cursor: {next, previous}}` (phân trang theo `cursor.next`). Message **phẳng**: `tokens/cost/time/model{id, providerID}` nằm trực tiếp trên message, không còn bọc `{info, parts}`; tool-call nằm trong `content[]` của assistant (`{type: tool, id: call_*, name, state{status, input, output, error}}`). Bản `/doc` (OpenAPI) của v1 đã không còn — kiểm tra server sống bằng `GET /api/session`.
- Message assistant mang thông tin model/provider, tokens (gồm `cache{read, write}`) và cost do OpenCode tự tính; tool part mang tên tool + state input/output.
- Có thể bảo vệ server bằng `OPENCODE_SERVER_PASSWORD` (HTTP basic auth) nếu mở ra ngoài máy cục bộ. `OPENCODE_BASE_URL` (mặc định `http://127.0.0.1:4096`) là biến tùy chọn khi runtime, không thuộc 8 biến lõi của đồ án.

---

## 3. Cấu trúc repo (cột "Phase" = phase tạo file)

```
traceleaf/
├── README.md                    # hướng dẫn cài đặt + chạy demo (Phase 6)
├── requirements.txt             # phiên bản phụ thuộc trực tiếp
├── run_demo.py                  # orchestrator end-to-end
├── run_dashboard.py             # launcher dashboard và OpenCode
├── .env.example                 # MONGO_URI, DB_NAME, RANDOM_SEED, ... (Phase 0)
├── .gitignore                   (Phase 0)
├── AGENTS.md                    # quy tắc làm việc AI agent (ngoài phase)
├── LICENSE                      # MIT
├── assets/                      # logo TraceLeaf
├── docs/                        # nghiên cứu + kế hoạch + đề cương (ngoài phase)
├── mongo/
│   ├── 00_reset.js              # drop database (Phase 1)
│   ├── 01_collections.js        # createCollection + $jsonSchema (Phase 1)
│   ├── 03_seed.js               # model_pricing (2 kỳ giá + glm-5.3-flash từ P2b + 4 giá openrouter 15/10) + budgets + trace tĩnh (Phase 1)
│   └── 02_indexes.js            # compound + partial + TTL (Phase 5, ĐÃ CÓ)
├── src/
│   ├── __init__.py              # package marker (Phase 2)
│   ├── config.py                # đọc .env, hằng số ngưỡng (Phase 0)
│   ├── simulator.py             # sinh trace/span + 4 ca đặc biệt (Phase 2)
│   ├── opencode_collector.py    # thu session thật từ OpenCode server (Phase 2b)
│   ├── cost_engine.py           # công thức 4.1–4.4 (Phase 3)
│   ├── budget_alert.py          # 3 tầng cảnh báo + circuit breaker (Phase 4)
│   ├── eval_worker.py           # worker NLI/judge bất đồng bộ (Phase 4)
│   ├── history_report.py        # materialized view báo cáo lịch sử và benchmark
│   ├── data_integrity.py        # kiểm tra toàn vẹn snapshot và demo cách ly
│   └── dashboard.py             # dashboard Flask + SSE realtime (Phase 7, ĐÃ CÓ)
├── pipelines/
│   ├── model_report.js          # $percentile theo mô hình (Phase 5, ĐÃ CÓ)
│   └── trace_tree.js            # tái lập cây trace (Phase 5, ĐÃ CÓ)
├── templates/
│   └── dashboard.html           # UI dashboard 9 trang
├── static/
│   ├── dashboard.css            # style ops-console Light-first + dark mode (Phase 7)
│   └── dashboard.js             # fetch JSON + SSE realtime + router hash (Phase 7)
├── tests/
│   ├── test_opencode_collector.py  # 7 case mapping + idempotency + cursor + re-ingest (Phase 2b, ĐÃ CÓ)
│   ├── fixtures/                   # snapshot API v2 thật session + messages (Phase 2b, ĐÃ CÓ)
│   ├── test_cost_engine.py      (Phase 3, ĐÃ CÓ)
│   ├── test_eval_worker.py      (Phase 4b, ĐÃ CÓ)
│   ├── test_dashboard.py        (Phase 7, ĐÃ CÓ)
│   ├── test_dashboard_regressions.py
│   ├── test_history_report.py   # báo cáo lịch sử và API cách ly
│   ├── test_data_integrity.py   # kiểm thử đối soát snapshot
│   ├── test_run_dashboard.py
│   └── test_budget_alert.py     (Phase 4, ĐÃ CÓ)
└── results/                     # kết quả chạy phục vụ báo cáo (Phase 5–6)
```

---

## 4. Lộ trình 6 phase (thứ tự phụ thuộc, gắn tuần)

```
P0 môi trường → P1 schema+seed → P2 simulator ──→ P3 cost engine ──┐
                                └→ P2b opencode collector ─────────┴→ P4 alerts+worker → P5 index+aggregation → P6 orchestrator
```

| Phase | Tuần | PIC | Nội dung | Nghiệm thu (lệnh → kết quả) |
| :--- | :--- | :--- | :--- | :--- |
| **P0** Môi trường & khung repo | W1 (08–09/10) | **Phát** | Mục 2 + `config.py` + `.env.example` + cấu trúc thư mục | `python -c "from src.config import MONGO_URI; print(MONGO_URI)"` in URI |
| **P1** Collections + seed | W2 (15–16/10) | **Phát** | `00_reset.js`, `01_collections.js` (4 collections + validator), `03_seed.js` (bảng giá 2 kỳ, budget 5 USD, 1 trace banking tĩnh) | `mongosh mongodb://localhost:27017/traceleaf?replicaSet=rs0 mongo/00_reset.js` rồi `01`, `03` → `db.model_pricing.countDocuments()` = 2 (thời điểm P1; sau P2b = 3; sau seed OR 15/10 = 7) |
| **P2** Simulator | W2 (16–18/10) | Vinh | `simulator.py`: sinh ~200 traces/spans, 4 ca đặc biệt, ghi DB | `python -m src.simulator --traces 200` → `db.spans.countDocuments()` ≈ 600–900; ca loop có đúng 60 span |
| **P2b** OpenCode collector | W2 (18–19/10) | **Phát** | `opencode_collector.py`: kéo session thật từ server OpenCode (`127.0.0.1:4096`), ánh xạ session → trace, message assistant → span LLM, tool part → span TOOL (mục 5.10) | chạy 1 session thật → số span khớp số message assistant + tool part; span có tag `opencode` |
| **P3** Cost engine | W2 (18–20/10) | **Phát** | `cost_engine.py` + `test_cost_engine.py` (case 0.00753) | `pytest tests/test_cost_engine.py` pass; `python -m src.cost_engine --trace <id>` cập nhật `total_cost_usd` |
| **P4a** Budget alerts | W3 (22–24/10) | Vinh | `budget_alert.py` + test ngưỡng 50/80/100 không lặp, circuit breaker | `pytest tests/test_budget_alert.py` pass; log 3 cảnh báo đúng mốc |
| **P4b** Eval worker | W3 (24–26/10) | **Phát** | `eval_worker.py` (change streams + NLI chấm trên nội dung thật từ OpenCode + judge 10%) | chạy worker ở terminal A, simulator ghi span ảo giác ở terminal B → span `completed` + trace cha `has_hallucination: true` sau < 2s |
| **P5** Index + aggregation | W4 (29–31/10) | Quân | `02_indexes.js`, `model_report.js`, `trace_tree.js`, thu thập `explain()` trước/sau index vào `results/` | `mongosh ... pipelines/model_report.js` in bảng P50/P95/P99; `results/explain_before_after.json` có `totalDocsExamined` giảm rõ |
| **P6** Orchestrator + tài liệu | W4 (31/10–04/11) | **Phát** | `run_demo.py` điều phối toàn bộ + `README.md` + chạy tổng duyệt | `python run_demo.py` chạy trọn kịch bản mục 5.9 không lỗi |

> **Lưu ý phân công:** Phụ trách theo phase — Phát: môi trường & khung repo (P0), lược đồ (P1), collector OpenCode (P2b), cost engine (P3), eval worker (P4b), orchestrator (P6); Vinh: simulator (P2), cảnh báo ngân sách (P4a); Quân: tối ưu + thu minh chứng (P5), review P1. Ngoài code, Quân còn chủ trì khối nghiên cứu nền và minh chứng báo cáo (mục 7 Kế hoạch chi tiết).

---

## 5. Đặc tả module

### 5.1. `config.py` + `.env`

```python
# .env.example
MONGO_URI=mongodb://localhost:27017/traceleaf?replicaSet=rs0
DB_NAME=traceleaf
RANDOM_SEED=42
BUDGET_LIMIT_USD=5.0
ALERT_THRESHOLDS=0.5,0.8,1.0     # 50% / 80% / 100%
CIRCUIT_BREAKER_MAX_SPANS=50     # ≥ 50 span OK/trace → ngắt
JUDGE_SAMPLE_RATE=0.10           # LLM-as-a-Judge lấy mẫu 10%
NLI_MODEL_NAME=mock-nli-v1

# Tùy chọn
OPENROUTER_API_KEY=
ENABLE_EXTERNAL_EVAL=false
```

Tám biến đầu là lõi; hai biến cuối tùy chọn. Jev mặc định tắt với `ENABLE_EXTERNAL_EVAL=false`, cần bật rõ ràng và có key. Evaluation và semantic có hạn mức riêng, mỗi luồng tối đa 3 yêu cầu/60 giây/process. Bật Jev gửi telemetry ra ngoài; demo/CI dùng mock deterministic. Dashboard chỉ bind loopback; mọi POST phải là JSON, có `X-TraceLeaf-Request: 1`; Origin nếu có phải khớp. Đây không phải xác thực. Port qua CLI `--port`, mặc định 5000.

### 5.2. `mongo/01_collections.js` — schema validator

4 collections. Validator `spans` (rút gọn, các collection khác tương tự):

```javascript
db.createCollection("spans", { validator: { $jsonSchema: {
  required: ["_id", "trace_id", "span_kind", "operation_name", "start_time", "status"],
  properties: {
    trace_id:       { bsonType: "string" },
    parent_span_id: { bsonType: ["string", "null"] },
    span_kind:      { enum: ["LLM", "AGENT", "TOOL", "CHAIN", "RETRIEVER", "EMBEDDING"] },
    operation_name: { enum: ["invoke_agent", "chat", "retrieval", "execute_tool"] },
    start_time:     { bsonType: "date" },
    duration_ms:    { bsonType: "int", minimum: 0 },
    usage: {
      bsonType: "object",
      required: ["input_tokens", "output_tokens"],
      properties: {
        input_tokens:      { bsonType: "int", minimum: 0 },
        output_tokens:     { bsonType: "int", minimum: 0 },
        cache_read_tokens: { bsonType: "int", minimum: 0 },
        cache_write_tokens:{ bsonType: "int", minimum: 0 },
        reasoning_tokens:  { bsonType: "int", minimum: 0 }
      }
    },
    cost_usd:   { bsonType: ["double", "null"] },
    evaluations:{ bsonType: "object" },
    status: { bsonType: "object", required: ["code"],
      properties: { code: { enum: ["OK", "ERROR", "CIRCUIT_OPEN"] } } }
  }
}}, validationLevel: "strict" });
```

`traces`: required `workspace_id, start_time, status, total_cost_usd`; `has_hallucination: bool`.
`model_pricing`: required `provider, model_pattern, effective_from, rates`; `effective_to` nullable date.
`budgets`: required `workspace_id, budget_limit_usd, current_spend_usd`; `triggered: array`, `circuit_breaker_open: bool`.

### 5.3. `mongo/03_seed.js` — dữ liệu nền

- **Bảng giá 2 kỳ** (chứng minh bảng giá động):

```javascript
db.model_pricing.insertMany([
  { _id: "price_openai_gpt4o_q2", provider: "openai",
    model_pattern: "^gpt-4o-2024-08-06$",
    effective_from: ISODate("2026-07-01"), effective_to: ISODate("2026-10-01"),
    unit: "USD_PER_1M_TOKENS",
    rates: { uncached_input: 3.00, cache_read_input: 1.50, cache_write_input: 3.75,
             standard_output: 12.00, reasoning_output: 12.00 } },
  { _id: "price_openai_gpt4o_q3", provider: "openai",
    model_pattern: "^gpt-4o-2024-08-06$",
    effective_from: ISODate("2026-10-01"), effective_to: null,
    unit: "USD_PER_1M_TOKENS",
    rates: { uncached_input: 2.50, cache_read_input: 1.25, cache_write_input: 2.50,
             standard_output: 10.00, reasoning_output: 10.00 } }
]);
```

> P2b bổ sung dòng giá thứ 3 cho model OpenCode đang dùng (`glm-5.3-flash`, yêu cầu ở mục 5.10) — sau P2b `model_pricing.countDocuments() = 3`. Ngày 15/10 seed thêm 4 dòng giá kênh OpenRouter (`openrouter`, hiệu lực từ 15/10, kèm `source` truy vết) — seed hiện tại = 7 dòng.

- **Budget:** `{ workspace_id: "ws_banking", budget_limit_usd: 5.0, current_spend_usd: 0, triggered: [], circuit_breaker_open: false }`
- **1 trace tĩnh + 2 spans** theo JSON mẫu chương 4 file nghiên cứu (banking agent, portfolio 889), trừ `workspace_id` dùng `"ws_banking"` để khớp budget seed ở dòng trên (JSON mẫu trong file nghiên cứu giữ nguyên `"ws_enterprise_banking"` vì là nguồn lý thuyết) — dùng làm fixture cho test.

### 5.4. `simulator.py` — sinh dữ liệu (Vinh)

Nguồn dữ liệu **giả lập** (khối lượng lớn, tái lập được, chứa các ca lỗi cố ý). Nguồn dữ liệu **thật** từ agent OpenCode — xem mục 5.10.

```python
def gen_trace(workspace: str, scenario: str, *, index: int | None = None) -> str:  # trả về trace_id
    # scenario ∈ {"normal", "cached", "agent_loop", "hallucination", "pricing_boundary"}
def generate(traces: int, seed: int = 42) -> list[str]    # ghi DB, trả danh sách trace_id
```

Quy tắc sinh:

- Cây span mỗi trace: `AGENT → (LLM chat, RETRIEVER, TOOL)` lặp 2–6 bước; `start_time` tăng dần trong ngày 06/10/2026 (rơi vào kỳ giá Q3).
- `usage` ngẫu nhiên nhưng **đảm bảo** `cache_read ≤ input_tokens`; ~60% span "normal" có cache_read = 0, span "cached" có cache_read ≈ 70% input.
- **4 ca đặc biệt** (đặt tên trong `tags` để lọc khi demo):
  - `agent_loop`: đúng **60 span** (1 AGENT gốc + 59 LLM) liên tiếp trong ~120s (goal-drift) → kích hoạt circuit breaker ở P4a.
  - `hallucination`: 5 span có `io.output.content` mâu thuẫn ngữ cảnh (đánh dấu sẵn `expected_hallucination: true` trong nội dung để NLI mock nhận diện) → worker P4b gắn cờ.
  - `pricing_boundary`: 2 span giống hệt nhau đặt trước/sau `2026-10-01` → chứng minh giá động (Q2 đắt hơn Q3).
- Trước khi ghi span mới: **hỏi circuit breaker** (kiểm tra `circuit_breaker_open` trực tiếp từ collection `budgets`); nếu đang mở → span có `status.code: "CIRCUIT_OPEN"`, dừng trace.
- Mọi span ghi với `evaluations.status: "pending"` để worker pickup.
- **Các quyết định kiến trúc đã chốt (D1–D10):**
  - **D1 (Không cross-import):** Simulator đọc cờ `circuit_breaker_open` trực tiếp từ `db.budgets` trước khi dựng trace, không import chéo `budget_alert`. Nếu mở → sinh 1 root span `CIRCUIT_OPEN` và trace `circuit_open`.
  - **D2 (Ngưỡng breaker theo config):** Sử dụng `config.CIRCUIT_BREAKER_MAX_SPANS`, không hardcode 50.
  - **D3 (Cấu trúc ca agent_loop):** Đúng 60 span (1 root AGENT + 59 LLM con). Spans #1–#50 mang `status.code: "OK"`, spans #51–#60 mang `status.code: "CIRCUIT_OPEN"` với toàn bộ token count = 0, duration = 0. Trace mang `status: "circuit_open"`.
  - **D4 (Đánh dấu ảo giác):** Đúng 5 span trong 5 trace hallucination có `io.metadata.expected_hallucination: true` với nội dung mâu thuẫn input context. Toàn bộ span LLM khác mang `false`.
  - **D5 (Ca pricing_boundary cố định):** 2 trace `pricing_boundary`, mỗi trace 1 root AGENT + 1 span LLM với usage C1 cố định (input 2100 / cache_read 1536 / output 420, cache_write = reasoning = 0), đặt tại 2026-09-30 23:00Z (kỳ Q2) và 2026-10-01 01:00Z (kỳ Q3) — nằm đúng 2 bên biên `effective_to = 2026-10-01`; span sau biên sẽ ra đúng 0.00753 USD ở P3.
  - **D6 (Khởi tạo chi phí 0):** Traces khởi tạo với `total_cost_usd: 0.0` và `total_tokens` đều bằng 0 (để `cost_engine` dùng `$inc`). Mọi span khởi tạo `cost_usd: None`.
  - **D7 (Workspace mặc định):** `DEFAULT_WORKSPACE = "ws_banking"` — khớp `budgets.workspace_id` của seed P1, để breaker/batch đọc đúng 1 budget.
  - **D8 (Tỷ lệ trace mix):** `generate(N)` chứa 1 `agent_loop`, 5 `hallucination`, 2 `pricing_boundary` (giữ mốc thời gian cố định), phần còn lại chia `normal`/`cached` theo rng. Xáo trộn thứ tự trace bằng seed rng. Nếu N < 8 raise `ValueError`.
  - **D9 (Phân bố số bước normal/cached):** trace `normal`/`cached` có 2–6 child steps với trọng số [0.50, 0.30, 0.12, 0.06, 0.02] (mean ~2.8); loại mỗi bước lấy theo trọng số LLM 0.60 / RETRIEVER 0.20 / TOOL 0.20, ép tối thiểu 1 span LLM.
  - **D10 (Định danh tất định & Idempotent):** Batch dùng prefix `tr_sim_{i:04d}` và `sp_sim_{i:04d}_{j:02d}`, xóa sạch prefix `tr_sim_` / `sp_sim_` trước khi bulk insert. `gen_trace` đơn lẻ dùng prefix `tr_live_{index:04d}` và `sp_live_{index:04d}_{j:02d}` theo số lượng trace live hiện có. Không dùng `uuid4` hay `datetime.now()`.

### 5.5. `cost_engine.py` — công thức 4.1–4.4 (Phát)
```python
def lookup_pricing(model: str, at: datetime) -> dict | None:
    # regex khớp model_pattern VÀ effective_from <= at < (effective_to | ∞); nhiều bản ghi → lấy bản mới nhất

def span_cost(usage: Usage, rates: Rates) -> float:
    # (4.2) t_uncached = input - cache_read
    #       c_in  = t_uncached*r_uncached + cache_read*r_cache_read + cache_write*r_cache_write
    # (4.3) c_out = output*r_output + reasoning*r_reasoning
    # (4.1) trả (c_in + c_out) / 1_000_000, làm tròn 5 chữ số thập phân

def apply_span(span_id: str) -> float:
    # Tra giá, nếu thiếu báo lỗi và giữ span chưa tính để chạy lại.
    # Transaction MongoDB ghi span, $inc trace/tokens, budget và alerts cùng lúc.
    # Replica set hoặc mongos bắt buộc; lần chạy lại không cộng trùng.
    # Span được sửa giữ _applied_cost_usd/_applied_usage; chỉ áp dụng delta tiền/token nguyên tử.

def recompute_trace(trace_id: str) -> None:  # đối chiếu: tổng span == total_cost_usd trace
```

**Test bắt buộc** (`test_cost_engine.py`):

| Case | Input | Kỳ vọng |
| :--- | :--- | :--- |
| C1 công thức | input 2100, cache_read 1536, output 420, reasoning 0, giá Q3 | `c_in = 0.00333`, `c_out = 0.0042`, **`C_span = 0.00753`** (± 1e-5) |
| C2 non-double-counting | input 1000, cache_read 1200 (lệch) | raise `ValueError` (cache_read > input) |
| C3 giá động | cùng usage, `at = 2026-09-15` vs `2026-10-05` | giá Q2 > giá Q3 (3.00 vs 2.50/1M) |
| C4 rỗng | usage thiếu optional fields | coi optional = 0, không lỗi |

### 5.6. `budget_alert.py` + `eval_worker.py` (Vinh: cảnh báo — Phát: worker đánh giá)
**5.6.1. Tầng cảnh báo (Vinh):**

```python
# Hằng số theo đặc tả §5.6.1: ngưỡng burn rate = budget_limit / BURN_RATE_DIVISOR mỗi phút
BURN_RATE_DIVISOR = 10

def charge(workspace: str, amount_usd: float, *, trace_id: str | None = None) -> list[str]:
    # 1) find_one_and_update({workspace_id}, {$inc: {current_spend_usd: amount}}, return_document=AFTER) — nguyên tử
    #    Nếu workspace không tồn tại trong budgets -> in warning, trả về [], không raise
    # 2) tính ratio = current/limit; với mỗi mốc (config.ALERT_THRESHOLDS) theo thứ tự tăng dần mà ratio + 1e-9 >= t:
    #    lưu chuỗi level ("WARN_50", "WARN_80", "HARD_100") vào triggered[]
    #    update_one({workspace_id, triggered: {$ne: level}}, {$push: {triggered: level}})  # điều kiện chống lặp
    #    Nếu modified_count == 1: alerts.insert_one({...}) và in log "[ALERT ...%]"
    # 3) Nếu trace_id được truyền và số span OK (status.code != "CIRCUIT_OPEN") >= CIRCUIT_BREAKER_MAX_SPANS:
    #    trip(workspace, "span_count_exceeded")
    # 4) trả danh sách level vừa bắn trong lần gọi này (không gồm CIRCUIT_BREAKER)

def is_open(workspace: str) -> bool            # simulator hỏi trước mỗi span, đọc circuit_breaker_open
def trip(workspace: str, reason: str) -> None  # find_one_and_update điều kiện {$ne: true}, bật circuit_breaker_open, ghi 1 alert CIRCUIT_BREAKER
def check_burn_rate(workspace: str, window_s: int = 60, *, until: datetime | None = None) -> bool
    # until mặc định là start_time mới nhất của span đã tính phí (costed span) của workspace (giữ tính tất định)
    # tổng spend của các trace thuộc workspace trong khoảng (until - window_s, until]
    # vượt budget_limit_usd / BURN_RATE_DIVISOR * window_s / 60 -> trip("burn_rate_exceeded") và trả về True
```

Test (`test_budget_alert.py`): nạp 2.60 → 1 cảnh báo (50%); nạp tiếp tới 4.10 → đúng 1 cảnh báo 80%; tới 5.20 → 1 cảnh báo 100%; nạp thêm nữa → **không** cảnh báo mới (đếm `alerts` = 3).

**5.6.2. Circuit breaker:** trong `charge`, nếu trace hiện tại đã ≥ `CIRCUIT_BREAKER_MAX_SPANS` span → `trip("span_count_exceeded")`. Simulator ở ca `agent_loop` sẽ bị chặn tại span thứ 51 → trace kết thúc với `status: "circuit_open"`, tổng span = 60 (50 OK + 10 CIRCUIT_OPEN, các span CIRCUIT_OPEN có usage 0 tokens và chi phí 0 USD).

**5.6.3. Worker đánh giá — change streams (Phát):**

```python
def run(batch: str | None = None) -> None:   # chạy đến Ctrl+C
    with db.spans.watch([{"$match": {"operationType": "insert"}}]) as stream:
        poll_once(batch)  # quét backlog sau khi mở stream
        # mỗi event được claim nguyên tử trước khi process_span;
        # định kỳ khôi phục claim quá hạn và quét lại pending

def process_span(span: dict) -> None:
    # NLI path — 100% lưu lượng, mô phỏng 50–150ms:
    score = nli_score(span)          # mock: đọc "expected_hallucination" + nhiễu seed cố định
    flag = score >= 0.5
    # Judge path — lấy mẫu JUDGE_SAMPLE_RATE hoặc trace lỗi:
    rationale = judge(span) if should_sample(span) else None
    # Nếu flag: cập nhật trace cha; hoàn tất span chỉ khi còn claim hợp lệ.
```

**Fallback polling** (nếu không có replica set): vòng lặp `find({"evaluations.status": "pending"})` + `update_one` nhận quyền xử lý (`$set status: "processing"` điều kiện `pending`) mỗi 500ms — semantics tương đương, ghi chú trong báo cáo là đơn giản hóa.

### 5.7. `pipelines/` — aggregation (Quân)
`model_report.js`: dùng nguyên pipeline `$percentile` trong §"Tổng hợp Số liệu Báo cáo" của file nghiên cứu (`$match` span LLM theo ngày → `$group` theo `model_config.response_model` → `latency_percentiles`/`ttft_percentiles` p [0.5, 0.95, 0.99] method `approximate` → `$project` tách mảng → `$sort total_cost_usd: -1`). Kết quả `printjson` + ghi `results/model_report.json`.

`trace_tree.js`: `$match {trace_id}` trên spans → `$sort {start_time: 1}` → `$project` depth ước lượng theo chuỗi `parent_span_id`; phục vụ screenshot cây trace trong báo cáo.

### 5.8. `02_indexes.js` + thu bằng chứng (Quân)
Tạo chỉ mục **sau khi** đã có dữ liệu (P5) để chạy `explain` trước/sau:

```javascript
// BEFORE: explain() 2 truy vấn → results/explain_before.json
db.traces.createIndex({ workspace_id: 1, start_time: -1 });
db.spans.createIndex({ trace_id: 1, start_time: 1 });
db.spans.createIndex({ "evaluations.hallucination.flag": 1, start_time: -1 },
  { partialFilterExpression: { "evaluations.hallucination.flag": true } });
db.spans.createIndex({ "status.code": 1, start_time: -1 },
  { partialFilterExpression: { "status.code": { $in: ["ERROR", "CIRCUIT_OPEN"] } } });
db.spans.createIndex({ created_at: 1 },
  { expireAfterSeconds: 1209600, partialFilterExpression: { tags: "staging" } });
// AFTER: explain() lại → results/explain_after.json
// Bảng so sánh totalDocsExamined / executionTimeMillis → chương 6 báo cáo
```

### 5.9. `run_demo.py` — orchestrator (Phát)
```bash
python run_demo.py            # trọn kịch bản, in bảng tiến trình từng bước
python run_demo.py --step 3   # chạy riêng bước 3 (debug)
```

Các bước (mỗi bước in kết quả chính + lưu `results/`):

1. `reset` + `init` + `seed` (gọi mongosh).
2. Khởi eval worker ở thread con; `simulator.generate(200)`.
3. `cost_engine` duyệt tất cả span pending → có `cost_usd`; in 5 trace đắt nhất.
4. Budget: in timeline cảnh báo (50/80/100) + bằng chứng không lặp.
5. Circuit breaker: in trace `agent_loop` bị chặn ở span nào.
6. Worker: in số span completed, danh sách trace `has_hallucination: true`.
7. Aggregation: in bảng P50/P95/P99 + cost theo model.
8. Index before/after: in bảng so sánh explain.
9. Tổng kết: checklist PASS/FAIL từng kỳ vọng (dùng làm script tổng duyệt thuyết trình).
10. *(Demo live, tùy chọn thời gian)* Collector OpenCode: ingest 1 session thật đang chạy, in cây trace LLM+TOOL và đối chiếu chi phí với số OpenCode tự báo.

### 5.10. `opencode_collector.py` — telemetry thật từ agent OpenCode (Phát)

Đưa **agent AI coding thật** vào làm nguồn dữ liệu: OpenCode chạy server REST cục bộ (cài đặt + endpoint xem mục 2.4); collector kéo session thật và ánh xạ về lược đồ `traces`/`spans` theo chuẩn OTel GenAI/OpenInference của đồ án.

```python
def collect(base_url: str, session_id: str | None = None) -> list[str]:
    # Pull GET /api/session/:id/message (loop cursor.next), ánh xạ và upsert vào db.
    # Idempotent: span _id = "oc_" + <messageID/partID> — chạy lại không nhân đôi.

def watch(base_url: str, interval_s: int = 10) -> None:   # vòng poll cho demo live
```

Quy tắc ánh xạ (tên trường theo API v2 thật, đã đối chiếu v2.0.26 — xem 2.4):

- **1 session OpenCode = 1 trace:** `conversation_id = session.id`, `workspace_id = "ws_opencode"`, `project_id` = thư mục làm việc, `tags: ["opencode", "production"]`, `start/end_time` từ span đầu/cuối; `has_error = true` nếu có span TOOL lỗi.
- **1 message assistant = 1 span LLM** (`operation_name: "chat"`): `model_config.request/response_model` = `model.id` của message; `usage` map từ tokens phẳng của message (`input/output/reasoning` + `cache.read → cache_read_tokens`, `cache.write → cache_write_tokens`). **Lưu ý semantics:** OpenCode báo `input` **không** gồm `cache.read` (khác convention OTel) → collector ghi `input_tokens = input + cache.read` để giữ đúng tổng token tính phí khi đối chiếu cost, đồng thời vẫn thỏa bất biến `cache_read ≤ input_tokens` (§6). `io.input.messages` = text của lượt user hiện hành kèm tóm tắt các bước gọi tool trước đó trong cùng lượt; `io.output.content` = text part phản hồi.
- **1 tool part trong `content[]` = 1 span TOOL** (`operation_name: "execute_tool"`): `name` = tên tool, `io.input/output` = state input/output của tool, `parent_span_id` = span LLM sinh ra nó, `status.code: "ERROR"` nếu `state.status == "error"`.
- **Đối chiếu chi phí (điểm nhấn báo cáo):** OpenCode tự tính cost từng message → lưu vào `io.metadata.opencode_reported_cost`; sau khi `cost_engine` chạy, so sánh và log chênh lệch — chứng minh công thức 4.1–4.4 đúng trên dữ liệu thật (chênh lệch chỉ đến từ bảng giá, nêu rõ trong báo cáo). Yêu cầu: seed thêm dòng `model_pricing` cho model mà OpenCode đang dùng.
- Span ghi với `evaluations.status: "pending"` → eval_worker (5.6.3) pickup và chấm **nội dung thật** qua change streams như thường lệ.

### 5.11. `history_report.py` — báo cáo lịch sử materialized

Tổng hợp tất cả span theo ngày UTC, workspace của trace cha, loại span, provider, model và evaluator vào collection dẫn xuất `history_daily` bằng `$out`. `POST /api/history/refresh` làm mới toàn bộ theo yêu cầu; `GET /api/history` chỉ đọc kết quả và lọc ngày/workspace/loại span/provider/model. Span chưa tính phí được đếm riêng; chất lượng được tách theo evaluator. Báo cáo có độ trễ tới lần làm mới, không bảo đảm snapshot nguồn tại một thời điểm và không thay sổ chi phí.

`history_daily` có validator riêng và không thuộc 4 collection P1. P5 vẫn gồm 5 chỉ mục nguồn; báo cáo dẫn xuất không thêm index phụ. `python -m src.history_report --benchmark --output results/history_report.sample.json` đo đối chứng trên database tạm, không thay đổi DB ứng dụng.

### 5.12. `data_integrity.py` — kiểm tra toàn vẹn chỉ đọc

`POST /api/integrity/check` kiểm tra snapshot dữ liệu còn lưu, gồm tổng trace/span, span thiếu trace cha, báo cáo `history_daily`, dữ liệu chưa hoàn tất và đối chiếu ngân sách. Kết quả phân biệt khớp, cần làm mới, chênh lệch và thiếu bằng chứng; không sửa nguồn. Không có ledger charge nên không kết luận ngân sách đúng/sai theo chu kỳ từ tổng span.
Dimension của bucket materialized phải khớp giữa `_id` và field top-level (ngày được chuẩn hóa UTC); giá trị mâu thuẫn trả thiếu bằng chứng với `history_schema_incompatible`, kể cả khi tổng chi phí không đổi.

`python -m src.data_integrity --demo --output results/data_integrity.sample.json` sinh các tình huống đối soát trong database tạm, không ghi DB ứng dụng.


---

## 6. Hợp đồng dữ liệu giữa module

```
simulator ──(insert span, evaluations.status="pending", usage đầy đủ)──► db.spans
opencode_collector ──(insert span thật tag "opencode", evaluations.status="pending")──► db.spans
db.spans ──(change stream + quét pending/claim)──► eval_worker ──($set completed/flag)──► db.spans
cost_engine: transaction [span.cost_usd, trace tổng, budget, alerts]
```

Ràng buộc bắt buộc tại các "mối nối":

- `usage.cache_read_tokens ≤ usage.input_tokens` (cost_engine raise nếu vi phạm).
- Span chỉ được cost_engine xử lý khi đã có `usage`; worker không phụ thuộc `cost_usd`.
- `alerts.level` ∈ {WARN_50, WARN_80, HARD_100, CIRCUIT_BREAKER}; mỗi (workspace, level) tối đa 1 bản ghi/mỗi chu kỳ — đảm bảo bằng mảng `triggered[]`.

---

## 7. Kế hoạch kiểm thử

| Cấp | Phạm vi | Công cụ | Ngưỡng đạt |
| :--- | :--- | :--- | :--- |
| Unit | `span_cost` (4 case mục 5.5), `charge` ngưỡng/không-lặp, `nli_score` deterministic theo seed | `pytest` (thêm vào venv) | 100% pass, chạy < 5s |
| Integration | reset→seed→generate(50)→cost→alerts→worker trên DB thật; collector: 1 session OpenCode thật | `run_demo.py --step` | không exception, invariant: Σ cost span = total_cost_usd từng trace (sai lệch < 1e-6 do làm tròn); session có N message assistant → ≥ N span LLM |
| E2E | `run_demo.py` toàn bộ, kiểm checklist bước 9 | tay + script | tất cả PASS liên tục 3 lần chạy |

**Invariant kiểm tra tự động** (bước 9 orchestrator): validator strict; 5 index và `$percentile`; Σ span cost = trace total; alerts đúng các ngưỡng đã đạt và không lặp; thử riêng ba ngưỡng 50/80/100 trên workspace tạm; không còn span pending/processing; agent loop có 50 OK + 10 CIRCUIT_OPEN. Ngân sách demo 5 USD mặc định không chạm đủ ba ngưỡng; checklist không đo thời gian xử lý từng span.

---

## 8. Quy ước Git & nhịp làm việc nhóm

- Nhánh: `main` (ổn định, luôn chạy được) ← `dev` ← nhánh tính năng `feat/<phase>-<module>` (VD `feat/p3-cost-engine`). Nhánh `feat/*` mở PR vào `dev`; `dev` merge vào `main` tại mỗi tag tuần (`w1…w4`).
- Commit: conventional — `feat(cost): pricing lookup theo cua so thoi gian`, `fix(worker): khong lap canh bao`.
- Mỗi cuối tuần (thứ Tư): tag `w1`, `w2`, `w3`, `w4` mốc demo cho GVHD.
- `results/` mẫu của lần chạy tốt commit vào repo (báo cáo trích dẫn nguồn này).

---

## 9. Checklist tiến độ code (đối chiếu Bảng 5 đề cương)

- [x] **P0** — repo + MongoDB replica set + config (W1)
- [x] **P1** — 4 collections + validator + seed giá/budget/trace tĩnh (W2, xong 12/10)
- [x] **P2** — simulator 200 traces + 4 ca đặc biệt (W2) — xong 12/10
- [x] **P2b** — collector OpenCode ingest 1 session thật (W2, xong 12/10, OpenCode v2.0.26)
- [x] **P3** — cost engine + 4 unit test (trong đó case 0.00753) (W2, xong 15/10: pass 19/19 trên MongoDB thật)
- [x] **P4a** — budget 3 tầng + circuit breaker + semantic loop Jev-1.14 + test (W3, xong 13/10-15/10: pass 10/10 test)
- [x] **P4b** — eval worker change streams + fallback polling + TypeSafe Jev-1.14 (W3, xong 15/10: pass 15/15 trên MongoDB thật)
- [x] **P5** — indexes + $percentile + bằng chứng explain (W4, xong 15/10: explain before/after chứng minh totalDocsExamined giảm rõ, kết quả lưu results/*.sample.json)
- [x] **P6** — run_demo + README + tổng duyệt 3 lần PASS (W4, xong 15/10: 10 bước demo chạy trọn vẹn, checklist bước 9 PASS liên tiếp 3 lần)
- [x] **P7** — dashboard Flask + SSE realtime 7 trang + module NoSQL (ngoài đề cương, xong 15/10: Explain Plan COLLSCAN vs IXSCAN, WiredTiger stats, sandbox $jsonSchema bắt lỗi 121, Oplog Change Streams, $graphLookup cây trace; full suite 76/76 tests pass)

---

## 10. Rủi ro kỹ thuật & phương án

| Rủi ro | Phát hiện khi | Fallback |
| :--- | :--- | :--- |
| Change Streams không chạy (standalone/quên replSet) | P0 smoke test | Bật replSet theo mục 2.1; không được → polling (5.6.3) |
| `$percentile` không có (MongoDB < 7.0) | P1 | Nâng cấp server; cùng lắm dùng `$sort` + `$skip/$limit` tự tính phân vị (chấp nhận chậm, chỉ làm minh họa) |
| Định dạng `usage` lệch giữa simulator/cost engine | P3 integration | Validator strict ở P1 chặn từ gốc; invariant bước 9 bắt lệch |
| Worker chết giữa chừng → span kẹt "processing" | P4b | Định kỳ trả claim quá 60s về pending rồi thử lại; token claim ngăn ghi đè kết quả mới |
| Làm tròn cost tích lũy lệch nhỏ với trace total | P7 integration | Dung sai 1e-6; report ghi rõ quy ước làm tròn 5 chữ số thập phân |
| NLI mock quá "giả" khi thuyết trình bị hỏi | P6 | NLI giờ chấm trên **nội dung thật** từ OpenCode (không còn text giả hoàn toàn); thay model thật chỉ đổi 1 hàm `nli_score` |
| OpenCode server không chạy / API đổi giữa phiên bản | P2b | Pin phiên bản; đối chiếu OpenAPI `/doc` trước khi viết; fallback: simulator (đã có sẵn) |
| Model OpenCode dùng chưa có trong `model_pricing` | P2b | Seed thêm dòng giá từ biểu phí nhà cung cấp; nếu thiếu → chỉ đối chiếu token, bỏ đối chiếu cost |
