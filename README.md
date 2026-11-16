<a id="top"></a>

<p align="center">
  <img src="assets/traceleft-logo-new.jpg" alt="TraceLeaf" width="460">
</p>

<h1 align="center">TraceLeaf</h1>

<p align="center">
  <strong>Theo dõi hoạt động LLM, tính chi phí cache-aware và khai thác dữ liệu bằng MongoDB.</strong>
</p>

<p align="center">
  <a href="https://www.python.org/"><img src="https://img.shields.io/badge/Python-3.12-3776AB?style=flat-square&amp;logo=python&amp;logoColor=white" alt="Python 3.12"></a>
  <a href="https://www.mongodb.com/"><img src="https://img.shields.io/badge/MongoDB-7.0%2B-47A248?style=flat-square&amp;logo=mongodb&amp;logoColor=white" alt="MongoDB 7.0+"></a>
  <a href="https://flask.palletsprojects.com/"><img src="https://img.shields.io/badge/Flask-Dashboard-3B6D52?style=flat-square&amp;logo=flask&amp;logoColor=white" alt="Flask Dashboard"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/License-MIT-3B6D52?style=flat-square" alt="License MIT"></a>
</p>

<p align="center">
  <a href="#quick-start"><strong>Chạy nhanh</strong></a> &nbsp;·&nbsp;
  <a href="#features">Chức năng</a> &nbsp;·&nbsp;
  <a href="#configuration">Cấu hình</a> &nbsp;·&nbsp;
  <a href="#opencode">OpenCode</a> &nbsp;·&nbsp;
  <a href="#architecture">Kiến trúc</a> &nbsp;·&nbsp;
  <a href="#verification">Kiểm thử</a> &nbsp;·&nbsp;
  <a href="#documentation">Tài liệu</a>
</p>

---

TraceLeaf thu thập trace/span từ dữ liệu mô phỏng hoặc session OpenCode, tính chi phí theo bảng giá có hiệu lực tại thời điểm gọi, theo dõi ngân sách và đánh giá chất lượng bất đồng bộ. Dashboard Flask cung cấp giao diện quan sát, báo cáo lịch sử và kiểm tra tính toàn vẹn dữ liệu.

> Đây là đồ án nghiên cứu NoSQL tại **HUIT — Trường Đại học Công Thương TP.HCM**, thực hiện trong giai đoạn **08/10 – 04/11/2026**. Hệ thống phục vụ demo và thực nghiệm cục bộ, không phải dịch vụ giám sát production.

<a id="features"></a>

## Chức năng hiện có

Dashboard có 9 trang:

| Trang | Chức năng |
|:---|:---|
| **Tổng quan** | Thống kê chi phí, token, độ trễ và chất lượng; cập nhật qua SSE |
| **Lịch sử** | Báo cáo chi phí, token và chất lượng theo ngày UTC từ materialized view |
| **Traces** | Cây trace, waterfall và chi tiết I/O, token, chi phí của từng span |
| **Ảo giác** | Xem span bị gắn cờ và ghi nhận đánh giá thủ công |
| **Ngân sách** | Cảnh báo tại 50% / 80% / 100%, trạng thái circuit breaker và burn-rate |
| **Bảng giá** | Giá model theo cửa sổ thời gian và công cụ mô phỏng chi phí |
| **Tối ưu NoSQL** | Explain Plan, thống kê index/lưu trữ, sandbox `$jsonSchema` và Change Streams |
| **Toàn vẹn** | Đối soát trace/span, tham chiếu, báo cáo lịch sử, trạng thái xử lý và ngân sách; xuất JSON |
| **Trực tiếp** | Thu thập session OpenCode, tính phí và đối chiếu với chi phí do OpenCode báo |

Mô hình trace/span sử dụng ngữ nghĩa OTel GenAI và OpenInference. Các kỹ thuật MongoDB chính gồm transaction, `$jsonSchema`, Change Streams, `$percentile` approximate, `$graphLookup`, compound/partial/TTL index và materialized view bằng `$out`.

## Yêu cầu

| Thành phần | Yêu cầu |
|:---|:---|
| Python | 3.12; phụ thuộc được ghim trong [`requirements.txt`](requirements.txt) |
| MongoDB Community | ≥ 7.0, chạy replica set; môi trường local dùng single-node `rs0` |
| mongosh | Khuyến nghị để quản trị và chạy script JavaScript; demo có fallback bằng PyMongo |
| OpenCode | Tùy chọn cho telemetry thật; collector được viết theo API v2.0.26, prefix `/api/*` |

> [!IMPORTANT]
> **Không dùng MongoDB standalone:** Change Streams và transaction của luồng tính phí cần replica set hoặc mongos.

---

<a id="quick-start"></a>

## Chạy nhanh

