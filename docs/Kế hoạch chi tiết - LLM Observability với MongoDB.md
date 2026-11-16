# KẾ HOẠCH CHI TIẾT THỰC HIỆN ĐỀ TÀI

## Nghiên cứu kiến trúc nền tảng LLM Observability và quản trị chi phí dựa trên MongoDB
---

## 1. Mục tiêu và sản phẩm bàn giao

### 1.1. Mục tiêu (trích mục 1.2 đề cương)

1. Phân tích **bốn chiều thông tin viễn trắc** trong vòng đời lượt gọi LLM: prompt/completion + cấu hình mô hình, phân loại token + độ trễ, nhật ký gọi công cụ, đánh giá ngữ nghĩa.
2. Thiết kế **lược đồ cơ sở dữ liệu phân cấp** (`traces`, `spans`, `model_pricing`) trên MongoDB, dựa trên đối chiếu Document Collections vs Time Series Collections.
3. Xây dựng **công thức tính chi phí nhận thức bộ đệm** (cache-aware, công thức 4.1–4.4) và **cơ chế cảnh báo ngân sách ba tầng**.
4. Đề xuất **phương pháp phát hiện ảo giác tự động** kết hợp mô hình NLI chuyên biệt và LLM-as-a-Judge theo kiến trúc bất đồng bộ hướng sự kiện.
5. Tối ưu hiệu năng bằng **chiến lược đánh chỉ mục, toán tử `$percentile`** (t-digest) và **lưu trữ phân tầng**.

### 1.2. Sản phẩm bàn giao (trích mục 7.2 đề cương, bổ sung slide)

| Mã | Sản phẩm | Mô tả nghiệm thu |
| :--- | :--- | :--- |
| **A** | **Báo cáo đồ án** (Word, theo template HUIT) | Đủ 7 chương theo đề cương; công thức 4.1–4.4 dạng toán thực; có danh mục bảng, tài liệu tham khảo; số liệu demo nhất quán với mô hình dữ liệu |
| **B** | **Bộ lược đồ MongoDB mẫu** | Script tạo collections (`traces`, `spans`, `model_pricing`, `budgets`) kèm `$jsonSchema` validator, bộ chỉ mục, dữ liệu seed, các aggregation pipeline minh họa phân tích độ trễ/chi phí, và **collector thu thập dữ liệu thật từ agent OpenCode** |
| **C** | **Chương trình minh họa** | (1) Module tính chi phí cache-aware theo công thức 4.1–4.4; (2) Worker đánh giá ảo giác bất đồng bộ cập nhật kết quả về span/trace; (3) Cơ chế cảnh báo ngân sách 3 tầng; nguồn dữ liệu gồm cả mô phỏng lẫn **session thật từ agent OpenCode** |
| **D** | **Slide thuyết trình** | Trình bày kiến trúc tổng quan, demo chính và kết quả |

---

## 2. Bố cục báo cáo — ánh xạ nguồn nội dung và tuần viết

| Chương (đề cương) | Nội dung chính | Nguồn trong `LLM Observability Với MongoDB.md` | Tuần viết bản thảo |
| :--- | :--- | :--- | :--- |
| Chương 1. Tổng quan đề tài | Bối cảnh, mục tiêu, phạm vi, phương pháp | Mở bài + Kết luận | Tuần 1 (hoàn thiện Tuần 4) |
| Chương 2. Cơ sở lý thuyết | APM vs ngữ nghĩa; mô hình Trace–Span; OTel GenAI vs OpenInference (Bảng 1) | §"Tổng quan và Kiến trúc Kỹ thuật" | Tuần 1 |
| Chương 3. Thành phần dữ liệu viễn trắc | 4 chiều dữ liệu; 5 loại token (Bảng 2); TTFT/ITL/P95; tool calling; cờ ảo giác | §"Phân tích Thành phần Dữ liệu Toàn diện" | Tuần 1 |
| Chương 4. Thiết kế lược đồ trên MongoDB | Document vs Time Series (Bảng 3); lược đồ traces/spans; bảng giá động; công thức 4.1–4.4 | §"Thiết kế Lược đồ Cơ sở Dữ liệu Phân cấp" + §"Quản trị và Tính toán Chi phí" | Tuần 2 |
| Chương 5. Phát hiện ảo giác và quản trị chi phí | 3 nhóm lỗi ảo giác; NLI vs LLM-as-a-Judge (Bảng 4); pipeline bất đồng bộ; cảnh báo ngân sách 3 tầng | §"Phương pháp Phát hiện Ảo giác" + §"Cơ chế Cảnh báo Ngân sách" | Tuần 3 |
| Chương 6. Tối ưu hiệu năng và mở rộng quy mô | Compound/Partial/TTL index; `$percentile`; lưu trữ phân tầng Atlas Online Archive + S3 | §"Tối ưu Hiệu năng và Mở rộng Quy mô" | Tuần 4 |
| Chương 7. Kế hoạch thực hiện và sản phẩm dự kiến | Tiến độ Bảng 5; sản phẩm bàn giao; kết quả thực tế của demo | Mục 7 đề cương + kết quả chạy demo | Tuần 4 |

---

## 3. Lộ trình chi tiết 4 tuần

### TUẦN 1 (08/10 – 14/10/2026) — Nghiên cứu nền tảng và danh mục trường dữ liệu

**Mục tiêu:** Nắm chắc hai đặc tả viễn trắc và bốn chiều dữ liệu; dựng xong môi trường thực nghiệm; bản thảo chương 1–3.

