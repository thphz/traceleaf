# AGENTS.md — Hướng dẫn làm việc cho AI Agent trong repo TraceLeaf

> File này là nguồn sự thật **về cách làm việc**, không phải tài liệu đồ án.
> Mọi agent (ZCode, Claude, Copilot, Cursor…) đọc file này **trước khi** sửa code hoặc docs.

---

## 1. Dự án trong một đoạn

**TraceLeaf** — đồ án môn học *Nghiên cứu kiến trúc nền tảng LLM Observability và quản trị chi phí dựa trên MongoDB* (HUIT — Trường ĐH Công thương TP.HCM, 08/10 – 04/11/2026, nhóm 3 người: Phát / Vinh / Quân).

Hệ thống gồm: tracing chuẩn kép (OTel GenAI + OpenInference), cost engine cache-aware (công thức 4.1–4.4), budget 3 tầng + circuit breaker, worker phát hiện ảo giác bất đồng bộ qua MongoDB Change Streams, tối ưu index + `$percentile`, và collector thu telemetry thật từ agent OpenCode.

Bản chất là **dự án demo nghiên cứu**: tính tái lập (deterministic) và sự nhất quán giữa code ↔ docs ↔ số liệu báo cáo quan trọng hơn tính năng mới.

## 2. Bản đồ tài liệu — đọc đúng file, đúng thứ tự

| File | Đọc khi nào |
|---|---|
| `AGENTS.md` (file này) | Luôn đọc đầu tiên — quy tắc làm việc |
| `README.md` | Cấu trúc repo, cài đặt, kịch bản demo, roadmap, trạng thái |
| `docs/ke-hoach-trien-khai-code.md` | **Spec kỹ thuật khi viết code** — 6 phase, đặc tả từng module (§5), hợp đồng dữ liệu (§6), test plan (§7) |
| `docs/Huong-dan-chay.md` | Hướng dẫn chạy: cài đặt, demo, dashboard, dùng thật, sự cố thường gặp |
| `docs/Kế hoạch chi tiết - LLM Observability với MongoDB.md` | Tiến độ 4 tuần, phân công, DoD (§8), đặc tả rút gọn (§4) |
| `docs/LLM Observability Với MongoDB.md` | Nguồn lý thuyết cho báo cáo — **không phải spec code** |
| `docs/Quan_B1.1_B1.2_LLM_Observability_MongoDB.md` | Nghiên cứu nền B1.1–B1.2 (Quân): OTel GenAI vs OpenInference, Document vs Time Series, data dictionary — nguồn nghiên cứu, không phải spec code |

Quy tắc xử lý mâu thuẫn: spec code = Kế hoạch triển khai; spec tiến độ = Kế hoạch chi tiết. Nếu hai file này mâu thuẫn nhau → **dừng, báo user**, đừng tự chọn một phía.

## 3. Môi trường (Windows, Git Bash)

- Repo nằm ở `D:\TraceLeaf` (Git Bash: `/d/TraceLeaf`). **Không có** thư mục con `traceleaf/` — vài chỗ trong docs từng ghi `cd /d/TraceLeaf/traceleaf` là đã biết sai (đã sửa 07/10/2026).
- Python 3.12, venv có sẵn: `source .venv/Scripts/activate`
- MongoDB Community ≥ 7.0 chạy **single-node replica set** (`?replicaSet=rs0`) — Change Streams KHÔNG chạy trên standalone. Smoke test: `mongosh --quiet --eval "db.hello().isWritablePrimary"` phải trả `true`.
- Config tập trung ở `.env` (không commit) + `src/config.py`. Khi triển khai thay đổi cấu hình, đồng bộ `config.py`, `.env`, `.env.example` và đặc tả §5.1; không commit `.env` hoặc tiết lộ secret.

Lệnh hay dùng:

```bash
pytest tests/test_cost_engine.py -q        # test đúng một module
python run_demo.py --step 3                # debug đúng một bước demo
mongosh "$MONGO_URI" mongo/00_reset.js     # reset DB (thứ tự: 00 → 01 → 03)
```

