"""Test suite P4a: budget_alert 3 tang va circuit breaker tren MongoDB that.

Workspace kiem thu rieng biet: ws_test_p4a.
Khong bao gio can thiep vao ws_banking hay du lieu cua simulator.
"""

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

import pytest
from pymongo import MongoClient
from pymongo.errors import ConnectionFailure, ServerSelectionTimeoutError

from src import budget_alert
from src import config

TEST_WS = "ws_test_p4a"
TEST_TRACE_PREFIX = "tr_test_p4a_"
TEST_SPAN_PREFIX = "sp_test_p4a_"


@pytest.fixture(scope="session")
def mongo_client():
    """Ket noi MongoClient voi timeout ngan de skip test neu MongoDB khong kha dung."""
    client = MongoClient(config.MONGO_URI, serverSelectionTimeoutMS=2000)
    try:
        client.admin.command("ping")
    except (ServerSelectionTimeoutError, ConnectionFailure):
        pytest.skip("MongoDB khong the ket noi — bo qua test budget_alert tren DB that")
    return client


@pytest.fixture()
def clean_workspace(mongo_client):
    """Fixture khoi tao va don dep workspace test ws_test_p4a truoc va sau moi test."""
    db = mongo_client[config.DB_NAME]

    def _cleanup():
        db.budgets.delete_many({"workspace_id": TEST_WS})
        db.alerts.delete_many({"workspace_id": TEST_WS})
        db.traces.delete_many({"_id": {"$regex": f"^{TEST_TRACE_PREFIX}"}})
        db.spans.delete_many({"_id": {"$regex": f"^{TEST_SPAN_PREFIX}"}})

    # Dọn dẹp trước test để tránh dữ liệu tồn đọng từ lần trước
    _cleanup()

    # Chèn bản ghi budget khởi tạo cho workspace test
    db.budgets.insert_one({
        "workspace_id": TEST_WS,
        "budget_limit_usd": 5.0,
        "current_spend_usd": 0.0,
        "cycle_start": None,
        "cycle_end": None,
        "alert_thresholds": [0.5, 0.8, 1.0],
        "triggered": [],
        "circuit_breaker_open": False,
    })

    yield db

    # Dọn dẹp sạch sau test
    _cleanup()


def test_b1_threshold_alerts_progression(clean_workspace):
    """B1: spec §5.6.1: nap 2.60 -> +1.50 -> +1.10 -> +0.50 theo cac moc canh bao."""
    db = clean_workspace

    # Lần 1: 0 -> 2.60 (52%) -> bắn WARN_50
    res1 = budget_alert.charge(TEST_WS, 2.60)
    assert res1 == ["WARN_50"]

    # Lần 2: 2.60 -> 4.10 (82%) -> bắn WARN_80
    res2 = budget_alert.charge(TEST_WS, 1.50)
    assert res2 == ["WARN_80"]

    # Lần 3: 4.10 -> 5.20 (104%) -> bắn HARD_100
    res3 = budget_alert.charge(TEST_WS, 1.10)
    assert res3 == ["HARD_100"]

    # Lần 4: 5.20 -> 5.70 (114%) -> không bắn thêm cảnh báo mới
    res4 = budget_alert.charge(TEST_WS, 0.50)
    assert res4 == []

    # Kiểm tra tổng số alert và danh sách triggered
    alerts_count = db.alerts.count_documents({"workspace_id": TEST_WS})
    assert alerts_count == 3

    budget_doc = db.budgets.find_one({"workspace_id": TEST_WS})
    assert budget_doc is not None
    assert budget_doc["triggered"] == ["WARN_50", "WARN_80", "HARD_100"]
    assert abs(budget_doc["current_spend_usd"] - 5.70) < 1e-6


def test_b2_single_charge_crosses_multiple_thresholds(clean_workspace):
    """B2: mot lan nap don 0 -> 4.50 (90%) vuot dong thoi 50% va 80%."""
    db = clean_workspace

    res = budget_alert.charge(TEST_WS, 4.50)
    assert res == ["WARN_50", "WARN_80"]

    alerts_count = db.alerts.count_documents({"workspace_id": TEST_WS})
    assert alerts_count == 2

    budget_doc = db.budgets.find_one({"workspace_id": TEST_WS})
    assert budget_doc is not None
    assert budget_doc["triggered"] == ["WARN_50", "WARN_80"]
    assert abs(budget_doc["current_spend_usd"] - 4.50) < 1e-6