**Khối công việc:**

- [ ] **B1.1 — Nghiên cứu đặc tả (08–10/10, Quân).** Đọc kỹ: OpenTelemetry GenAI Semantic Conventions (`gen_ai.operation.name`, `gen_ai.usage.*`, `gen_ai.request/response.model`, `gen_ai.tool.*`), OpenInference (`openinference.span.kind`: LLM, AGENT, TOOL, CHAIN, RETRIEVER, EMBEDDING), tài liệu MongoDB về Document vs Time Series Collections. Ghi chú so sánh cho Bảng 1 đề cương.
- [ ] **B1.2 — Danh mục trường dữ liệu chuẩn (data dictionary) (10–12/10, Quân).** Lập bảng toàn bộ trường cần thu thập, chia theo 4 chiều:
  - *Chiều 1 — Ngữ nghĩa:* `messages[]` (system/user/assistant/tool), `model_config` (request_model, response_model, temperature, top_p, top_k, seed…), yêu cầu sanitization PII/PHI.
  - *Chiều 2 — Kinh tế & độ trễ:* 5 loại token (`input_tokens`, `cache_read_tokens`, `cache_write_tokens`, `output_tokens`, `reasoning_tokens`); `ttft_ms`, `total_ms`, `duration_ms`, phân vị P50/P95/P99.
  - *Chiều 3 — Công cụ:* `tool_call_id`, `gen_ai.tool.name`, tham số JSON, kết quả, `error.type`.
  - *Chiều 4 — Đánh giá:* `hallucination_flag`, điểm faithfulness/relevance/context precision (0.0–1.0), `evaluations.status` (pending/completed).
- [x] **B1.3 — Dựng môi trường thực nghiệm (11–12/10, Phát — trùng P0, đã hoàn thành).** Cài đặt theo mục 5.1: MongoDB Community 7.0+ (bắt buộc ≥ 7.0 để có `$percentile`), mongosh, Python 3.12 + pymongo; khởi tạo repo theo cấu trúc mục 5.2; kiểm tra kết nối.
- [ ] **B1.4 — Viết bản thảo chương 1–3 (12–14/10).** Dựa trực tiếp vào file nghiên cứu; bảng 1–2 dựng lại đúng định dạng template. Phân công: chương 1 — Quân · chương 2 — Vinh hỗ trợ · chương 3 — Phát.

**Sản phẩm cuối tuần 1:** Báo cáo tổng quan lý thuyết + danh mục trường dữ liệu chuẩn (theo Bảng 5 đề cương); bản thảo chương 1–3; repo + MongoDB chạy được.

**Tiêu chí hoàn thành:** Giải thích được vì sao cache_read là tập con của input_tokens (nguyên tắc non-double-counting); liệt kê được ít nhất 10 trường bắt buộc của một span LLM; pipeline cài đặt MongoDB qua được smoke test (`db.version()` ≥ 7.0).

---

### TUẦN 2 (15/10 – 21/10/2026) — Lược đồ dữ liệu và module tính chi phí

**Mục tiêu:** Hoàn thiện bộ lược đồ MongoDB (sản phẩm B) và module tính chi phí cache-aware (một nửa sản phẩm C); bản thảo chương 4.

**Khối công việc:**

- [ ] **B2.1 — Chốt phương án lưu trữ (15/10).** Viết lại luận điểm chọn **Regular Document Collections** cho `traces`/`spans` (cập nhật linh hoạt `$set/$inc/$push` cho đánh giá bất đồng bộ, unique index, point lookup B-Tree tối ưu cho cây Trace); Time Series chỉ dành cho rollups tổng hợp — nội dung Bảng 3.
- [x] **B2.2 — Thiết kế collections (15–17/10, xong 12/10).** Đặc tả 4 collections theo §4.1 (mục 4 file này): `traces`, `spans`, `model_pricing`, `budgets`. Viết script `01_collections.js` dùng `db.createCollection` + `$jsonSchema` validator; script `03_seed.js` nạp bảng giá gpt-4o (mẫu: uncached 2.50 / cache_read 1.25 / cache_write 2.50 / output 10.00 / reasoning 10.00 USD per 1M token, có `effective_from/to`) và một trace mẫu dạng banking agent.
- [x] **B2.3 — Module tính chi phí `cost_engine.py` (17–19/10, xong 15/10).** Cài đặt công thức 4.1–4.4 (đặc tả §4.2 file này), gồm: tra giá theo cửa sổ thời gian `effective_from ≤ t < effective_to` + khớp `model_pattern`; tính chi phí span; cộng dồn về trace (`$inc total_cost_usd`). Pass 11/11 trên MongoDB thật (C1 = 0.00753).
- [ ] **B2.4 — Chạy thử ghi span + tính chi phí (19–20/10).** Simulator sinh 100–200 spans (có cache hit/miss, có reasoning tokens); kiểm tra tổng chi phí trace khớp tổng các span.
- [ ] **B2.4b — Collector OpenCode thật (18–19/10).** Cài OpenCode + chạy `opencode serve` (REST `127.0.0.1:4096`, API v2 prefix `/api/*`, đặc tả đối chiếu tại §2.4 Kế hoạch triển khai); viết `opencode_collector.py` kéo `GET /api/session/:id/message` (phân trang `cursor.next`) và ánh xạ: session → trace, message assistant → span LLM (usage từ tokens `input/output/reasoning` + `cache.read/write`; `input_tokens = input + cache.read` vì OpenCode không gộp cache vào input), tool part → span TOOL; lưu cả chi phí OpenCode tự báo để đối chiếu với cost_engine.
- [ ] **B2.5 — Viết bản thảo chương 4 (20–21/10).** Sao chép lược đồ JSON, bảng giá, công thức vào báo cáo; công thức dùng trình diễn toán thật (OMML), đánh số (4.1)–(4.4).

