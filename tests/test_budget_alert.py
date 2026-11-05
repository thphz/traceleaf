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

    # Don dep truoc test de tranh du lieu ton dong tu lan truoc
    _cleanup()

    # Chen ban ghi budget khoi tao cho workspace test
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

    # Teardown don dep sach sau test
    _cleanup()


def test_b1_threshold_alerts_progression(clean_workspace):
    """B1: spec §5.6.1: nap 2.60 -> +1.50 -> +1.10 -> +0.50 theo cac moc canh bao."""
    db = clean_workspace

    # Lan 1: 0 -> 2.60 (52%) -> ban WARN_50
    res1 = budget_alert.charge(TEST_WS, 2.60)
    assert res1 == ["WARN_50"]

    # Lan 2: 2.60 -> 4.10 (82%) -> ban WARN_80
    res2 = budget_alert.charge(TEST_WS, 1.50)
    assert res2 == ["WARN_80"]

    # Lan 3: 4.10 -> 5.20 (104%) -> ban HARD_100
    res3 = budget_alert.charge(TEST_WS, 1.10)
    assert res3 == ["HARD_100"]

    # Lan 4: 5.20 -> 5.70 (114%) -> khong ban them canh bao moi
    res4 = budget_alert.charge(TEST_WS, 0.50)
    assert res4 == []

    # Kiem tra tong so alert va danh sach triggered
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

    # Minimal fixture: bypass_document_validation de chen fixture nhanh va don gian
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

    # Lan charge dau tien: co trace_id va so OK span >= 50 -> trip circuit breaker
    budget_alert.charge(TEST_WS, 0.01, trace_id=trace_id)
    assert budget_alert.is_open(TEST_WS) is True

    cb_alerts = db.alerts.count_documents({"workspace_id": TEST_WS, "level": "CIRCUIT_BREAKER"})
    assert cb_alerts == 1

    # Lan charge tiep theo hoac trip tiep theo: idempotent, khong them alert thu 2
    budget_alert.charge(TEST_WS, 0.01, trace_id=trace_id)
    budget_alert.trip(TEST_WS, "repeat_trip")
    cb_alerts_after = db.alerts.count_documents({"workspace_id": TEST_WS, "level": "CIRCUIT_BREAKER"})
    assert cb_alerts_after == 1


def test_b6_burn_rate(clean_workspace):
    """B6: kiem tra burn rate vuot nguong 0.5 USD/phut thi trip, duoi nguong thi binh thuong."""
    db = clean_workspace
    trace_id = f"{TEST_TRACE_PREFIX}burn"
    t0 = datetime(2026, 10, 7, 10, 0, 0, tzinfo=timezone.utc)

    # Minimal fixture: bypass_document_validation de chen fixture nhanh va don gian
    db.traces.insert_one(
        {
            "_id": trace_id,
            "workspace_id": TEST_WS,
            "start_time": t0,
            "status": "in_progress",
        },
        bypass_document_validation=True,
    )

    # Truong hop chua co span da tinh phi nao -> tra ve False
    assert budget_alert.check_burn_rate(TEST_WS, window_s=60) is False

    # Span 1: chi phi 0.3 USD (duoi nguong 0.5 USD cua limit 5.0 / 10 * 60 / 60)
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

    # Span 2: them 0.3 USD sau 10s -> tong trong 60s la 0.6 USD > 0.5 USD nguong burn rate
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

    # Chen 10 spans lap de kich hoat dieu kien kiem tra Jev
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

    monkeypatch.setenv("OPENROUTER_API_KEY", "sk-or-test-mock-key")

    class FakeResponse:
        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc_val, exc_tb):
            pass

        def read(self):
            # Jev primitive choice tra ve { "answers": { "loop_status": { "choice": "stuck_loop" } } }
            return b'{"answers":{"loop_status":{"type":"choice","choice":"stuck_loop","confidence":0.85}}}'

    def fake_urlopen(req, timeout=3.0):
        assert "openrouter.ai/api/alpha/decisions" in req.full_url
        assert "typesafe/jev-1.14" in req.data.decode("utf-8")
        return FakeResponse()

    monkeypatch.setattr(budget_alert.urllib.request, "urlopen", fake_urlopen)

    assert budget_alert.is_open(TEST_WS) is False
    # Charge span thu 10 -> Jev xac nhan stuck_loop -> trip semantic_loop_detected
    budget_alert.charge(TEST_WS, 0.001, trace_id=trace_id)

    assert budget_alert.is_open(TEST_WS) is True
    alert = db.alerts.find_one({"workspace_id": TEST_WS, "reason": "semantic_loop_detected"})
    assert alert is not None
    assert alert["level"] == "CIRCUIT_BREAKER"


def test_b9_skip_jev_semantic_loop_for_sim_and_test_traces(clean_workspace, monkeypatch):
    """B9: kiem tra tr_sim_ va tr_test_ tra False va khong tao request HTTP nao."""
    monkeypatch.setenv("OPENROUTER_API_KEY", "sk-or-test-mock-key")

    http_call_count = 0

    def fake_urlopen(req, *args, **kwargs):
        nonlocal http_call_count
        http_call_count += 1
        raise AssertionError("HTTP request khong duoc phep goi voi trace simulated hoac test")

    monkeypatch.setattr(budget_alert.urllib.request, "urlopen", fake_urlopen)

    # Kiem tra ca hai tien to tr_sim_ va tr_test_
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
    monkeypatch.setenv("OPENROUTER_API_KEY", "test")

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
