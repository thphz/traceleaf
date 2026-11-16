# Hướng dẫn chạy TraceLeaf

> Từ cài đặt trắng đến demo end-to-end, dashboard và chế độ dùng thật với OpenCode.
> Mọi lệnh chạy trên Windows PowerShell, thư mục repo `D:\traceleaf`.

## 1. Yêu cầu hệ thống

| Thành phần | Yêu cầu | Ghi chú |
|---|---|---|
| MongoDB Community | ≥ 7.0, **single-node replica set** (`replSetName: rs0`) | Change Streams không chạy trên standalone |
| Python | 3.12; tạo `.venv` nếu chưa có | `pip install -r requirements.txt` |
| mongosh | khuyến nghị, **không bắt buộc** | Thiếu thì `run_demo.py` tự fallback qua pymongo |
| Node + OpenCode | tùy chọn (chế độ dùng thật) | `npm install -g opencode@2.0.26` + `opencode serve` |

Smoke test MongoDB:

```powershell
mongosh --quiet --eval "db.hello().isWritablePrimary"   # phải trả true (nếu có mongosh)
.venv\Scripts\python -c "from pymongo import MongoClient; print(MongoClient('mongodb://localhost:27017/traceleaf?replicaSet=rs0', serverSelectionTimeoutMS=2000).admin.command('ping'))"
```

## 2. Cài đặt lần đầu

```powershell
cd D:\traceleaf
if (!(Test-Path .venv)) { py -3.12 -m venv .venv }
.venv\Scripts\python -m pip install -r requirements.txt
if (!(Test-Path .env)) { Copy-Item .env.example .env }
```

Sửa `.env` nếu cần. Khi đổi tên database, giữ tên trong `MONGO_URI` và `DB_NAME` nhất quán; script mongosh dùng database trong URI.

## 3. Nạp dữ liệu demo (P1)

> **Cảnh báo:** chạy toàn bộ `run_demo.py` hoặc riêng `--step 1` sẽ xóa database đích rồi tạo lại. Chỉ dùng với database demo riêng, không dùng dữ liệu cần giữ.

```powershell
.venv\Scripts\python run_demo.py --step 1
```

Tạo 4 collections (validator strict) + 7 dòng giá (2 gpt-4o + 1 glm z.ai + 4 openrouter) + budget `ws_banking` 5 USD + 1 trace seed.
Nếu có mongosh, tương đương: `00_reset.js` → `01_collections.js` → `03_seed.js`.

## 4. Demo end-to-end (P6)

```powershell
.venv\Scripts\python run_demo.py            # trọn kịch bản; bước 10 OpenCode là tùy chọn
.venv\Scripts\python run_demo.py --step 3   # chạy riêng bước khi dữ liệu tiền đề đã có
.venv\Scripts\python -m pytest tests/ -q    # cần xem cả kết quả pass và skip
```

Test bị skip vì thiếu MongoDB không chứng minh luồng database đã đạt.

Kết quả mẫu mỗi bước lưu ở `results/*.sample.json` (chỉ file `*.sample.json` mới được commit).

## 5. Dashboard realtime (P7)

```powershell
.venv\Scripts\python -m src.dashboard --port 5000   # mở http://127.0.0.1:5000
```

Dashboard chỉ bind loopback; mọi POST phải là JSON, có header `X-TraceLeaf-Request: 1`; Origin nếu có phải khớp. Đây không phải xác thực: tiến trình cục bộ vẫn có thể gọi API.

9 trang: Tổng quan · Lịch sử · Traces · Ảo giác · Ngân sách · Bảng giá · Tối ưu NoSQL · **Toàn vẹn** · Trực tiếp.

Trang **Lịch sử** (`/#history`) tổng hợp mọi loại span theo ngày UTC. Chọn **Làm mới báo cáo** và xác nhận để tạo lại `history_daily`; bộ lọc chỉ áp dụng khi xem, không giới hạn dữ liệu được tổng hợp. Chi phí chưa tính được đếm riêng và chất lượng được tách theo evaluator. Dữ liệu nguồn đổi hoặc bị TTL xóa chỉ phản ánh sau lần làm mới tiếp theo; mốc hiển thị là lúc bắt đầu tổng hợp, không phải snapshot nhất quán.

```powershell
.venv\Scripts\python -m src.history_report --benchmark --output results/history_report.sample.json
```

Benchmark dùng database tạm riêng, không thay đổi database ứng dụng; thời gian đo được ghi vào file kết quả.