**Sản phẩm cuối tuần 2:** Lược đồ JSON hoàn chỉnh + module tính chi phí minh họa (theo Bảng 5 đề cương); collector OpenCode ingest được 1 session thật; bản thảo chương 4.

**Tiêu chí hoàn thành:** `db.spans.find()` trả về tài liệu đúng schema; chạy `cost_engine` trên span mẫu ra đúng số tiền của case kiểm chứng; đổi bảng giá theo thời gian cho kết quả khác (chứng minh bảng giá động hoạt động).

---

### TUẦN 3 (22/10 – 28/10/2026) — Cảnh báo ngân sách và pipeline đánh giá ảo giác

**Mục tiêu:** Hoàn thiện nửa còn lại của sản phẩm C; bản thảo chương 5; có sơ đồ kiến trúc.

**Khối công việc:**

- [ ] **B3.1 — Cơ chế cảnh báo ngân sách 3 tầng (22–24/10).** (module + test xong 13/10; hook cost_engine đã nối và pass live trên `ws_test_p3` 15/10, demo liên hoàn full chờ P6). Cài đặt theo đặc tả §4.3: (1) `$inc` nguyên tử `current_spend_usd` sau mỗi span hoàn tất tính chi phí; (2) kiểm tra ngưỡng 50% / 80% / 100% ngân sách → ghi sự kiện cảnh báo (mock webhook/Slack: in log hoặc ghi collection `alerts`); (3) burn-rate anomaly + circuit breaker — đếm span/trace, nếu trace đạt ngưỡng 50 span OK hoặc tốc độ chi tiêu vượt ngưỡng thì chặn simulated provider; ca `agent_loop` có 50 OK + 10 `CIRCUIT_OPEN`.
- [x] **B3.2 — Pipeline đánh giá bất đồng bộ (24–26/10, xong 15/10).** Cài đặt theo đặc tả §4.4: span ghi với `evaluations.status = "pending"`; worker tiêu thụ sự kiện (dùng **MongoDB Change Streams** thay Kafka trong phạm vi đồ án — xem §4.4); NLI kiểm tra "100% lưu lượng" (dùng mô hình chấm điểm mô phỏng hoặc cross-encoder nhẹ chạy CPU); LLM-judge lấy mẫu 10%; khi phát hiện ảo giác → `$set` cờ trên span **và** `has_hallucination: true` trên trace cha. NLI/judge chấm trên **nội dung thật** (text phản hồi của mô hình trong session OpenCode do collector B2.4b thu về).
- [ ] **B3.3 — Sơ đồ kiến trúc tổng quan (26–27/10).** Vẽ/dùng ảnh kiến trúc 4 làn: AI app → OTel/OpenInference collector → MongoDB (+hàng đợi) → worker đánh giá/cảnh báo chi phí → dashboard + S3 lifecycle. Chèn vào báo cáo (nếu chèn hình phải bổ sung lại trang DANH MỤC HÌNH).
- [ ] **B3.4 — Viết bản thảo chương 5 (27–28/10).** Gồm bảng so sánh NLI vs LLM-as-a-Judge (Bảng 4), mô tả pipeline sự kiện và 3 tầng cảnh báo.

**Sản phẩm cuối tuần 3:** Sơ đồ kiến trúc đánh giá và cảnh báo + code demo chạy được (theo Bảng 5 đề cương); bản thảo chương 5.

**Tiêu chí hoàn thành:** Demo: vượt 80% ngân sách → có cảnh báo; trace "lặp vô hạn" 60 span → circuit breaker ngắt; span ảo giác → `has_hallucination` trên trace cha chuyển true mà không chặn luồng chính (đánh giá hoàn tất sau khi span đã ghi).

---

### TUẦN 4 (29/10 – 04/11/2026) — Tối ưu hiệu năng, hoàn thiện báo cáo và slide

**Mục tiêu:** Chương 6, tổng hợp báo cáo hoàn chỉnh (A), demo end-to-end (B + C), slide (D).

**Khối công việc:**