Các lệnh dưới đây dùng **Windows PowerShell**, chạy từ thư mục gốc repo.

### 1. Chuẩn bị MongoDB

Nếu chưa có replica set, thêm cấu hình sau vào `mongod.cfg`:

```yaml
replication:
  replSetName: rs0
```

Khởi động lại service trong PowerShell có quyền quản trị, rồi khởi tạo replica set **một lần**:

```powershell
Restart-Service MongoDB
mongosh --quiet --eval "rs.initiate()"
mongosh --quiet --eval "db.hello().isWritablePrimary"
```

Chờ lệnh cuối trả về `true` trước khi chạy demo.

### 2. Chuẩn bị Python và cấu hình

```powershell
if (!(Test-Path .venv)) { py -3.12 -m venv .venv }
.venv\Scripts\python -m pip install -r requirements.txt
if (!(Test-Path .env)) { Copy-Item .env.example .env }
```

Sửa `.env` nếu cần. Mặc định kết nối `mongodb://localhost:27017/traceleaf?replicaSet=rs0`, database `traceleaf`. Khi đổi tên database, giữ tên trong `MONGO_URI` và `DB_NAME` nhất quán vì script mongosh dùng database trong URI.

### 3. Nạp demo và mở dashboard

> [!WARNING]
> **Cảnh báo mất dữ liệu:** chạy toàn bộ `run_demo.py` hoặc riêng `--step 1` sẽ xóa database đích rồi tạo lại. Chỉ dùng với database demo riêng, không trỏ vào dữ liệu cần giữ.

```powershell
.venv\Scripts\python run_demo.py
.venv\Scripts\python -m src.dashboard --port 5000
```

Mở **<http://127.0.0.1:5000>**. Dừng dashboard bằng `Ctrl+C`.

> [!CAUTION]
> Dashboard chỉ bind loopback và chưa có xác thực người dùng. API POST yêu cầu JSON, header `X-TraceLeaf-Request: 1` và Origin khớp nếu có; đây không phải cơ chế xác thực. Giao diện tải Chart.js, Lucide và font từ CDN nên cần kết nối mạng để hiển thị đầy đủ.

Demo khởi tạo schema và 7 bản ghi giá mẫu, sinh mặc định 200 trace, tính phí, đánh giá, kiểm tra cảnh báo và so sánh truy vấn trước/sau index. Bước 9 in checklist `PASS/FAIL`; kết quả từng bước được ghi vào `results/*.sample.json`. Bước 10 thu thập OpenCode là tùy chọn và được bỏ qua nếu server không khả dụng.

Luồng mô phỏng mặc định dùng `RANDOM_SEED=42` và evaluator mock để tái lập dữ liệu nghiệp vụ; thời gian đo và telemetry live không cố định. Ca `agent_loop` có **60 span: 50 OK + 10 `CIRCUIT_OPEN`**, không dừng lưu dữ liệu ở span 51.

<a id="configuration"></a>

## Cấu hình

[`src/config.py`](src/config.py) đọc `.env` ở gốc repo. Tám biến lõi và giá trị mặc định:

| Biến | Mặc định | Ý nghĩa |
|:---|:---|:---|
| `MONGO_URI` | `mongodb://localhost:27017/traceleaf?replicaSet=rs0` | Kết nối MongoDB |
| `DB_NAME` | `traceleaf` | Tên database ứng dụng |
| `RANDOM_SEED` | `42` | Seed cho dữ liệu mô phỏng |
| `BUDGET_LIMIT_USD` | `5.0` | Ngân sách workspace mặc định, USD |
| `ALERT_THRESHOLDS` | `0.5,0.8,1.0` | Ba mốc cảnh báo |
| `CIRCUIT_BREAKER_MAX_SPANS` | `50` | Ngưỡng span của circuit breaker |
| `JUDGE_SAMPLE_RATE` | `0.10` | Tỷ lệ lấy mẫu judge |
| `NLI_MODEL_NAME` | `mock-nli-v1` | Tên evaluator NLI mặc định |

> [!NOTE]
> Hai biến tùy chọn: `OPENROUTER_API_KEY` và `ENABLE_EXTERNAL_EVAL=false`. **Jev-1.14 mặc định tắt**; chỉ bật khi có key và chấp nhận gửi telemetry ra ngoài. Evaluation và semantic breaker có hạn mức riêng, mỗi luồng tối đa 3 yêu cầu/60 giây/process. Khi không dùng được evaluator ngoài, hệ thống dùng mock deterministic; kết quả mock không phải bằng chứng về độ chính xác phát hiện ảo giác trên thực tế.
>
> Không commit `.env`, mật khẩu hoặc API key.

---

<a id="opencode"></a>

## Telemetry thật từ OpenCode