## 4. Trạng thái repo (agent xong phase nào cập nhật mục này)

*Lần cuối cập nhật: 05/11/2026 (Tối ưu E2E OpenCode + Jev-1.14 + audit docs đồng bộ)*

- ✅ **P0 hoàn thành** — `src/config.py`, `.env`, `.env.example`, khung thư mục.
- ✅ **P1 hoàn thành (12/10)** — `mongo/00_reset.js`, `01_collections.js` (4 collections + validator strict), `03_seed.js` (giá 2 kỳ + budget 5 USD + trace banking tĩnh); nghiệm thu: pricing = 2, negative test validator 6/6, chạy lại 2 lần không nhân đôi.
- ✅ **P2 hoàn thành (12/10)** — `src/simulator.py`; nghiệm thu trên MongoDB thật (validator strict P1): `--traces 200` → 200 traces / 803 spans, ca `agent_loop` đúng 60 span (50 OK + 10 CIRCUIT_OPEN), 0 span `cache_read > input`, chạy lại không nhân đôi và cùng hash (deterministic).
- ✅ **P2b hoàn thành (12/10)** — `src/opencode_collector.py` (OpenCode v2.0.26, API `/api/*`, message phẳng + cursor) + test mocked 6/6 (5 case mapping + cursor pagination) + seed giá `glm-5.3-flash` (pricing = 3); nghiệm thu live: 1 session thật → 155 spans (66 LLM + 89 TOOL), tag `opencode`, chạy lại không nhân đôi.
- ✅ **P4a hoàn thành (13/10)** — `src/budget_alert.py` (3 tầng cảnh báo + circuit breaker + burn rate) + `tests/test_budget_alert.py`; nghiệm thu trên MongoDB thật: pass 7/7 test (B1–B7), chạy lại 2 lần liên tiếp không lỗi, dọn dẹp sạch workspace `ws_test_p4a` (0 leftovers), `ws_banking` nguyên vẹn; hook cost_engine đã nối ở P3 (15/10).
- ✅ **P3 hoàn thành (15/10)** — `src/cost_engine.py` (lookup pricing theo cửa sổ thời gian + công thức 4.1–4.4 + `apply_span`/`recompute_trace`/CLI) + `tests/test_cost_engine.py`; nghiệm thu trên MongoDB thật: pass 11/11 (C1 = 0.00753, C3 Q2 > Q3, idempotent, hook `charge()`), dọn sạch workspace `ws_test_p3` (0 leftovers), `ws_banking` nguyên vẹn.
- ✅ **P4b hoàn thành (15/10)** — `src/eval_worker.py` (Change Streams + fallback polling 500ms + NLI mock deterministic + judge mẫu 10%) + `tests/test_eval_worker.py`; nghiệm thu trên MongoDB thật: pass 9/9 (5 unit + 4 integration), live span `pending → completed`, `flag: true` → trace cha `has_hallucination: true`, dọn sạch workspace `ws_test_p4b` (0 leftovers), `ws_banking` nguyên vẹn.
- ✅ **P5 hoàn thành (15/10)** — `mongo/02_indexes.js` (5 chỉ mục: traces compound, spans trace_id, 2 partial, TTL 14 ngày), `pipelines/model_report.js` (aggregation $percentile approximate t-digest P50/P95/P99 duration + TTFT theo model), `pipelines/trace_tree.js` (tái lập cây trace + ước lượng depth); nghiệm thu: explain before/after chứng minh `totalDocsExamined` giảm rõ rệt (traces 2 → 1; spans 157 → 0, stage SORT → FETCH), kết quả mẫu lưu `results/explain_before.sample.json`, `explain_after.sample.json`, `model_report.sample.json`.
- ✅ **P6 hoàn thành (15/10)** — `run_demo.py` (orchestrator 10 buoc end-to-end, ho tro `--step N`, in bang checklist tong ket buoc 9, luu results/*.sample.json); nghiem thu tren MongoDB that: chay tron 10 buoc khong loi, tat ca 10 tieu chi buoc 9 PASS lien tiep 3 lan chay (deterministic voi seed 42), invariant Σ span cost = trace total (< 1e-6), circuit breaker dung 10 spans CIRCUIT_OPEN, 0 workspace test rac.
- ✅ **P7 Dashboard & NoSQL Engine (15/10)** — `src/dashboard.py` (Flask + SSE realtime 7 trang: Overview/Traces/Ảo giác/Ngân sách/Bảng giá/Tối ưu NoSQL/Trực tiếp) + `templates/dashboard.html` + `static/dashboard.{css,js}` + `tests/test_dashboard.py`; nghiệm thu: server + API 200, SSE kết nối, full suite pass 76/76 tests (17 dashboard + 4 regressions + 4 launcher, 15 eval worker, 10 budget alert, 19 cost engine, 7 collector). Tích hợp module NoSQL: Explain Plan benchmark (COLLSCAN vs IXSCAN giảm 38x docs), phân tích bộ nhớ Partial Index, sandbox kiểm thử $jsonSchema bắt lỗi 121, giám sát Oplog Change Streams và toán tử đồ thị `$graphLookup` cho cây trace.
- ✅ **Tích hợp TypeSafe Jev-1.14 (15/10)** — Model System One qua OpenRouter `/api/alpha/decisions`: thẩm định faithfulness thời gian thực (`noul`/`score`) trong `eval_worker.py` (chi phí $0.042/1M input, $0 output; tự động fallback mock tất định cho CI/demo) và ngắt mạch sớm khi phát hiện chuỗi lặp (`choice`) trong `budget_alert.py`. Gia cố hiện tại yêu cầu opt-in, mặc định tắt; kết quả nghiệm thu lịch sử không thay thế test cho thay đổi mới.
- ✅ **Seed giá OpenRouter (15/10)** — 4 dòng `model_pricing` provider `openrouter` (deepseek-v4.1-flash, muse-spark-1.3, gemini-3.8-flash, glm-5.3-flash) từ `GET /api/v1/models`, hiệu lực từ 15/10 (lookup lấy bản mới nhất khi trùng pattern); pricing seed = 7, checklist P6 cập nhật `== 7`.
- Docs đã audit 05/11/2026; tồn đọng duy nhất còn lại: đề cương docx/pdf mục 7.1 ghi "sáu tuần, 13/10–23/11/2026" — user sửa tay trước khi nộp (xem ghi chú cuối §10 Kế hoạch chi tiết).

## 5. Nguyên tắc bất di bất dịch (vi phạm một điều là phá demo)

1. **Deterministic** — chuỗi `reset → init → seed → simulate → demo` với `RANDOM_SEED=42` cho cùng kết quả mọi lần. Mọi random phải qua seed. Ngoại lệ duy nhất: luồng OpenCode thật (demo live), ghi rõ trong báo cáo.
2. **Không số điền tay** — mọi số liệu đưa vào báo cáo phải sinh từ script và xuất file vào `results/`.
3. **Idempotent** — script mongo xóa rồi tạo (drop → create → insert), chạy 2 lần không nhân đôi. Collector: span `_id = "oc_" + messageID/partID`.
4. **Tách lớp** — simulator / cost_engine / budget_alert / eval_worker giao tiếp qua MongoDB, dùng chung `config.py`. Ngoại lệ: `cost_engine` import `budget_alert` để cập nhật span, trace, budget và alerts trong cùng transaction.
5. **Không hardcode** — URI, tên DB, ngưỡng, sample rate… tất cả qua `config.py`.
6. **Nghiệm thu bằng lệnh** — mỗi phase có lệnh kiểm tra cụ thể (§8); chưa pass thì không sang phase sau.

## 6. Hợp đồng dữ liệu & bất biến kinh tế (không đổi nếu không được yêu cầu)

- **Non-double-counting (OTel):** `cache_read` là tập con của `input` → `T_uncached = input − cache_read`. `cost_engine` **phải** raise `ValueError` khi `cache_read > input_tokens` (unit test C2).
- **Công thức 4.1–4.4, case kiểm chứng bắt buộc:** input 2100 / cache_read 1536 / output 420, giá Q3 (uncached 2.50 / cache_read 1.25 / output 10.00 per 1M) → **C_span = 0.00753 USD (±1e-5)**. Test C1 assert đúng con số này.
- Làm tròn chi phí **5 chữ số thập phân**; invariant: `Σ cost span = total_cost_usd` với sai lệch **< 1e-6**.
- **Budget 3 tầng:** mốc 50% / 80% / 100%, mỗi mốc bắn đúng 1 lần (lưu `triggered[]`), `alerts.level ∈ {WARN_50, WARN_80, HARD_100, CIRCUIT_BREAKER}`. Cập nhật budget bằng `$inc`/`$set` nguyên tử — cấm pattern read-modify-write.
- **Circuit breaker:** ngắt khi trace ≥ 50 span (`CIRCUIT_BREAKER_MAX_SPANS=50`). Ca `agent_loop` kết thúc với tổng **60 span** (50 OK + 10 `CIRCUIT_OPEN`) — phương án đã chốt, đừng đổi lại thành "dừng ở span 51".
- **Worker:** span ghi với `evaluations.status: "pending"` → NLI chấm 100% lưu lượng (mock deterministic theo seed) → LLM-judge lấy mẫu 10% → `$set completed`. Nếu `flag: true` → `$set has_hallucination: true` trên **trace cha**.
- **4 collections có validator từ P1:** `traces`, `spans`, `model_pricing`, `budgets`. `alerts` sinh runtime bởi `budget_alert` (không validator) — đây là chủ đích, đừng "bổ sung" vào P1.
- 8 biến lõi: `MONGO_URI, DB_NAME, RANDOM_SEED, BUDGET_LIMIT_USD, ALERT_THRESHOLDS, CIRCUIT_BREAKER_MAX_SPANS, JUDGE_SAMPLE_RATE, NLI_MODEL_NAME`. Tùy chọn: `OPENROUTER_API_KEY` và `ENABLE_EXTERNAL_EVAL=false`; Jev chỉ bật khi chủ động đồng ý, tối đa 3 yêu cầu/60 giây/process riêng cho evaluation và semantic. Bật Jev gửi telemetry ra ngoài; demo dùng mock deterministic.

## 7. Quy ước code & git

- Docs/báo cáo viết tiếng Việt; định danh code tiếng Anh; comment tiếng Việt ngắn gọn, chỉ ghi constraint mà code không tự hiện ra.
- Nhánh `feat/<phase>-<module>` (VD `feat/p3-cost-engine`) → PR vào `dev` → `dev` merge vào `main` tại mỗi tag tuần (`w1`…`w4`); `main` luôn chạy được.
- Commit conventional, mô tả không dấu: `feat(cost): pricing lookup theo cua so thoi gian`.
- Tag `w1`…`w4` vào cuối mỗi tuần (thứ Tư) làm mốc demo cho GVHD.
- Commit `results/` mẫu của lần chạy tốt; không commit `.env`, `.venv/`, `__pycache__/`.
- **Không sửa `docs/*.docx` / `docs/*.pdf`** — đó là đề cương nộp khoa. Cần đổi nội dung thì soạn nội dung đề xuất và báo user.

## 8. Nghiệm thu mỗi phase (lệnh → kỳ vọng)

| Phase | Lệnh | Kỳ vọng |
|---|---|---|
| P0 | `python -c "from src.config import MONGO_URI; print(MONGO_URI)"` | in URI |
| P1 | seed xong: `db.model_pricing.countDocuments()` | = 7 (2 kỳ gpt-4o + 1 glm z.ai + 4 openrouter 15/10; lúc nghiệm thu P1 = 2, sau P2b = 3) |
| P2 | `python -m src.simulator --traces 200` | spans ≈ 600–900; ca `agent_loop` đúng 60 span |
| P2b | collector ingest 1 session thật | span khớp message assistant + tool part; có tag `opencode` |
| P3 | `pytest tests/test_cost_engine.py -q` | pass đủ 4 case (C1 = 0.00753) |
| P4a | `pytest tests/test_budget_alert.py -q` | pass; đúng 3 mốc, không lặp |
| P4b | worker chạy + simulator ghi ca ảo giác | span `completed` + trace cha có `has_hallucination: true` |
| P5 | `mongosh ... pipelines/model_report.js` | bảng P50/P95/P99; `explain_before/after` có `totalDocsExamined` giảm rõ |
| P6 | `python run_demo.py` | checklist bước 9 PASS, chạy liên tiếp 3 lần |

---

## 9. 🔍 AUDIT DOCS SAU MỖI THAY ĐỔI LỚN (BẮT BUỘC)

**Vì sao:** dự án có 4 file markdown mô tả cùng một hệ thống; chúng **đã từng** lệch nhau (HUIT/HUFI, ngưỡng worker 5s/2s, đường dẫn cài đặt, đề cương ghi 6 tuần trong khi lịch thật 4 tuần). Docs lệch → agent sau code theo spec cũ → demo vỡ. Chi phí audit thấp hơn nhiều chi phí sửa code theo docs sai.

**Kích hoạt audit khi có BẤT KỲ thay đổi nào sau đây:**

- Tạo / sửa / xóa module Python, script mongo, pipeline, test
- Đổi schema/validator, biến env, ngưỡng (thresholds), công thức chi phí, seed data
- Đổi kịch bản demo, bước `run_demo`, lệnh nghiệm thu
- Đổi timeline, phân công, tên thành viên
- Hoàn thành một phase → cập nhật §4 (file này), dòng "Trạng thái hiện tại" README, checklist mục 9/10 của hai file kế hoạch
- Sửa `README.md` (bất kỳ lý do gì)

**Quy trình 4 bước — làm trong cùng PR/commit với thay đổi code, không để "sửa sau":**

1. **Liệt kê surface thay đổi:** thay đổi này đụng đến mục nào của file docs nào?
2. **Grep bất biến chéo file** — checklist dưới, tất cả phải còn khớp:
   - [ ] `0.00753` giống nhau ở README (Công thức chi phí) + Kế hoạch chi tiết §4.2 + Kế hoạch triển khai §5.5 (case C1)
   - [ ] Ngưỡng `50/80/100`, `CIRCUIT_BREAKER_MAX_SPANS=50`, `JUDGE_SAMPLE_RATE=0.10` khớp giữa `.env.example` ↔ `config.py` ↔ README ↔ đặc tả module
   - [ ] Danh sách 5 chỉ mục (traces compound; spans `trace_id`; 2 partial; TTL 14 ngày) giống nhau ở README + Kế hoạch chi tiết §4.5 + Kế hoạch triển khai §5.8
   - [ ] Timeline `08/10 – 04/11` và phân công Phát/Vinh/Quân không lệch giữa 3 file
   - [ ] 8 biến lõi và hai biến tùy chọn `.env.example` = đặc tả §5.1 Kế hoạch triển khai
   - [ ] Cây repo thật = cây ở README (Cấu trúc repo) = §3 Kế hoạch triển khai
   - [ ] Số collections (4 có validator + `alerts` runtime) thống nhất giữa README + Kế hoạch chi tiết §4.1
3. **Sửa đồng bộ tất cả file bị ảnh hưởng** — mỗi file docs có vai trò riêng (§2), cập nhật đúng chỗ nó nói về nội dung đó.
4. **Ghi audit vào commit:** message dạng `docs: sync <nội dung> sau <thay đổi>`, mô tả PR liệt kê các file đã đối chiếu.

**Đầu ra tối thiểu của audit** (ghi vào mô tả PR): bảng 3 cột `file docs | mục ảnh hưởng | đã sửa/cần sửa gì`. Phát hiện mâu thuẫn mà không chắc hướng xử lý → dừng và hỏi user, đừng tự đoán.

> Chạy nhanh trong ZCode: gõ `/docs-audit` (file `.zcode/commands/docs-audit.md`) — lệnh audit **độc lập**: đọc toàn bộ source code + docs rồi đối chiếu checklist §9, không cần gắn với một thay đổi cụ thể; checklist §9 vẫn là nguồn sự thật.

---

## 10. Hướng dẫn tối ưu

### 10.1. Tối ưu workflow khi làm việc trong repo

- **Đọc spec trước, code sau:** mở đúng mục đặc tả (§5 Kế hoạch triển khai) trước khi viết file mới — mọi module đã được đặc tả đến chữ ký hàm, đừng tự chế interface.
- **Test hẹp:** sửa module nào chạy test module đó (`pytest tests/test_X.py -q`); chỉ chạy full `pytest tests/ -v` trước khi commit/PR.
- **Debug demo theo bước:** `python run_demo.py --step N`; không reset cả DB chỉ để xem một bước.
- **Dữ liệu thử nhỏ:** khi đang phát dùng `generate(50)` thay vì 200 — đủ bắt lỗi hợp đồng dữ liệu, nhanh gấp 4.
- **Không cài lại môi trường:** venv đã có sẵn; chỉ `pip install` khi thêm dependency — và khi thêm phải cập nhật cả README (Yêu cầu hệ thống) lẫn đặc tả môi trường.
- **Gom thao tác:** đọc trọn file trước khi sửa; các chỉnh sửa liên quan gom một lượt thay đổi, tránh 10 Edit rời rạc trên cùng file.
- **Không cải tiến ngoài spec:** không thêm dependency/framework hay refactor kiến trúc khi không được yêu cầu — đồ án nghiệm thu theo đúng sản phẩm đã cam kết (mục 7.2 đề cương).

### 10.2. Tối ưu kỹ thuật (MongoDB / Python)

**MongoDB:**

- 1 process = 1 `MongoClient` (singleton module-level, lấy URI từ `config.py`) — không mở connection trong từng hàm.
- Ghi hàng loạt: simulator dùng `insert_many(..., ordered=False)` — không insert từng span bằng vòng lặp gọi riêng lẻ khi sinh 600–900 spans.
- Tài nguyên (budget, tổng trace) chỉ cập nhật bằng `update_one` + `$inc`/`$set` nguyên tử.
- **Tạo index SAU khi có dữ liệu** (đúng P5): tạo sớm phá kịch bản `explain()` before/after — đó là bằng chứng hiệu năng cho chương 6 báo cáo.
- `$percentile` dùng `method: "approximate"` (t-digest) — không `$sort` toàn collection rồi tự tính phân vị.
- Partial index chỉ cho cờ ảo giác/span lỗi; TTL index bắt buộc `partialFilterExpression: { tags: "staging" }` — không để TTL xóa nhầm dữ liệu production.
- Không dùng Time Series Collections cho `traces`/`spans` (cần update bất đồng bộ + unique index) — chỉ cân nhắc cho rollups tổng hợp.

**Python:**

- Chỉ stdlib + `pymongo` + `python-dotenv` (+`pytest` cho test). Không thêm numpy/pandas — quy mô demo không cần. Ngoại lệ duy nhất: **Flask** cho dashboard P7 (ngoài đề cương, đã nghiệm thu §4).
- NLI mock phải **deterministic theo seed** (cấm `random` thuần), mô phỏng độ trễ 50–150ms; judge sample rate đọc từ `config.py`.
- Số tiền: `round(x, 5)`; so sánh tổng dùng dung sai `1e-6`, không so `==` với float.