Trang **Toàn vẹn** (`/#integrity`) kiểm tra chỉ đọc: để trống workspace để kiểm tra toàn hệ thống hoặc nhập workspace cụ thể, chọn **Kiểm tra dữ liệu**, sau đó có thể **Xuất JSON kết quả**. Bốn trạng thái phân biệt khớp, cần làm mới, chênh lệch và thiếu bằng chứng. Ngân sách không có sổ charge nên số dư chênh lệch không tự chứng minh sai.

```powershell
.venv\Scripts\python -m src.data_integrity --demo --output results/data_integrity.sample.json
```

Demo chỉ ghi và dọn database tạm riêng; không sửa chi phí hay ngân sách ứng dụng.

## 6. Chế độ dùng thật với OpenCode

```powershell
opencode serve                                         # REST 127.0.0.1:4096, xem password trong log
$env:OPENCODE_SERVER_PASSWORD="<password trong log>"  # chỉ tồn tại trong phiên shell này
.venv\Scripts\python -m src.dashboard --port 5000     # trang Trực tiếp → Theo dõi đúng session ID
```

Làm việc trong OpenCode TUI như bình thường; dashboard ingest session → tính cost → worker chấm → đối chiếu với số OpenCode tự báo.
Lưu ý semantics: usage mỗi message của OpenCode là **cộng dồn** — không cộng tổng across messages khi báo cáo.

## 7. Quản lý dữ liệu

```powershell
.venv\Scripts\python run_demo.py            # khôi phục đầy đủ dữ liệu demo bất cứ lúc nào (reset deterministic seed 42)
```

Lệnh trên xóa database đích trước khi nạp lại; không dùng để khôi phục dữ liệu live cần giữ.

## 8. Biến môi trường

8 biến chính trong `.env` (xem `.env.example`): `MONGO_URI, DB_NAME, RANDOM_SEED, BUDGET_LIMIT_USD, ALERT_THRESHOLDS, CIRCUIT_BREAKER_MAX_SPANS, JUDGE_SAMPLE_RATE, NLI_MODEL_NAME`.
Tùy chọn: `OPENROUTER_API_KEY` và `ENABLE_EXTERNAL_EVAL=false`. Jev mặc định tắt; khi bật cần key và chấp nhận gửi telemetry ra ngoài. Evaluation và semantic có hạn mức riêng: mỗi luồng tối đa 3 yêu cầu/60 giây/process. Demo dùng mock deterministic. Không commit key. Biến runtime OpenCode tùy chọn: `OPENCODE_BASE_URL` (mặc định `http://127.0.0.1:4096`), `OPENCODE_SERVER_USERNAME`/`OPENCODE_SERVER_PASSWORD`.

## 9. Sự cố thường gặp

| Triệu chứng | Cách xử lý |
|---|---|
| `UnicodeEncodeError: 'charmap'` khi chạy script | Đã xử lý trong code (ép UTF-8); nếu còn, chạy trong Git Bash hoặc `set PYTHONUTF8=1` |
| Không có `mongosh` | Bình thường — `run_demo.py` bước 1 tự fallback pymongo |
| Port 5000/4096 bận, process mồ côi | Tìm đúng PID theo command line rồi kill: `Get-CimInstance Win32_Process -Filter "Name='python.exe'" \| ? CommandLine -like '*src.dashboard*'` → `Stop-Process -Id <pid>`; đừng kill theo port đại khái |
| `ServerSelectionTimeoutError`, test bị skip | MongoDB chưa chạy — khởi động service/replica set rồi chạy lại |
| Checklist báo `pricing=3/7` | Seed cũ — chạy `run_demo.py --step 1` để nạp đủ 7 dòng giá |
| Các mốc 80%/100% không xuất hiện trong budget demo | Demo 200 traces thường chỉ đạt 50% + breaker; bước 9 thử đủ 3 ngưỡng trên workspace tạm rồi xóa |
| Span chưa có giá | Bổ sung bảng giá phù hợp model và thời điểm, sau đó chạy lại cost engine; span vẫn chưa được tính phí |
| Transaction tính phí hoặc sandbox thất bại | Kiểm tra MongoDB là replica set primary hoặc mongos; standalone không hỗ trợ transaction cần thiết |
| Chi phí cũ không khớp | Span đã có `cost_usd` từ phiên bản cũ được xem là đã tính; đối chiếu span, trace và budget rồi phục hồi thủ công trước khi dùng số liệu |