def test_b3_negative_amount_raises_value_error(clean_workspace):
    """B3: so tien am gay loi ValueError va khong thay doi current_spend_usd."""
    db = clean_workspace

    with pytest.raises(ValueError, match="amount_usd khong duoc am"):
        budget_alert.charge(TEST_WS, -1.0)

    budget_doc = db.budgets.find_one({"workspace_id": TEST_WS})
    assert budget_doc is not None
    assert budget_doc["current_spend_usd"] == 0.0


def test_b4_unknown_workspace_returns_empty(clean_workspace):
    """B4: workspace khong ton tai tra ve [] va khong tao alert nao."""
    db = clean_workspace
    unknown_ws = "ws_unknown_nonexistent"

    res = budget_alert.charge(unknown_ws, 1.0)
    assert res == []

    alerts_count = db.alerts.count_documents({"workspace_id": unknown_ws})
    assert alerts_count == 0


def test_b5_circuit_breaker_span_count(clean_workspace):
    """B5: trace co 50 OK spans -> charge kich hoat circuit breaker duy nhat 1 lan."""
    db = clean_workspace
    trace_id = f"{TEST_TRACE_PREFIX}loop"

    # Fixture tối thiểu: bypass_document_validation để chèn fixture nhanh và đơn giản
    db.traces.insert_one(
        {
            "_id": trace_id,
            "workspace_id": TEST_WS,
            "start_time": datetime(2026, 10, 7, 0, 0, 0, tzinfo=timezone.utc),
            "status": "in_progress",
        },
        bypass_document_validation=True,
    )

    spans = [
        {
            "_id": f"{TEST_SPAN_PREFIX}loop_{i:02d}",
            "trace_id": trace_id,
            "span_kind": "AGENT",
            "start_time": datetime(2026, 10, 7, 0, 0, 0, tzinfo=timezone.utc) + timedelta(seconds=i),
            "status": {"code": "OK"},
        }
        for i in range(50)
    ]
    db.spans.insert_many(spans, bypass_document_validation=True)

    # Lần charge đầu tiên: có trace_id và số OK span >= 50 -> trip circuit breaker
    budget_alert.charge(TEST_WS, 0.01, trace_id=trace_id)
    assert budget_alert.is_open(TEST_WS) is True

    cb_alerts = db.alerts.count_documents({"workspace_id": TEST_WS, "level": "CIRCUIT_BREAKER"})
    assert cb_alerts == 1

    # Lần charge tiếp theo hoặc trip tiếp theo: idempotent, không thêm alert thứ 2
    budget_alert.charge(TEST_WS, 0.01, trace_id=trace_id)
    budget_alert.trip(TEST_WS, "repeat_trip")
    cb_alerts_after = db.alerts.count_documents({"workspace_id": TEST_WS, "level": "CIRCUIT_BREAKER"})
    assert cb_alerts_after == 1


def test_b6_burn_rate(clean_workspace):
    """B6: kiem tra burn rate vuot nguong 0.5 USD/phut thi trip, duoi nguong thi binh thuong."""
    db = clean_workspace
    trace_id = f"{TEST_TRACE_PREFIX}burn"
    t0 = datetime(2026, 10, 7, 10, 0, 0, tzinfo=timezone.utc)

    # Fixture tối thiểu: bypass_document_validation để chèn fixture nhanh và đơn giản
    db.traces.insert_one(
        {
            "_id": trace_id,
            "workspace_id": TEST_WS,
            "start_time": t0,
            "status": "in_progress",
        },
        bypass_document_validation=True,
    )

    # Trường hợp chưa có span đã tính phí nào -> trả về False
    assert budget_alert.check_burn_rate(TEST_WS, window_s=60) is False

    # Span 1: chi phí 0.3 USD (dưới ngưỡng 0.5 USD của limit 5.0 / 10 * 60 / 60)
    db.spans.insert_one(
        {
            "_id": f"{TEST_SPAN_PREFIX}burn_01",
            "trace_id": trace_id,
            "span_kind": "LLM",
            "start_time": t0,
            "cost_usd": 0.3,
            "status": {"code": "OK"},
        },
        bypass_document_validation=True,
    )

    assert budget_alert.check_burn_rate(TEST_WS, window_s=60) is False
    assert budget_alert.is_open(TEST_WS) is False

    # Span 2: thêm 0.3 USD sau 10s -> tổng trong 60s là 0.6 USD > 0.5 USD ngưỡng burn rate
    db.spans.insert_one(
        {
            "_id": f"{TEST_SPAN_PREFIX}burn_02",
            "trace_id": trace_id,
            "span_kind": "LLM",
            "start_time": t0 + timedelta(seconds=10),
            "cost_usd": 0.3,
            "status": {"code": "OK"},
        },
        bypass_document_validation=True,
    )

    assert budget_alert.check_burn_rate(TEST_WS, window_s=60) is True
    assert budget_alert.is_open(TEST_WS) is True