Sau khi khởi tạo database demo hoặc chuẩn bị schema/bảng giá riêng, có thể dùng launcher:

```powershell
.venv\Scripts\python run_dashboard.py
```

Launcher thử dùng server OpenCode có sẵn hoặc khởi động `opencode serve`, rồi mở dashboard. Trên trang **Trực tiếp**, chọn đúng session cần theo dõi.

<details>
<summary><strong>Kết nối với server OpenCode tự quản lý</strong></summary>

Nếu tự quản lý server, chạy `opencode serve` ở terminal riêng; sau đó đặt thông tin kết nối trước khi mở dashboard:

```powershell
$env:OPENCODE_BASE_URL = "http://127.0.0.1:4096"
$env:OPENCODE_SERVER_USERNAME = "opencode"
$env:OPENCODE_SERVER_PASSWORD = "<mật khẩu của server nếu có>"
.venv\Scripts\python run_dashboard.py --external-serve
```

</details>

Collector chỉ đọc API OpenCode, ánh xạ session thành trace và message assistant/tool-call thành span trong workspace `ws_opencode`. ID span dựa trên message/part ID để ingest lại không nhân đôi; usage được chuẩn hóa thành `input_tokens = input + cache.read`.

Bảng giá seed là **dữ liệu mẫu có mốc hiệu lực**, không tự cập nhật theo nhà cung cấp. Model chưa có giá phù hợp sẽ còn chi phí chưa tính; cần bổ sung giá rồi xử lý lại. Số tiền đối chiếu với OpenCode phụ thuộc cả usage và quy tắc giá, không mặc nhiên là hóa đơn chính xác.

Circuit breaker quản lý trạng thái trong TraceLeaf và được simulator dùng để mô phỏng chặn gọi tiếp; collector không tự dừng agent hoặc hủy yêu cầu LLM bên OpenCode.

---

<a id="architecture"></a>

## Kiến trúc và dữ liệu

```mermaid
flowchart LR
    SIM[Simulator] --> DB[(MongoDB)]
    OC[OpenCode API] --> COL[Collector]
    COL --> DB
    DB --> COST[Cost engine + budget alerts]
    COST -->|transaction| DB
    DB --> EVAL[Eval worker]
    EVAL -->|kết quả đánh giá| DB
    DB --> HIST[History aggregation]
    HIST -->|"$out"| VIEW[(history_daily)]
    DB --> CHECK[Đối soát snapshot chỉ đọc]
    VIEW --> CHECK
    DB --> UI[Dashboard Flask + SSE]
    VIEW --> UI
    CHECK --> UI
```

Các collection chính đều là **Regular Document Collections**, không dùng Time Series:

| Collection | Vai trò |
|:---|:---|
| `traces` | Phiên thực thi và tổng chi phí/token |
| `spans` | Từng bước LLM, agent, tool, chain, retriever hoặc embedding |
| `model_pricing` | Giá theo model pattern và cửa sổ hiệu lực |
| `budgets` | Ngân sách, chi tiêu, mốc đã cảnh báo và trạng thái breaker |
| `alerts` | Cảnh báo sinh trong runtime, không có validator |
| `history_daily` | Báo cáo dẫn xuất có validator riêng, tạo khi làm mới |
| `tracked` | Session OpenCode đăng ký theo dõi trên dashboard |

Bốn collection đầu được khởi tạo với validator strict. `history_daily` không thuộc bộ bốn collection nguồn và không thay thế dữ liệu gốc.

Năm chỉ mục nguồn trong [`mongo/02_indexes.js`](mongo/02_indexes.js): compound trên `traces(workspace_id, start_time)`, index trên `spans(trace_id, start_time)`, hai partial index cho span ảo giác/span lỗi và TTL **14 ngày chỉ cho span có tag `staging`**. Demo tạo index sau khi có dữ liệu để đo `explain()` trước/sau.

### Quy tắc tính chi phí

`cache_read_tokens` là tập con của `input_tokens`, không được tính hai lần. Giá lưu theo **USD/1 triệu token**:

```text
uncached_input = input_tokens - cache_read_tokens
cost_usd = (
    uncached_input     * rate_uncached_input
  + cache_read_tokens  * rate_cache_read_input
  + cache_write_tokens * rate_cache_write_input
  + output_tokens      * rate_standard_output
  + reasoning_tokens   * rate_reasoning_output
) / 1_000_000
```

Ví dụ kiểm chứng: input `2100`, cache read `1536`, output `420`, cache write/reasoning `0`; giá uncached/cache read/output lần lượt `2.50 / 1.25 / 10.00` → **`0.00753 USD`**.