- [x] **B4.1 — Chiến lược đánh chỉ mục (29–30/10, code + explain xong 15/10).** Tạo và giải thích: compound `{workspace_id: 1, start_time: -1}` (traces), `{trace_id: 1, start_time: 1}` (spans); 2 partial index (ảo giác + lỗi, xem §4.5); TTL index partial cho môi trường staging (14 ngày). Chạy `explain("executionStats")` trước/sau chỉ mục để đưa số liệu so sánh vào báo cáo (lưu results/explain_before/after.sample.json).
- [x] **B4.2 — Aggregation pipeline phân tích (30–31/10, xong 15/10).** Chạy pipeline `$percentile` (§4.5): nhóm theo `model_config.response_model`, tính total_calls, total_cost_usd, token tích lũy, latency P50/P95/P99 và TTFT P50/P95/P99. Xuất kết quả làm bảng minh họa trong chương 6 (lưu results/model_report.sample.json).
- [ ] **B4.3 — Vòng đời dữ liệu (31/10).** Demo TTL index; phần lưu trữ phân tầng (Atlas Online Archive → S3 Parquet, Data Federation) trình bày lý thuyết kèm chính sách 30/90 ngày — không cần Atlas thật.
- [ ] **B4.4 — Hoàn thiện báo cáo (31/10 – 03/11).** Hoàn thiện bản thảo chương 6, chương 7 của Quân (cập nhật tiến độ thực tế + kết quả demo); rà soát toàn bộ: công thức 4.1–4.4 đánh số đúng, danh mục bảng, tài liệu tham khảo, định dạng theo template HUIT, xuất PDF kiểm tra phân trang.
- [ ] **B4.5 — Slide thuyết trình (02–03/11).** 12–15 slide: bối cảnh → kiến trúc → lược đồ → công thức chi phí → pipeline ảo giác + cảnh báo → kết quả aggregation → demo.
- [x] **B4.6 — Tổng duyệt (04/11, kịch bản code xong 15/10).** Chạy kịch bản demo end-to-end (mục 6) nguyên vẹn; checklist DoD mục 8 (run_demo.py PASS liên tiếp 3 lần) + đóng gói sản phẩm nộp (Quân).

**Sản phẩm cuối tuần 4:** Báo cáo đề tài + slide thuyết trình (theo Bảng 5 đề cương).

**Tiêu chí hoàn thành:** Tất cả mục DoD mục 8 được tick; mỗi thành viên trình bày được phần của mình trong tổng duyệt.

---

## 4. Đặc tả kỹ thuật các module (tham chiếu cho tuần 2–4)

### 4.1. Mô hình dữ liệu MongoDB

Database: `traceleaf`. Tất cả dùng **Regular Document Collections**.

| Collection | Vai trò | Trường chính |
| :--- | :--- | :--- |
| `traces` | Một phiên làm việc/tác nhân hoàn chỉnh | `workspace_id`, `project_id`, `conversation_id`, `user_id`, `start/end_time`, `duration_ms`, `status`, `root_span_id`, `total_tokens{input, output, cache_read, cache_write, reasoning}`, `total_cost_usd`, `has_error`, `has_hallucination`, `tags[]` |
| `spans` | Từng mắt xích thực thi (LLM/tool/retriever/agent) | `trace_id`, `parent_span_id`, `name`, `span_kind`, `operation_name`, `provider`, `latency_metrics{ttft_ms, total_ms}`, `model_config{...}`, `usage{5 loại token}`, `cost_usd`, `io.input.messages[]`, `io.output{content, tool_calls, finish_reasons}`, `evaluations{hallucination{flag, score, model, evaluator_type}, status}`, `status.code`, `tags[]` |
| `model_pricing` | Bảng giá động theo thời gian | `provider`, `model_pattern` (regex), `effective_from`, `effective_to`, `unit: "USD_PER_1M_TOKENS"`, `rates{uncached_input, cache_read_input, cache_write_input, standard_output, reasoning_output}` |
| `budgets` | Ngân sách theo workspace/dự án/chu kỳ | `workspace_id`, `budget_limit_usd`, `current_spend_usd`, `cycle_start/end`, `alert_thresholds: [0.5, 0.8, 1.0]`, `triggered: []`, `circuit_breaker_open: false` |
| `alerts` | Lịch sử cảnh báo — **sinh runtime** bởi `budget_alert`, không có validator, không thuộc 4 collections tạo ở P1 | `workspace_id`, `level: WARN_50 / WARN_80 / HARD_100 / CIRCUIT_BREAKER`, `ratio`, `message`, `at` |
| `history_daily` | Báo cáo materialized dẫn xuất, tạo khi làm mới trên dashboard | Ngày UTC, workspace, loại span, provider/model, evaluator, tổng chi phí/token và metadata |

Tài liệu JSON mẫu đầy đủ cho `traces`, `spans`, `model_pricing`: xem §"Lược đồ Lưu trữ Tối ưu" và §"Bảng giá Động" trong file nghiên cứu. Giới hạn 16MB BSON là lý do tách traces/spans (một phiên agent dài có hàng trăm span).

`history_daily` không thuộc 4 collection P1; validator riêng được tạo khi làm mới. Báo cáo tổng hợp mọi span bằng `$out`, cập nhật thủ công và không phải snapshot nhất quán hay bản sao lưu; dữ liệu bị TTL xóa không còn trong lần làm mới sau.

Trung tâm toàn vẹn đọc snapshot để đối chiếu tổng trace/span, tham chiếu, `history_daily`, dữ liệu chưa hoàn tất và ngân sách; không tự sửa nguồn. Vì không có ledger charge, đối chiếu ngân sách chỉ cung cấp số liệu và nêu giới hạn bằng chứng.

**Validator (`01_collections.js`)** — ví dụ cho `spans`:

```javascript
db.createCollection("spans", {
  validator: { $jsonSchema: {
    required: ["trace_id", "span_kind", "start_time"],
    properties: {
      span_kind: { enum: ["LLM", "AGENT", "TOOL", "CHAIN", "RETRIEVER", "EMBEDDING"] },
      trace_id: { bsonType: "string" },
      start_time: { bsonType: "date" },
      usage: { bsonType: "object" }
    }
  }}
});
```

### 4.2. Module tính chi phí cache-aware (cost_engine)

Công thức (đánh số theo báo cáo):