def test_b7_atomicity_concurrent_charges(clean_workspace):
    """B7: 2 threads dong thoi nap 20 lan x 0.10 USD = 4.00 USD, WARN_50 ban dung 1 lan."""
    db = clean_workspace

    def worker():
        for _ in range(20):
            budget_alert.charge(TEST_WS, 0.10)

    with ThreadPoolExecutor(max_workers=2) as executor:
        f1 = executor.submit(worker)
        f2 = executor.submit(worker)
        f1.result()
        f2.result()

    budget_doc = db.budgets.find_one({"workspace_id": TEST_WS})
    assert budget_doc is not None
    assert abs(budget_doc["current_spend_usd"] - 4.00) < 1e-6

    warn_50_count = db.alerts.count_documents({"workspace_id": TEST_WS, "level": "WARN_50"})
    assert warn_50_count == 1
    assert "WARN_50" in budget_doc["triggered"]


def test_b8_semantic_loop_early_breaker_with_jev(clean_workspace, monkeypatch):
    """B8: kiem tra TypeSafe Jev-1.14 phat hien loop vo han va kich hoat early breaker."""
    db = clean_workspace
    trace_id = "tr_live_jev_loop"

    # Chèn 10 spans lặp để kích hoạt điều kiện kiểm tra Jev
    spans = [
        {
            "_id": f"{TEST_SPAN_PREFIX}loop_{i:02d}",
            "trace_id": trace_id,
            "operation_name": "execute_tool",
            "name": "bash",
            "status": {"code": "OK"},
        }
        for i in range(10)
    ]
    db.spans.insert_many(spans, bypass_document_validation=True)

    monkeypatch.setattr(config, "OPENROUTER_API_KEY", "sk-or-test-mock-key")
    monkeypatch.setattr(config, "ENABLE_EXTERNAL_EVAL", True)
    budget_alert.RATE_LIMITER.reset()

    class FakeResponse:
        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc_val, exc_tb):
            pass

        def read(self):
            # Jev primitive choice trả về { "answers": { "loop_status": { "choice": "stuck_loop" } } }
            return b'{"answers":{"loop_status":{"type":"choice","choice":"stuck_loop","confidence":0.85}}}'

    def fake_urlopen(req, timeout=3.0):
        assert "openrouter.ai/api/alpha/decisions" in req.full_url
        assert "typesafe/jev-1.14" in req.data.decode("utf-8")
        return FakeResponse()

    monkeypatch.setattr(budget_alert.urllib.request, "urlopen", fake_urlopen)

    assert budget_alert.is_open(TEST_WS) is False
    # Charge span thứ 10 -> Jev xác nhận stuck_loop -> trip semantic_loop_detected
    budget_alert.charge(TEST_WS, 0.001, trace_id=trace_id)

    assert budget_alert.is_open(TEST_WS) is True
    alert = db.alerts.find_one({"workspace_id": TEST_WS, "reason": "semantic_loop_detected"})
    assert alert is not None
    assert alert["level"] == "CIRCUIT_BREAKER"


def test_b9_skip_jev_semantic_loop_for_sim_and_test_traces(clean_workspace, monkeypatch):
    """B9: kiem tra tr_sim_ va tr_test_ tra False va khong tao request HTTP nao."""
    monkeypatch.setattr(config, "OPENROUTER_API_KEY", "sk-or-test-mock-key")
    monkeypatch.setattr(config, "ENABLE_EXTERNAL_EVAL", True)
    budget_alert.RATE_LIMITER.reset()

    http_call_count = 0

    def fake_urlopen(req, *args, **kwargs):
        nonlocal http_call_count
        http_call_count += 1
        raise AssertionError("HTTP request khong duoc phep goi voi trace simulated hoac test")

    monkeypatch.setattr(budget_alert.urllib.request, "urlopen", fake_urlopen)

    # Kiểm tra cả hai tiền tố tr_sim_ và tr_test_
    assert budget_alert.check_semantic_loop_with_jev("tr_sim_0001") is False
    assert budget_alert.check_semantic_loop_with_jev("tr_test_p4a_loop") is False
    assert http_call_count == 0