Chi phí span làm tròn 5 chữ số thập phân; tổng span phải khớp `total_cost_usd` của trace với sai lệch `< 1e-6`. Engine báo lỗi nếu cache read lớn hơn input. Việc ghi span, tổng trace, ngân sách và cảnh báo nằm trong cùng transaction; khi collector cập nhật span đã tính phí, engine chỉ áp dụng chênh lệch tiền/token.

### Báo cáo lịch sử và đối soát

- **Lịch sử** (`/#history`): chọn **Làm mới báo cáo** để tổng hợp toàn bộ span còn lưu bằng `$out`; bộ lọc ngày UTC/workspace/loại span/provider/model chỉ áp dụng khi đọc. Span chưa tính phí được đếm riêng, chất lượng tách theo evaluator. Báo cáo không realtime, không phải snapshot nguồn nhất quán hay bản sao lưu; thay đổi dữ liệu và TTL chỉ phản ánh sau lần làm mới.
- **Toàn vẹn** (`/#integrity`): kiểm tra chỉ đọc tại snapshot MongoDB, phân biệt **khớp / cần làm mới / chênh lệch / thiếu bằng chứng** và xuất JSON. Không tự sửa nguồn; do chưa có sổ charge, tổng span còn lưu không đủ để chứng nhận số dư ngân sách đúng/sai theo chu kỳ.

---

<a id="verification"></a>

## Kiểm thử và minh chứng

Chạy riêng bước demo khi dữ liệu tiền đề đã có, hoặc kiểm thử module liên quan:

```powershell
.venv\Scripts\python run_demo.py --step 3
.venv\Scripts\python -m pytest tests/test_cost_engine.py -q
.venv\Scripts\python -m pytest tests/ -q
```

> [!TIP]
> Các test tích hợp cần MongoDB khả dụng; test bị skip không chứng minh luồng database đã đạt.

Hai lệnh sau tạo database tạm cách ly, xuất minh chứng rồi dọn database tạm, không sửa database ứng dụng:

```powershell
.venv\Scripts\python -m src.history_report --benchmark --output results/history_report.sample.json
.venv\Scripts\python -m src.data_integrity --demo --output results/data_integrity.sample.json
```

Chỉ sử dụng số liệu do script sinh cho báo cáo; kết quả mẫu nằm trong [`results/`](results/). Không dùng số test hoặc thời gian chạy của một lần nghiệm thu cũ làm cam kết cho phiên bản hiện tại.

## Cấu trúc chính

<details>
<summary><strong>Xem cấu trúc thư mục</strong></summary>

```text
.
├── run_demo.py          # Điều phối demo end-to-end
├── run_dashboard.py     # Launcher dashboard và OpenCode server
├── requirements.txt     # Phụ thuộc Python
├── .env.example         # Mẫu cấu hình
├── src/                 # Simulator, collector, cost, budget, worker, history, integrity, dashboard
├── mongo/               # Reset, schema, seed và index
├── pipelines/           # Báo cáo theo model và cây trace
├── templates/           # HTML dashboard
├── static/              # CSS và JavaScript
├── tests/               # Unit/integration tests và fixtures
├── results/             # Minh chứng sinh từ script
├── assets/              # Logo
└── docs/                # Hướng dẫn, đặc tả và tài liệu nghiên cứu
```

</details>

---

<a id="documentation"></a>

## Tài liệu

| Tài liệu | Dùng khi |
|:---|:---|
| [Hướng dẫn chạy](docs/Huong-dan-chay.md) | Cài đặt, vận hành demo/dashboard và xử lý sự cố |
| [Kế hoạch triển khai code](docs/ke-hoach-trien-khai-code.md) | Tra đặc tả module, hợp đồng dữ liệu và lệnh nghiệm thu |
| [Kế hoạch chi tiết](docs/Kế%20hoạch%20chi%20tiết%20-%20LLM%20Observability%20với%20MongoDB.md) | Xem phạm vi đồ án, tiến độ và phân công |
| [Nghiên cứu LLM Observability với MongoDB](docs/LLM%20Observability%20Với%20MongoDB.md) | Tra cơ sở lý thuyết; không phải mọi phương án trong tài liệu đều đã triển khai |
| [Nghiên cứu B1.1–B1.2](docs/Quan_B1.1_B1.2_LLM_Observability_MongoDB.md) | OTel GenAI/OpenInference, Document vs Time Series và data dictionary |

## Nhóm thực hiện và giấy phép

- **Nguyễn Thành Phát:** lõi kỹ thuật và tổng hợp báo cáo.
- **Trương Hoàng Phước Vinh:** mô phỏng dữ liệu và cảnh báo ngân sách.
- **Nguyễn Văn Quân:** nghiên cứu nền, tối ưu hiệu năng và minh chứng.

<p align="center">
  Phát hành theo giấy phép <a href="LICENSE">MIT</a>.
</p>

<p align="center">
  <a href="#top">Về đầu trang</a>
</p>