```
(4.1)  C_span   = C_input + C_output (+ C_tool nếu có)
(4.2)  C_input  = T_uncached · P_uncached + T_cache_read · P_cache_read + T_cache_write · P_cache_write
                 với T_uncached = T_input − T_cache_read   (non-double-counting theo OTel)
(4.3)  C_output = T_output · P_standard_output + T_reasoning · P_reasoning_output
(4.4)  C_trace  = Σ C_span(i),  i = 1..k
```

`P_*` là đơn giá per token (quy đổi từ USD_PER_1M_TOKENS: chia 1.000.000).

**Logic `cost_engine.py`:**

1. Nhận span có `usage` + `model_config.response_model` + `start_time`.
2. Tra `model_pricing`: `model_pattern` khớp regex tên mô hình VÀ `effective_from ≤ start_time < effective_to (hoặc null)`.
3. Tính `T_uncached = input_tokens − cache_read_tokens`; áp (4.2), (4.3), (4.1); `$round` 5 chữ số thập phân.
4. `$set cost_usd` trên span; `$inc` `total_cost_usd` và các trường `total_tokens.*` trên trace cha. Ngoại lệ tách lớp: `cost_engine` import `budget_alert` để ghi span, trace, budget và alerts trong cùng transaction.
Span đã charge nhưng được collector cập nhật giữ `_applied_cost_usd`/`_applied_usage`; transaction chỉ áp dụng delta vào trace và ngân sách, không cộng lại toàn bộ khoản mới. Khoản giảm giữ lịch sử cảnh báo/breaker; trường hợp legacy đã mất dấu contribution cần đối soát thủ công.

**Case kiểm chứng (unit test):** span gpt-4o với `input = 2100, cache_read = 1536, output = 420, reasoning = 0`, bảng giá mẫu mục B2.2:
`T_uncached = 564` → `C_input = (564×2.50 + 1536×1.25)/10⁶ = 0.00333` → `C_output = 420×10/10⁶ = 0.0042` → **`C_span ≈ 0.00753 USD`**.
⚠ Khi seed dữ liệu mẫu, tự tính lại `cost_usd` bằng module này thay vì copy số sẵn trong tài liệu để bảo đảm toàn bộ demo nhất quán với công thức.

### 4.3. Cơ chế cảnh báo ngân sách ba tầng (`budget_alert.py`)

1. **Tầng 1 — Theo dõi định mức:** ngay sau bước 4 của cost_engine, `db.budgets.updateOne({workspace_id}, {$inc: {current_spend_usd: cost}})` — cập nhật nguyên tử.
2. **Tầng 2 — Cảnh báo phân tầng:** kiểm tra tỷ lệ `current_spend / budget_limit` qua các mốc 50% / 80% / 100%; mỗi mốc chỉ cảnh báo 1 lần (lưu mốc đã bắn vào `triggered[]`); hành động: ghi collection `alerts` + in log mô phỏng webhook/Slack.
3. **Tầng 3 — Burn-rate + Circuit Breaker:** nếu trace đạt 50 span OK hoặc chi tiêu theo phút vượt định mức → bật `circuit_breaker_open: true`, simulator từ chối gọi provider thêm; ca `agent_loop` có 50 OK + 10 `CIRCUIT_OPEN` (mô phỏng lỗi "goal drift").

Gia cố: Jev chỉ hoạt động khi opt-in bằng `ENABLE_EXTERNAL_EVAL=true` cùng `OPENROUTER_API_KEY`; mặc định `false`. Evaluation và semantic có hạn mức riêng, mỗi luồng tối đa 3 yêu cầu/60 giây/process. Bật Jev gửi telemetry ra ngoài; demo dùng mock deterministic. Dashboard chỉ bind loopback; POST phải là JSON, có `X-TraceLeaf-Request: 1`; Origin nếu có phải khớp. Đây không phải xác thực và không làm thay đổi kết quả nghiệm thu lịch sử.

### 4.4. Pipeline đánh giá ảo giác bất đồng bộ (`eval_worker.py`)

Kiến trúc **hướng sự kiện** (tránh chặn luồng chính — người dùng không gánh độ trễ 1.5–4s của LLM-judge):

1. Simulator ghi span với `evaluations.status: "pending"`.
2. **Hàng đợi:** trong phạm vi đồ án dùng **MongoDB Change Streams** (`watch` trên `spans`, lọc operationType `insert`) thay Kafka/RabbitMQ — nhẹ, không cần hạ tầng thêm; báo cáo vẫn mô tả Kafka/RabbitMQ cho kiến trúc sản xuất và nêu change streams là phương án đơn giản hóa.
3. Worker tiêu thụ:
   - **NLI path (100% lưu lượng):** chấm faithfulness mô phỏng (hoặc cross-encoder nhẹ trên CPU) — độ trễ thấp 50–150ms.
   - **Judge path (lấy mẫu 10%, biến `JUDGE_SAMPLE_RATE`):** sinh prompt Chain-of-Thought, gọi API LLM (hoặc mock trả điểm + lập luận) — chỉ áp dụng cho trace ngẫu nhiên/trace lỗi.
4. Ghi kết quả về MongoDB đúng như câu lệnh mẫu trong file nghiên cứu:

```javascript
db.spans.updateOne({ _id: spanId }, { $set: {
  "evaluations.hallucination.flag": false,
  "evaluations.hallucination.score": 0.02,
  "evaluations.status": "completed"
}});
// nếu flag = true: bổ sung $set has_hallucination: true trên trace cha
```