def test_semantic_loop_uses_latest_spans_in_chronological_order(clean_workspace, monkeypatch):
    import json

    trace_id = "tr_live_latest"
    start = datetime(2026, 10, 7, tzinfo=timezone.utc)
    clean_workspace.spans.insert_many([
        {"_id": f"{TEST_SPAN_PREFIX}latest_{i:02d}", "trace_id": trace_id,
         "operation_name": f"operation_{i:02d}", "start_time": start + timedelta(seconds=i)}
        for i in range(30)
    ], bypass_document_validation=True)
    monkeypatch.setattr(config, "OPENROUTER_API_KEY", "test")
    monkeypatch.setattr(config, "ENABLE_EXTERNAL_EVAL", True)
    budget_alert.RATE_LIMITER.reset()

    class Response:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

        def read(self):
            return b'{"answers":{"loop_status":{"choice":"stuck_loop"}}}'

    def request(req, timeout):
        state = json.loads(req.data)["state"]
        assert state.endswith(" -> ".join(f"operation_{i:02d}" for i in range(18, 30)))
        assert "operation_00" not in state
        return Response()

    monkeypatch.setattr(budget_alert.urllib.request, "urlopen", request)
    assert budget_alert.check_semantic_loop_with_jev(trace_id) is True


def test_b10_semantic_loop_opt_in_default_disabled(monkeypatch):
    """B10: khi ENABLE_EXTERNAL_EVAL = False (default), check_semantic_loop_with_jev tra False, khong goi HTTP."""
    trace_id = "tr_live_optin_off"
    from unittest.mock import MagicMock
    mock_db = MagicMock()
    mock_db.spans.find.return_value.sort.return_value.limit.return_value = [
        {"operation_name": "op"} for _ in range(12)
    ]
    monkeypatch.setattr(budget_alert, "DB", mock_db)
    monkeypatch.setattr(config, "OPENROUTER_API_KEY", "test-key")
    monkeypatch.setattr(config, "ENABLE_EXTERNAL_EVAL", False)
    budget_alert.RATE_LIMITER.reset()

    http_calls = 0

    def fail_if_called(req, *args, **kwargs):
        nonlocal http_calls
        http_calls += 1
        raise AssertionError("HTTP call khong duoc phep khi opt-in bi tat")

    monkeypatch.setattr(budget_alert.urllib.request, "urlopen", fail_if_called)
    assert budget_alert.check_semantic_loop_with_jev(trace_id) is False
    assert http_calls == 0


def test_b11_semantic_loop_rate_limiter_sliding_window(monkeypatch):
    """B11: rate limiter chi cho phep toi da 3 calls / cua so, cuoc goi thu 4 bi chan."""
    trace_id = "tr_live_ratelimit"
    from unittest.mock import MagicMock
    mock_db = MagicMock()
    mock_db.spans.find.return_value.sort.return_value.limit.return_value = [
        {"operation_name": "op"} for _ in range(12)
    ]
    monkeypatch.setattr(budget_alert, "DB", mock_db)
    monkeypatch.setattr(config, "OPENROUTER_API_KEY", "test-key")
    monkeypatch.setattr(config, "ENABLE_EXTERNAL_EVAL", True)
    budget_alert.RATE_LIMITER.reset()

    class OkResponse:
        def __enter__(self): return self
        def __exit__(self, *args): pass
        def read(self): return b'{"answers":{"loop_status":{"choice":"progressing"}}}'

    http_calls = 0

    def counting_urlopen(req, *args, **kwargs):
        nonlocal http_calls
        http_calls += 1
        return OkResponse()

    monkeypatch.setattr(budget_alert.urllib.request, "urlopen", counting_urlopen)

    # 3 lần đầu: qua rate limiter, thực hiện HTTP call
    assert budget_alert.check_semantic_loop_with_jev(trace_id) is False
    assert budget_alert.check_semantic_loop_with_jev(trace_id) is False
    assert budget_alert.check_semantic_loop_with_jev(trace_id) is False
    assert http_calls == 3

    # Lần thứ 4: vượt qua limiter 3/60s -> bị chặn, trả False mà không gọi HTTP thêm
    assert budget_alert.check_semantic_loop_with_jev(trace_id) is False
    assert http_calls == 3


