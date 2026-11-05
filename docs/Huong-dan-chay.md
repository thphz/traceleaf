# Hướng dẫn chạy TraceLeaf

> Từ cài đặt trắng đến demo end-to-end, dashboard và chế độ dùng thật với OpenCode.
> Mọi lệnh chạy trên Windows PowerShell, thư mục repo `D:\traceleaf`.

## 1. Yêu cầu hệ thống

| Thành phần | Yêu cầu | Ghi chú |
|---|---|---|
| MongoDB Community | ≥ 7.0, **single-node replica set** (`replSetName: rs0`) | Change Streams không chạy trên standalone |
| Python | 3.12 + venv có sẵn `.venv` | `pip install -r requirements.txt` |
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
.venv\Scripts\python -m pip install -r requirements.txt
Copy-Item .env.example .env          # sửa MONGO_URI nếu cần
.venv\Scripts\python -c "from src.config import MONGO_URI; print(MONGO_URI)"
```

## 3. Nạp dữ liệu demo (P1)

```powershell
.venv\Scripts\python run_demo.py --step 1
```

Tạo 4 collections (validator strict) + 7 dòng giá (2 gpt-4o + 1 glm z.ai + 4 openrouter) + budget `ws_banking` 5 USD + 1 trace seed.
Nếu có mongosh, tương đương: `00_reset.js` → `01_collections.js` → `03_seed.js`.

## 4. Demo end-to-end (P6)

```powershell
.venv\Scripts\python run_demo.py            # trọn 10 bước, ~1 phút, checklist bước 9 phải ALL PASS
.venv\Scripts\python run_demo.py --step 3   # chạy riêng 1 bước để debug
.venv\Scripts\python -m pytest tests/ -q    # 55 tests (tự skip phần DB nếu Mongo chưa chạy)
```

Kết quả mẫu mỗi bước lưu ở `results/*.sample.json` (chỉ file `*.sample.json` mới được commit).

## 5. Dashboard realtime (P7)

```powershell
.venv\Scripts\python -m src.dashboard --port 5000   # mở http://127.0.0.1:5000
```

7 trang: Tổng quan · Traces · Ảo giác (duyệt đúng/sai) · Ngân sách (mở lại breaker khi kẹt) · Bảng giá (+ máy tính C1) · **Tối ưu NoSQL** (Explain Plan, WiredTiger, sandbox $jsonSchema, CDC Oplog) · Trực tiếp.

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

DB đang ở chế độ dùng thật (đã xóa traces/spans/alerts demo, budget về 0) — chạy lại demo để lấy dữ liệu mẫu.

## 8. Biến môi trường

8 biến chính trong `.env` (xem `.env.example`): `MONGO_URI, DB_NAME, RANDOM_SEED, BUDGET_LIMIT_USD, ALERT_THRESHOLDS, CIRCUIT_BREAKER_MAX_SPANS, JUDGE_SAMPLE_RATE, NLI_MODEL_NAME`.
Biến runtime tùy chọn (ngoài 8 biến, không commit): `OPENROUTER_API_KEY` (thẩm định và ngắt mạch sớm bằng TypeSafe Jev-1.14), `OPENCODE_BASE_URL` (mặc định `http://127.0.0.1:4096`), `OPENCODE_SERVER_USERNAME`/`OPENCODE_SERVER_PASSWORD`.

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