### 4.5. Tối ưu hiệu năng (tuần 4)

**Chỉ mục (`02_indexes.js`):**

```javascript
db.traces.createIndex({ workspace_id: 1, start_time: -1 });          // dashboard theo workspace, mới nhất trước
db.spans.createIndex({ trace_id: 1, start_time: 1 });                // tái lập cây trace
db.spans.createIndex(                                                // partial: chỉ span bị gắn ảo giác
  { "evaluations.hallucination.flag": 1, start_time: -1 },
  { partialFilterExpression: { "evaluations.hallucination.flag": true } });
db.spans.createIndex(                                                // partial: chỉ span lỗi
  { "status.code": 1, start_time: -1 },
  { partialFilterExpression: { "status.code": { $in: ["ERROR", "CIRCUIT_OPEN"] } } });
db.spans.createIndex(                                                // TTL 14 ngày, chỉ staging
  { created_at: 1 },
  { expireAfterSeconds: 1209600, partialFilterExpression: { tags: "staging" } });
```

**Aggregation phân tích (chạy nguyên pipeline trong §"Tổng hợp Số liệu Báo cáo" của file nghiên cứu):** `$match` span LLM theo ngày → `$group` theo `model_config.response_model` → `$percentile` (method approximate, t-digest) cho `duration_ms` và `ttft_ms` tại P50/P95/P99 → `$project` tách mảng phân vị → `$sort` theo `total_cost_usd` giảm dần.

**Đo kết quả cho báo cáo:** chạy `explain("executionStats")` một truy vấn tiêu biểu (lọc trace theo workspace + thời gian; lọc span ảo giác) trước và sau khi tạo chỉ mục; ghi lại `totalDocsExamined`, `executionTimeMillis` làm bằng chứng hiệu quả.

---

## 5. Môi trường thực nghiệm và cấu trúc repo

### 5.1. Công cụ (Windows)

| Thành phần | Yêu cầu | Ghi chú |
| :--- | :--- | :--- |
| MongoDB Community Server | **≥ 7.0** (cần `$percentile`) | Khuyến nghị 8.x, chạy service local |
| mongosh | bản mới | chạy script init/seed |
| Python | 3.12 (có sẵn trên máy) | `pip install pymongo` |
| Git | bất kỳ | quản lý mã nguồn nhóm |
| (Tùy chọn) Docker Desktop | nếu muốn mô phỏng Kafka | **không bắt buộc** — dùng Change Streams là đủ |
| OpenCode | v2.0.26 (pin) | agent coding mã nguồn mở = **nguồn telemetry thật**; chạy `opencode serve` (mặc định `127.0.0.1:4096`, API v2 prefix `/api/*` — chi tiết §2.4 Kế hoạch triển khai) |

### 5.2. Cấu trúc thư mục đề xuất

```
traceleaf/
├── README.md                    # hướng dẫn chạy demo toàn bộ
├── requirements.txt             # phiên bản phụ thuộc trực tiếp
├── run_demo.py                  # orchestrator end-to-end
├── run_dashboard.py             # launcher dashboard và OpenCode
├── .env.example                 # MONGO_URI, DB_NAME, RANDOM_SEED, ...
├── .gitignore
├── AGENTS.md                    # quy tắc làm việc AI agent
├── LICENSE                      # MIT
├── assets/                      # logo TraceLeaf
├── docs/                        # nghiên cứu, kế hoạch, đề cương
├── mongo/
│   ├── 00_reset.js              # drop database
│   ├── 01_collections.js        # createCollection + $jsonSchema
│   ├── 02_indexes.js            # compound + partial + TTL (P5, ĐÃ CÓ)
│   └── 03_seed.js               # model_pricing + dữ liệu mẫu banking agent
├── src/
│   ├── __init__.py              # package marker (P2)
│   ├── config.py                # đọc .env, hằng số ngưỡng
│   ├── simulator.py             # sinh trace/span mô phỏng (gồm ca lỗi: loop, ảo giác)
│   ├── opencode_collector.py    # thu session thật từ OpenCode server → trace/span
│   ├── cost_engine.py           # công thức 4.1–4.4 + cập nhật trace
│   ├── budget_alert.py          # 3 tầng cảnh báo + circuit breaker
│   ├── eval_worker.py           # worker NLI/judge bất đồng bộ (change streams)
│   ├── history_report.py        # materialized view và benchmark lịch sử
│   ├── data_integrity.py        # kiểm tra snapshot và demo đối soát cách ly
│   └── dashboard.py             # dashboard Flask + SSE realtime (P7, ĐÃ CÓ)
├── pipelines/
│   ├── model_report.js          # aggregation $percentile theo mô hình (P5, ĐÃ CÓ)
│   └── trace_tree.js            # tái lập cây trace (P5, ĐÃ CÓ)
├── templates/
│   └── dashboard.html           # UI dashboard 9 trang
├── static/
│   ├── dashboard.css            # style ops-console Light-first + dark mode (P7)
│   └── dashboard.js             # fetch JSON + SSE realtime + router hash (P7)
├── tests/
│   ├── test_opencode_collector.py  # 7 case ánh xạ + idempotency + cursor + re-ingest (P2b, ĐÃ CÓ)
│   ├── fixtures/                   # snapshot API v2 thật (P2b, ĐÃ CÓ)
│   ├── test_cost_engine.py      # 4 case công thức (C1 = 0.00753) (P3, ĐÃ CÓ)
│   ├── test_eval_worker.py        # NLI deterministic + live Jev-1.14 (P4b, ĐÃ CÓ)
│   ├── test_dashboard.py          # API + SSE + NoSQL engine stats/explain (P7, ĐÃ CÓ)
│   ├── test_dashboard_regressions.py
│   ├── test_history_report.py   # kiểm thử báo cáo lịch sử
│   ├── test_data_integrity.py   # kiểm thử đối soát
│   ├── test_run_dashboard.py
│   └── test_budget_alert.py     # ngưỡng 50/80/100 + breaker + semantic loop Jev (P4a, ĐÃ CÓ)
└── results/                     # kết quả chạy (bảng, explain) đưa vào báo cáo
```