def test_b12_semantic_loop_safe_error_logging(monkeypatch, capsys):
    """B12: loi API duoc bat an toan, khong ro ri API key hay noi dung prompt."""
    trace_id = "tr_live_safe_err"
    from unittest.mock import MagicMock
    mock_db = MagicMock()
    mock_db.spans.find.return_value.sort.return_value.limit.return_value = [
        {"operation_name": "op"} for _ in range(12)
    ]
    monkeypatch.setattr(budget_alert, "DB", mock_db)
    secret_key = "super-secret-sk-123456789"
    monkeypatch.setattr(config, "OPENROUTER_API_KEY", secret_key)
    monkeypatch.setattr(config, "ENABLE_EXTERNAL_EVAL", True)
    budget_alert.RATE_LIMITER.reset()

    def error_urlopen(req, *args, **kwargs):
        raise urllib.error.URLError("connection refused")

    monkeypatch.setattr(budget_alert.urllib.request, "urlopen", error_urlopen)
    res = budget_alert.check_semantic_loop_with_jev(trace_id)
    assert res is False

    captured = capsys.readouterr()
    assert secret_key not in captured.out
    assert secret_key not in captured.err
    assert "Recent sequence" not in captured.out
    assert "Semantic loop API unavailable" in captured.out


def test_b13_semantic_limiter_not_acquired_when_under_10_spans(monkeypatch):
    """B13: khi trace co duoi 10 spans, check_semantic_loop_with_jev khong acquire rate limiter quota."""
    trace_id = "tr_live_under_10"
    from unittest.mock import MagicMock
    mock_db = MagicMock()
    # Chỉ trả về 5 spans (< 10)
    mock_db.spans.find.return_value.sort.return_value.limit.return_value = [
        {"operation_name": "op"} for _ in range(5)
    ]
    monkeypatch.setattr(budget_alert, "DB", mock_db)
    monkeypatch.setattr(config, "OPENROUTER_API_KEY", "test-key")
    monkeypatch.setattr(config, "ENABLE_EXTERNAL_EVAL", True)
    budget_alert.RATE_LIMITER.reset()

    assert len(budget_alert.RATE_LIMITER._timestamps) == 0
    res = budget_alert.check_semantic_loop_with_jev(trace_id)
    assert res is False
    # Quota chưa bị acquire vì spans < 10
    assert len(budget_alert.RATE_LIMITER._timestamps) == 0


def test_b14_budget_alert_limiter_20_threads_concurrency():
    """B14: kiem tra limiter budget_alert co lap duoi 20 threads dong thoi: dung 3 True, 17 False."""
    import threading

    limiter = budget_alert.SlidingWindowRateLimiter(max_calls=3, window_seconds=60.0)
    results = []
    lock = threading.Lock()

    def worker():
        acquired = limiter.acquire()
        with lock:
            results.append(acquired)

    threads = [threading.Thread(target=worker) for _ in range(20)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert len(results) == 20
    assert results.count(True) == 3
    assert results.count(False) == 17
    with limiter._lock:
        assert len(limiter._timestamps) == 3


def test_b15_budget_alert_limiter_sliding_window_expiration(monkeypatch):
    """B15: kiem tra limiter budget_alert nhan lai quota sau khi het cua so 60 giay."""
    import time

    simulated_time = [2000.0]
    monkeypatch.setattr(time, "monotonic", lambda: simulated_time[0])
    limiter = budget_alert.SlidingWindowRateLimiter(max_calls=3, window_seconds=60.0)

    # 3 lần đầu tại t=2000.0 thành công
    assert limiter.acquire() is True
    assert limiter.acquire() is True
    assert limiter.acquire() is True
    # Lần 4 tại t=2000.0 bị chặn
    assert limiter.acquire() is False

    # Tiến thêm 30s (t=2030.0) -> vẫn còn trong cửa sổ 60s, vẫn bị chặn
    simulated_time[0] = 2030.0
    assert limiter.acquire() is False

    # Tiến thêm 31s nữa (t=2061.0, tổng 61s > 60s) -> 3 timestamp cũ hết hạn, quota được phục hồi
    simulated_time[0] = 2061.0
    assert limiter.acquire() is True
    assert limiter.acquire() is True
    assert limiter.acquire() is True
    assert limiter.acquire() is False