---

## 6. Kịch bản demo end-to-end (tổng duyệt tuần 4)

1. `03_seed.js`: nạp bảng giá gpt-4o (2 kỳ hiệu lực) + dòng giá `glm-5.3-flash` (P2b) + 4 dòng giá OpenRouter 15/10 + ngân sách `budget_limit = 5 USD`.
2. `simulator.py` sinh ~200 traces/spans, cài 4 ca đặc biệt:
   - **Ca thường:** có cache_read/miss trộn lẫn → chứng minh công thức 4.2.
   - **Ca agent lặp vô hạn:** 1 trace 60 span trong 2 phút → tầng 3 circuit breaker ngắt, log cảnh báo burn-rate.
   - **Ca ảo giác:** vài span nội dung mâu thuẫn ngữ cảnh → worker gắn `flag: true`, trace cha có `has_hallucination: true`.
   - **Ca biên giá (`pricing_boundary`):** 2 span giống hệt nhau đặt trước/sau `2026-10-01` (usage C1 cố định: input 2100 / cache_read 1536 / output 420) → chứng minh giá động Q2 > Q3.
2b. **Nguồn thật (điểm nhấn):** giao 1 việc thật cho OpenCode (ví dụ `opencode run "..."` sửa lỗi nhỏ), collector ingest session → cây trace thật (span LLM + TOOL); chạy `cost_engine` và **đối chiếu chi phí tự tính với chi phí OpenCode tự báo** — chênh lệch chỉ đến từ bảng giá, nêu rõ trong báo cáo.
3. Chạy `cost_engine` và kiểm tra các cảnh báo theo mức chi thực tế; kiểm chứng riêng 3 ngưỡng 50% → 80% → 100%, mỗi ngưỡng 1 lần trên workspace tạm tại bước 9. Ngân sách demo 5 USD không nhất thiết chạm đủ ba ngưỡng.
4. `model_report.js`: bảng P50/P95/P99 latency + TTFT + chi phí theo mô hình (kết quả đưa thẳng vào chương 6).
5. `explain()` trước/sau chỉ mục: số liệu so sánh cho báo cáo.

---

## 7. Phân công

> **Lưu ý phân công:** Mỗi thành viên phụ trách một mảng rõ ràng — Phát: lược đồ dữ liệu, module tính chi phí, pipeline đánh giá ảo giác và tổng hợp báo cáo; Vinh: mô phỏng dữ liệu, cảnh báo ngân sách và sơ đồ kiến trúc; Quân: nghiên cứu nền (đặc tả OTel/OpenInference, data dictionary), tối ưu hiệu năng và toàn bộ minh chứng — bản thảo chương 1, chương 7, quản lý `results/`, slide và checklist nghiệm thu.

| Thành viên | Vai trò chính | Phụ trách |
| :--- | :--- | :--- |
| **Nguyễn Thành Phát** | **Lõi kỹ thuật + tổng hợp** | Lược đồ + validator + seed (B2.2), cost_engine (B2.3), **collector OpenCode — nguồn dữ liệu thật (B2.4b)**, **eval_worker — pipeline đánh giá ảo giác (B3.2)**, bản thảo chương 3, 4 và chương 5 (mục 5.1–5.3), tổng hợp định dạng + biên tập toàn bộ báo cáo (B4.4) |
| Trương Hoàng Phước Vinh | Mô phỏng dữ liệu & cảnh báo | Simulator + chạy thử ghi span (B2.4), budget_alert 3 tầng (B3.1), sơ đồ kiến trúc (B3.3), mục 5.4 chương 5, hỗ trợ bản thảo chương 2 |
| Nguyễn Văn Quân | Nghiên cứu nền, hiệu năng & minh chứng | Nghiên cứu đặc tả OTel GenAI vs OpenInference + **data dictionary 4 chiều (B1.1–B1.2)**, **bản thảo chương 1**, index + aggregation + explain (B4.1–B4.3), chương 6, **bản thảo chương 7** (tiến độ thực tế + kết quả demo), slide thuyết trình (B4.5), chèn kết quả chạy vào báo cáo + **quản lý `results/`** (bảo đảm mọi số liệu tái tạo được bằng script), **checklist DoD + đóng gói nộp** (B4.6) |

Nguyên tắc làm việc: mỗi tuần mỗi người nộp phần việc trước **thứ Tư** để họp nhóm chốt tuần; người phụ trách phần nào chịu bản thảo phần đó, cả nhóm cùng rà soát cuối tuần 4. Người hiểu phụ (cặp review, đối chiếu rủi ro §9): Quân cho P1 schema/seed — P5 của Quân đọc đúng các collections này; ngược lại Phát backup P5. Quân soạn nháp script P5 (`02_indexes.js`, `pipelines/`) trong tuần 3 để tuần 4 chỉ chạy và thu `explain()`.

---

## 8. Tiêu chí hoàn thành (Definition of Done)

**Báo cáo (A):**
- [ ] Đủ 7 chương theo đề cương, công thức 4.1–4.4 là toán thực, có tham chiếu "(công thức 4.x)" trong văn bản.
- [ ] Mọi bảng số liệu demo trong báo cáo tái tạo được bằng script trong repo (kèm lệnh chạy).
- [ ] Đúng template HUIT: bìa, danh mục bảng, tài liệu tham khảo, đánh số bảng/hình nhất quán.

**Lược đồ (B):**
- [x] 4 collections tạo bằng script, có validator; chạy lại từ đầu (drop → init → seed) không lỗi. (P1 xong 12/10)
- [x] Đủ bộ chỉ mục mục 4.5 + pipeline `$percentile` chạy ra kết quả. (xong 15/10: 5 chỉ mục, explain before/after chứng minh giảm docs examined, kết quả lưu results/*.sample.json)

**Chương trình (C):**
- [x] cost_engine đạt case kiểm chứng §4.2; đổi bảng giá theo thời gian cho kết quả khác. (xong 15/10: pass 19/19 trên MongoDB thật)
- [x] budget_alert bắn đúng 3 mốc, không lặp; circuit breaker hoạt động ở ca lặp vô hạn và ngắt sớm semantic loop qua TypeSafe Jev-1.14. (xong 13/10-15/10: pass 10/10 test)
- [x] eval_worker cập nhật span pending → completed và set cờ trace cha, không chặn luồng ghi; tích hợp TypeSafe Jev-1.14. (xong 15/10: pass 15/15 trên MongoDB thật)
- [x] Collector OpenCode ingest session thật: số span khớp số message; chênh lệch chi phí so với số OpenCode tự báo được giải thích (bảng giá). (xong 12/10, OpenCode v2.0.26, 155 spans tag `opencode`)

**Slide & tổng duyệt (D):**
- [ ] Slide 12–15 trang, có ảnh chụp demo thật.
- [x] Chạy kịch bản mục 6 nguyên vẹn một lần không lỗi (run_demo.py PASS liên tiếp 3 lần, xong 15/10).
- [x] Dashboard realtime hỗ trợ demo/thuyết trình (P7 ngoài đề cương, xong 15/10: Flask + SSE 7 trang + module NoSQL: Explain Plan COLLSCAN vs IXSCAN, WiredTiger stats, sandbox $jsonSchema, CDC Oplog, $graphLookup cây trace; full suite 76/76 tests pass).

---

## 9. Rủi ro và phương án dự phòng

| Rủi ro | Tác động | Dự phòng |
| :--- | :--- | :--- |
| Không có GPU / model NLI thật | Worker chậm hoặc không chạy | Dùng hàm chấm điểm mô phỏng (điểm ngẫu nhiên có trọng số theo ca) hoặc cross-encoder nhỏ trên CPU; trọng tâm đồ án là **kiến trúc pipeline**, không phải độ chính xác model |
| Kafka/RabbitMQ cài đặt tốn thời gian | Trễ tuần 3 | Thay bằng MongoDB Change Streams (đã chốt trong đặc tả §4.4) |
| Không có MongoDB Atlas | Không demo Online Archive/S3 | Trình bày lý thuyết chính sách 30/90 ngày + demo TTL index thay thế |
| API LLM-judge tốn phí/không có key | Judge path không chạy | Mock judge trả điểm + văn bản lập luận; nêu rõ trong báo cáo đây là mô phỏng |
| Trễ nội dung báo cáo tuần 4 dồn | Chất lượng bản in | Viết bản thảo song song ngay từng tuần (đã bố trí mục 2); tuần 4 chỉ hoàn thiện + chương 6 |
| Thành viên kẹt việc đột xuất | Việc dồn 1 người | Mỗi module có người hiểu phụ (cặp review theo mục 7) |
| OpenCode đổi API / server không chạy được trên máy | Mất nguồn dữ liệu thật | Pin v2.0.26 + đối chiếu endpoint `/api/*` thật (đã ghi §2.4 Kế hoạch triển khai); fallback hoàn toàn về simulator (đã có sẵn) |

---

## 10. Bảng theo dõi tiến độ tổng hợp

| Tuần | Thời gian | Mốc sản phẩm (Bảng 5 đề cương) | Bản thảo báo cáo | Trạng thái |
| :--- | :--- | :--- | :--- | :--- |
| 1 | 08–14/10 | Báo cáo tổng quan lý thuyết + danh mục trường dữ liệu chuẩn | Chương 1–3 | ☐ |
| 2 | 15–21/10 | Lược đồ JSON hoàn chỉnh + module tính chi phí minh họa | Chương 4 | ☐ |
| 3 | 22–28/10 | Sơ đồ kiến trúc đánh giá và cảnh báo | Chương 5 | ☐ |
| 4 | 29/10–04/11 | Báo cáo đề tài + slide thuyết trình | Chương 6–7 + tổng hợp | ☐ |

> **Lưu ý đồng bộ với đề cương:** Bảng 5 trong file đề cương hiện là lịch 4 tuần (08/10–04/11/2026) nhưng câu dẫn nhập mục 7.1 vẫn còn ghi "sáu tuần, từ 13/10 đến 23/11/2026" — cần sửa câu này lại cho khớp trước khi nộp.
