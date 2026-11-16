"""Test suite P4b: eval_worker danh gia ao giac bat dong bo.

Gom 2 phan:
1. Unit tinh khiet (khong can MongoDB, chay luon pass < 1s):
   - nli_score deterministic theo seed.
   - ca hallucination >= 0.5 (flag True).
   - ca normal < 0.5 (flag False).
   - should_sample deterministic + 100% voi span loi.
   - judge rationale sinh dung noi dung CoT.
2. DB that tren workspace ws_test_p4b:
   - skip neu khong the ket noi MongoDB.
   - live 1 trace hallucination -> span completed + trace cha has_hallucination: True.
   - live 1 trace normal -> span completed + trace cha has_hallucination: False.
   - startup_cleanup reset processing cu > 60s ve pending.
   - poll_once xu ly toan bo span pending.
   - fixture don dep sach workspace ws_test_p4b (0 leftovers), ws_banking nguyen ven.
"""

from datetime import datetime, timedelta, timezone
from typing import Any

import pytest
from pymongo import MongoClient
from pymongo.errors import ConnectionFailure, ServerSelectionTimeoutError

from src import config
from src import eval_worker as ew

TEST_WS = "ws_test_p4b"
TEST_TRACE_PREFIX = "tr_test_p4b_"
TEST_SPAN_PREFIX = "sp_test_p4b_"


# ==============================================================================
# PHẦN 1: UNIT TEST TINH KHIẾT (KHÔNG CẦN MONGODB)
# ==============================================================================

def test_unit_nli_score_deterministic():
    """NLI score phai tat dinh: cung span_id va seed tra cung mot gia tri moi lan."""
    span = {
        "_id": "sp_unit_001",
        "span_kind": "LLM",
        "io": {"metadata": {"expected_hallucination": False}},
    }
    first = ew.nli_score(span, seed=42)
    for _ in range(10):
        assert ew.nli_score(span, seed=42) == first


def test_unit_nli_score_hallucination_above_threshold():
    """Ca expected_hallucination = True phai cho score >= 0.5 (khoang [0.70, 0.95])."""
    span_meta = {
        "_id": "sp_unit_hal_01",
        "span_kind": "LLM",
        "io": {"metadata": {"expected_hallucination": True}},
    }
    score = ew.nli_score(span_meta, seed=42)
    assert 0.5 <= score <= 1.0
    assert 0.70 <= score <= 0.95

    # Test các biến thể metadata khác (tags, metadata phẳng)
    span_tags = {
        "_id": "sp_unit_hal_02",
        "span_kind": "LLM",
        "tags": ["simulated", "hallucination"],
    }
    assert ew.nli_score(span_tags, seed=42) >= 0.5


def test_unit_nli_score_normal_below_threshold():
    """Ca expected_hallucination = False hoac khong co phai cho score < 0.5 (khoang [0.02, 0.20])."""
    span_normal = {
        "_id": "sp_unit_norm_01",
        "span_kind": "LLM",
        "io": {"metadata": {"expected_hallucination": False}},
    }
    score = ew.nli_score(span_normal, seed=42)
    assert 0.0 <= score < 0.5
    assert 0.02 <= score <= 0.20

    span_empty_meta = {
        "_id": "sp_unit_norm_02",
        "span_kind": "LLM",
        "io": {},
    }
    assert ew.nli_score(span_empty_meta, seed=42) < 0.5


def test_unit_should_sample_deterministic_and_error():
    """should_sample phai tat dinh; span loi status.code == 'ERROR' phai luon duoc lay mau 100%."""
    error_span = {
        "_id": "sp_unit_err_01",
        "status": {"code": "ERROR"},
    }
    # Span lỗi luôn trả về True bất kể seed hay tỷ lệ
    assert ew.should_sample(error_span, seed=42) is True
    assert ew.should_sample(error_span, seed=999) is True

    normal_span = {
        "_id": "sp_unit_norm_samp_01",
        "status": {"code": "OK"},
    }
    # Tính tất định với cùng span và seed
    res1 = ew.should_sample(normal_span, seed=42)
    res2 = ew.should_sample(normal_span, seed=42)
    assert res1 == res2


def test_unit_judge_rationale_contents():
    """Judge CoT tra ve ly do phu hop voi loai span."""
    hal_span = {
        "_id": "sp_unit_j_01",
        "io": {"metadata": {"expected_hallucination": True}},
        "status": {"code": "OK"},
    }
    rationale_hal = ew.judge(hal_span, seed=42)
    assert "contradicts" in rationale_hal or "discrepancy" in rationale_hal

    norm_span = {
        "_id": "sp_unit_j_02",
        "io": {"metadata": {"expected_hallucination": False}},
        "status": {"code": "OK"},
    }
    rationale_norm = ew.judge(norm_span, seed=42)
    assert "aligned" in rationale_norm


def test_unit_evaluate_with_jev_mocked(monkeypatch):
    """Kiem tra tich hop TypeSafe Jev-1.14 khi co API key va response JSON hop le."""
    monkeypatch.setattr(config, "OPENROUTER_API_KEY", "sk-or-test-mock-key")
    monkeypatch.setattr(config, "ENABLE_EXTERNAL_EVAL", True)
    ew.RATE_LIMITER.reset()

    class FakeResponse:
        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc_val, exc_tb):
            pass

        def read(self):
            # Jev primitive noul trả về { "answers": { "is_hallucination": { "noul": 0.15 } } }
            return b'{"answers":{"is_hallucination":{"type":"noul","noul":0.15}}}'

    def fake_urlopen(req, timeout=3.5):
        assert "openrouter.ai/api/alpha/decisions" in req.full_url
        assert "typesafe/jev-1.14" in req.data.decode("utf-8")
        return FakeResponse()

    monkeypatch.setattr(ew.urllib.request, "urlopen", fake_urlopen)

    span = {
        "_id": "sp_jev_live_01",
        "span_kind": "LLM",
        "io": {
            "input": {"messages": [{"role": "user", "content": "What is Python?"}]},
            "output": {"content": "Python is a programming language."},
        },
    }

    res = ew.evaluate_with_jev(span)
    assert res is not None
    assert res["model"] == "typesafe/jev-1.14"
    assert res["score"] == 0.15
    assert res["flag"] is False
    assert res["evaluator_type"] == "typesafe_system_one"

    err_span = {
        "_id": "sp_unit_j_03",
        "status": {"code": "ERROR"},
    }
    rationale_err = ew.judge(err_span, seed=42)
    assert "ERROR" in rationale_err

    tool_span = {
        "_id": "sp_jev_tool_01",
        "span_kind": "TOOL",
        "io": {
            "input": {"tool_name": "read", "arguments": {"path": "a.py"}},
            "output": {"result": "print(1)"},
        },
    }
    assert ew.evaluate_with_jev(tool_span) is None


def test_unit_evaluate_with_jev_opt_in_default_disabled(monkeypatch):
    """Kiem tra mac dinh ENABLE_EXTERNAL_EVAL = False se khong goi Jev."""
    monkeypatch.setattr(config, "OPENROUTER_API_KEY", "sk-or-test-mock-key")
    monkeypatch.setattr(config, "ENABLE_EXTERNAL_EVAL", False)
    ew.RATE_LIMITER.reset()

    http_calls = 0

    def fail_call(req, *args, **kwargs):
        nonlocal http_calls
        http_calls += 1
        raise AssertionError("Khong duoc goi HTTP khi chua opt-in")

    monkeypatch.setattr(ew.urllib.request, "urlopen", fail_call)

    span = {
        "_id": "sp_jev_optin_01",
        "span_kind": "LLM",
        "io": {
            "input": {"messages": [{"role": "user", "content": "hi"}]},
            "output": {"content": "hello"},
        },
    }
    assert ew.evaluate_with_jev(span) is None
    assert http_calls == 0


def test_unit_evaluate_with_jev_rate_limiter_max_3(monkeypatch):
    """Kiem tra sliding window limiter gioi han 3 calls / cua so, cuoc goi 4 tra None."""
    monkeypatch.setattr(config, "OPENROUTER_API_KEY", "sk-or-test-mock-key")
    monkeypatch.setattr(config, "ENABLE_EXTERNAL_EVAL", True)
    ew.RATE_LIMITER.reset()

    class FakeResponse:
        def __enter__(self): return self
        def __exit__(self, *args): pass
        def read(self): return b'{"answers":{"is_hallucination":{"noul":0.10}}}'

    http_calls = 0

    def counting_call(req, *args, **kwargs):
        nonlocal http_calls
        http_calls += 1
        return FakeResponse()

    monkeypatch.setattr(ew.urllib.request, "urlopen", counting_call)

    span = {
        "_id": "sp_jev_rl_01",
        "span_kind": "LLM",
        "io": {
            "input": {"messages": [{"role": "user", "content": "test"}]},
            "output": {"content": "response"},
        },
    }

    # 3 cuộc gọi đầu: thành công
    for _ in range(3):
        res = ew.evaluate_with_jev(span)
        assert res is not None
        assert res["score"] == 0.10
    assert http_calls == 3

    # Cuộc gọi thứ 4: rate limit chặn, fallback None mà không gọi HTTP thêm
    res4 = ew.evaluate_with_jev(span)
    assert res4 is None
    assert http_calls == 3


def test_unit_rate_limiters_are_independent(monkeypatch):
    """Kiem tra limiter cua eval_worker va budget_alert hoat dong rieng biet per process."""
    from src import budget_alert as ba

    ew.RATE_LIMITER.reset()
    ba.RATE_LIMITER.reset()

    # Dùng hết hạn mức của worker (3 lần gọi)
    assert ew.RATE_LIMITER.acquire() is True
    assert ew.RATE_LIMITER.acquire() is True
    assert ew.RATE_LIMITER.acquire() is True
    assert ew.RATE_LIMITER.acquire() is False

    # Budget alert limiter vẫn còn nguyên 3 lượt
    assert ba.RATE_LIMITER.acquire() is True
    assert ba.RATE_LIMITER.acquire() is True
    assert ba.RATE_LIMITER.acquire() is True
    assert ba.RATE_LIMITER.acquire() is False


def test_unit_evaluate_with_jev_skips_simulated_and_test(monkeypatch):
    """Direct evaluate_with_jev phai bo qua span simulated/test de giu tinh tat dinh."""
    monkeypatch.setattr(config, "OPENROUTER_API_KEY", "sk-or-test-mock-key")
    monkeypatch.setattr(config, "ENABLE_EXTERNAL_EVAL", True)
    ew.RATE_LIMITER.reset()

    http_calls = 0

    def fail_call(req, *args, **kwargs):
        nonlocal http_calls
        http_calls += 1
        raise AssertionError("HTTP khong duoc goi cho simulated/test span")

    monkeypatch.setattr(ew.urllib.request, "urlopen", fail_call)

    sim_span = {
        "_id": "sp_sim_0001",
        "trace_id": "tr_sim_0001",
        "span_kind": "LLM",
        "tags": ["simulated"],
        "io": {"input": {"messages": [{"role": "user", "content": "hi"}]}, "output": {"content": "ok"}},
    }
    test_span = {
        "_id": "sp_test_0001",
        "trace_id": "tr_test_0001",
        "span_kind": "LLM",
        "tags": ["test"],
        "io": {"input": {"messages": [{"role": "user", "content": "hi"}]}, "output": {"content": "ok"}},
    }
    assert ew.evaluate_with_jev(sim_span) is None
    assert ew.evaluate_with_jev(test_span) is None
    assert http_calls == 0


def test_unit_evaluate_with_jev_safe_error_logging(monkeypatch, capsys):
    """Kiem tra log loi an toan, khong lam lo secret hay prompt content."""
    secret_key = "sk-super-secret-key-987654321"
    monkeypatch.setattr(config, "OPENROUTER_API_KEY", secret_key)
    monkeypatch.setattr(config, "ENABLE_EXTERNAL_EVAL", True)
    ew.RATE_LIMITER.reset()

    def error_urlopen(req, *args, **kwargs):
        raise urllib.error.URLError("connection refused")

    monkeypatch.setattr(ew.urllib.request, "urlopen", error_urlopen)

    span = {
        "_id": "sp_safe_log_01",
        "span_kind": "LLM",
        "io": {
            "input": {"messages": [{"role": "user", "content": "secret_user_query_data"}]},
            "output": {"content": "secret_assistant_response_data"},
        },
    }

    res = ew.evaluate_with_jev(span)
    assert res is None

    captured = capsys.readouterr()
    assert secret_key not in captured.out
    assert secret_key not in captured.err
    assert "secret_user_query_data" not in captured.out
    assert "secret_assistant_response_data" not in captured.out
    assert "External evaluation API unavailable" in captured.out


def test_unit_eval_worker_limiter_20_threads_concurrency():
    """Kiem tra limiter eval_worker co lap duoi 20 threads dong thoi: dung 3 True, 17 False."""
    import threading

    limiter = ew.SlidingWindowRateLimiter(max_calls=3, window_seconds=60.0)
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


def test_unit_eval_worker_limiter_sliding_window_expiration(monkeypatch):
    """Kiem tra limiter eval_worker nhan lai quota sau khi het cua so 60 giay."""
    import time

    simulated_time = [1000.0]
    monkeypatch.setattr(time, "monotonic", lambda: simulated_time[0])
    limiter = ew.SlidingWindowRateLimiter(max_calls=3, window_seconds=60.0)

    # 3 lần đầu tại t=1000.0 thành công
    assert limiter.acquire() is True
    assert limiter.acquire() is True
    assert limiter.acquire() is True
    # Lần 4 tại t=1000.0 bị chặn
    assert limiter.acquire() is False

    # Tiến thêm 30s (t=1030.0) -> vẫn còn trong cửa sổ 60s, vẫn bị chặn
    simulated_time[0] = 1030.0
    assert limiter.acquire() is False

    # Tiến thêm 31s nữa (t=1061.0, tổng 61s > 60s) -> 3 timestamp cũ hết hạn, quota được phục hồi
    simulated_time[0] = 1061.0
    assert limiter.acquire() is True
    assert limiter.acquire() is True
    assert limiter.acquire() is True
    assert limiter.acquire() is False


@pytest.mark.parametrize("already_claimed", [True, False])
def test_stream_opens_before_scan_and_claims_overlapping_insert(monkeypatch, already_claimed):
    events = []
    doc = {"_id": "new", "trace_id": "batch-one", "evaluations": {"status": "pending"}}

    class Stream:
        alive = True

        def __enter__(self):
            events.append("watch")
            return self

        def __exit__(self, *args):
            pass

        def try_next(self):
            self.alive = False
            return {"fullDocument": doc}

    class Spans:
        def watch(self, pipeline, **kwargs):
            return Stream()

    class Database:
        spans = Spans()

    monkeypatch.setattr(ew, "DB", Database())
    monkeypatch.setattr(ew, "startup_cleanup", lambda db: 0)
    monkeypatch.setattr(ew, "poll_once", lambda *args, **kwargs: events.append("scan"))
    def claim(query):
        events.append(("claim", query))
        return None if already_claimed else {**doc, "evaluations": {"status": "processing"}}

    monkeypatch.setattr(ew, "_claim", claim)
    monkeypatch.setattr(ew, "process_span", lambda span, **kwargs: events.append(("process", span["evaluations"]["status"])))

    ew.run(batch="batch")
    expected = ["watch", "scan", ("claim", {"_id": "new"})]
    if not already_claimed:
        expected.append(("process", "processing"))
    assert events == expected


def test_failed_claim_does_not_stop_polling(monkeypatch):
    spans = iter([{"_id": "bad"}, {"_id": "good"}, None])
    seen = []
    monkeypatch.setattr(ew, "_claim", lambda query: next(spans))

    def process(span, *, seed):
        seen.append(span["_id"])
        if span["_id"] == "bad":
            raise ValueError("bad span")

    monkeypatch.setattr(ew, "process_span", process)
    assert ew.poll_once(seed=42) == 1
    assert seen == ["bad", "good"]


# ==============================================================================
# PHẦN 2: INTEGRATION TEST TRÊN MONGODB THẬT (WORKSPACE ws_test_p4b)
# ==============================================================================

@pytest.fixture(scope="session")
def mongo_client():
    """Ket noi MongoClient voi timeout ngan de skip test neu MongoDB khong kha dung."""
    client = MongoClient(config.MONGO_URI, serverSelectionTimeoutMS=2000)
    try:
        client.admin.command("ping")
    except (ServerSelectionTimeoutError, ConnectionFailure):
        pytest.skip("MongoDB khong the ket noi — bo qua test eval_worker tren DB that")
    return client


@pytest.fixture()
def fast_latency(monkeypatch):
    """Monkeypatch ham do tre mo phong de test chay tuc thi."""
    monkeypatch.setattr(ew, "_simulate_latency", lambda *a, **k: 0.0)


@pytest.fixture()
def clean_workspace(mongo_client, fast_latency):
    """Fixture khoi tao va don dep workspace test ws_test_p4b, bao toan ws_banking."""
    db = mongo_client[config.DB_NAME]

    # Ghi nhận trạng thái ban đầu của ws_banking để kiểm tra tính nguyên vẹn
    banking_traces_before = db.traces.count_documents({"workspace_id": "ws_banking"})
    banking_spans_before = db.spans.count_documents({"trace_id": {"$regex": "^tr_"}})

    def _cleanup():
        db.traces.delete_many({"workspace_id": TEST_WS})
        db.traces.delete_many({"_id": {"$regex": f"^{TEST_TRACE_PREFIX}"}})
        db.spans.delete_many({"_id": {"$regex": f"^{TEST_SPAN_PREFIX}"}})

    # Dọn dẹp trước khi chạy test
    _cleanup()

    yield db

    # Teardown: dọn dẹp và kiểm tra không để lại rác trên DB
    _cleanup()

    leftover_traces = db.traces.count_documents({"workspace_id": TEST_WS})
    leftover_spans = db.spans.count_documents({"_id": {"$regex": f"^{TEST_SPAN_PREFIX}"}})
    assert leftover_traces == 0, f"Rac ton dong: {leftover_traces} traces trong {TEST_WS}"
    assert leftover_spans == 0, f"Rac ton dong: {leftover_spans} spans trong {TEST_WS}"

    # Bảo toàn ws_banking không bị can thiệp
    banking_traces_after = db.traces.count_documents({"workspace_id": "ws_banking"})
    assert banking_traces_after == banking_traces_before, "ws_banking bi thay doi so luong trace!"


def _insert_test_trace(db, trace_id: str, *, has_hallucination: bool = False) -> dict[str, Any]:
    """Tao mot document trace hop le voi validator P1 cho workspace ws_test_p4b."""
    now = datetime.now(timezone.utc)
    doc = {
        "_id": trace_id,
        "workspace_id": TEST_WS,
        "project_id": "proj_test_p4b",
        "conversation_id": "conv_test_p4b",
        "session_id": "sess_test_p4b",
        "user_id": "user_p4b",
        "start_time": now,
        "end_time": now + timedelta(seconds=2),
        "duration_ms": 2000,
        "status": "success",
        "root_span_id": f"sp_{trace_id}_root",
        "total_tokens": {"input": 1200, "output": 400, "cache_read": 0, "cache_write": 0, "reasoning": 0},
        "total_cost_usd": 0.005,
        "has_error": False,
        "has_hallucination": has_hallucination,
        "tags": ["test", "p4b"],
        "created_at": now,
    }
    db.traces.insert_one(doc)
    return doc


def _insert_test_span(
    db,
    span_id: str,
    trace_id: str,
    *,
    is_hallucination: bool = False,
    status_code: str = "OK",
    eval_status: str = "pending",
    claimed_at: datetime | None = None,
) -> dict[str, Any]:
    """Tao mot document span hop le voi validator P1 cho test."""
    now = datetime.now(timezone.utc)
    eval_obj: dict[str, Any] = {"status": eval_status}
    if claimed_at is not None:
        eval_obj["claimed_at"] = claimed_at

    doc = {
        "_id": span_id,
        "trace_id": trace_id,
        "parent_span_id": None,
        "span_kind": "LLM",
        "operation_name": "chat",
        "start_time": now,
        "end_time": now + timedelta(milliseconds=800),
        "duration_ms": 800,
        "provider": "openai",
        "model_config": {"response_model": "gpt-4o"},
        "latency_metrics": {"ttft_ms": 200, "total_ms": 800},
        "usage": {"input_tokens": 800, "output_tokens": 200, "cache_read_tokens": 0, "cache_write_tokens": 0, "reasoning_tokens": 0},
        "cost_usd": 0.003,
        "io": {
            "input": {"messages": [{"role": "user", "content": "Analyze portfolio liquidity."}]},
            "output": {"content": "Liquidity analysis response."},
            "metadata": {"expected_hallucination": is_hallucination},
        },
        "evaluations": eval_obj,
        "status": {"code": status_code},
        "tags": ["test", "p4b"],
        "created_at": now,
    }
    db.spans.insert_one(doc)
    return doc


def test_db_live_hallucination_span_and_parent_trace(clean_workspace):
    """Live 1 trace hallucination: span completed + trace cha has_hallucination: True."""
    db = clean_workspace
    trace_id = f"{TEST_TRACE_PREFIX}hal_01"
    span_id = f"{TEST_SPAN_PREFIX}hal_span_01"

    _insert_test_trace(db, trace_id, has_hallucination=False)
    span_doc = _insert_test_span(db, span_id, trace_id, is_hallucination=True)

    # Xử lý span
    update_result = ew.process_span(span_doc, seed=42)

    # Kiểm tra kết quả trên span
    updated_span = db.spans.find_one({"_id": span_id})
    assert updated_span is not None
    assert updated_span["evaluations"]["status"] == "completed"
    assert updated_span["evaluations"]["hallucination"]["flag"] is True
    assert updated_span["evaluations"]["hallucination"]["score"] >= 0.5
    assert updated_span["evaluations"]["hallucination"]["model"] == config.NLI_MODEL_NAME
    assert updated_span["evaluations"]["hallucination"]["evaluator_type"] == "nli_classifier"

    # Kiểm tra trace cha được bật cờ has_hallucination = True
    parent_trace = db.traces.find_one({"_id": trace_id})
    assert parent_trace is not None
    assert parent_trace["has_hallucination"] is True


def test_db_live_normal_span_leaves_parent_trace_false(clean_workspace):
    """Live 1 trace normal: span completed + flag False + trace cha van False."""
    db = clean_workspace
    trace_id = f"{TEST_TRACE_PREFIX}norm_01"
    span_id = f"{TEST_SPAN_PREFIX}norm_span_01"

    _insert_test_trace(db, trace_id, has_hallucination=False)
    span_doc = _insert_test_span(db, span_id, trace_id, is_hallucination=False)

    ew.process_span(span_doc, seed=42)

    updated_span = db.spans.find_one({"_id": span_id})
    assert updated_span is not None
    assert updated_span["evaluations"]["status"] == "completed"
    assert updated_span["evaluations"]["hallucination"]["flag"] is False
    assert updated_span["evaluations"]["hallucination"]["score"] < 0.5

    parent_trace = db.traces.find_one({"_id": trace_id})
    assert parent_trace is not None
    assert parent_trace["has_hallucination"] is False


def test_db_startup_cleanup_resets_stuck_processing(clean_workspace):
    """startup_cleanup phai reset cac span processing qua 60s ve pending."""
    db = clean_workspace
    trace_id = f"{TEST_TRACE_PREFIX}cleanup_01"
    span_id = f"{TEST_SPAN_PREFIX}stuck_01"

    _insert_test_trace(db, trace_id)
    # Span bị kẹt processing cách đây 120 giây
    stuck_time = datetime.now(timezone.utc) - timedelta(seconds=120)
    _insert_test_span(db, span_id, trace_id, eval_status="processing", claimed_at=stuck_time)

    # Chạy startup cleanup
    reclaimed = ew.startup_cleanup(db, timeout_s=60)
    assert reclaimed >= 1

    updated_span = db.spans.find_one({"_id": span_id})
    assert updated_span is not None
    assert updated_span["evaluations"]["status"] == "pending"


def test_db_poll_once_batch_processing(clean_workspace):
    """poll_once quet va xu ly tat ca pending spans trong workspace test."""
    db = clean_workspace
    trace_hal_id = f"{TEST_TRACE_PREFIX}batch_hal"
    trace_norm_id = f"{TEST_TRACE_PREFIX}batch_norm"

    _insert_test_trace(db, trace_hal_id, has_hallucination=False)
    _insert_test_trace(db, trace_norm_id, has_hallucination=False)

    _insert_test_span(db, f"{TEST_SPAN_PREFIX}batch_01", trace_hal_id, is_hallucination=True)
    _insert_test_span(db, f"{TEST_SPAN_PREFIX}batch_02", trace_norm_id, is_hallucination=False)
    _insert_test_span(db, f"{TEST_SPAN_PREFIX}batch_03", trace_norm_id, is_hallucination=False)

    # Chạy poll_once lọc theo prefix của test
    processed_count = ew.poll_once(batch_filter=TEST_TRACE_PREFIX, seed=42)
    assert processed_count == 3

    # Kiểm tra cả 3 spans đều đã completed
    completed_spans = db.spans.count_documents({
        "_id": {"$regex": f"^{TEST_SPAN_PREFIX}"},
        "evaluations.status": "completed",
    })
    assert completed_spans == 3

    # Trace hallucination phải có flag True
    trace_hal = db.traces.find_one({"_id": trace_hal_id})
    assert trace_hal["has_hallucination"] is True

    # Trace normal phải giữ flag False
    trace_norm = db.traces.find_one({"_id": trace_norm_id})
    assert trace_norm["has_hallucination"] is False


def test_db_failed_span_recovers_after_claim_timeout(clean_workspace, monkeypatch):
    db = clean_workspace
    monkeypatch.setattr(ew, "DB", db)
    trace_id = f"{TEST_TRACE_PREFIX}retry"
    span_id = f"{TEST_SPAN_PREFIX}retry"
    _insert_test_trace(db, trace_id)
    _insert_test_span(db, span_id, trace_id)
    original = ew.process_span
    attempts = []

    def fail_once(span, *, seed):
        attempts.append(span["_id"])
        if len(attempts) == 1:
            raise ValueError("temporary failure")
        return original(span, seed=seed)

    monkeypatch.setattr(ew, "process_span", fail_once)
    assert ew.poll_once(TEST_TRACE_PREFIX) == 0
    assert ew.poll_once(TEST_TRACE_PREFIX) == 0
    assert len(attempts) == 1
    assert db.spans.find_one({"_id": span_id})["evaluations"]["status"] == "processing"
    db.spans.update_one({"_id": span_id}, {"$set": {
        "evaluations.claimed_at": datetime.now(timezone.utc) - timedelta(seconds=120),
    }})
    ew.startup_cleanup(db)
    assert ew.poll_once(TEST_TRACE_PREFIX) == 1
    assert db.spans.find_one({"_id": span_id})["evaluations"]["status"] == "completed"
    assert len(attempts) == 2


def test_db_claim_is_exclusive_and_stale_owner_cannot_complete(clean_workspace, monkeypatch):
    db = clean_workspace
    monkeypatch.setattr(ew, "DB", db)
    trace_id = f"{TEST_TRACE_PREFIX}claim"
    span_id = f"{TEST_SPAN_PREFIX}claim"
    _insert_test_trace(db, trace_id)
    _insert_test_span(db, span_id, trace_id)
    first = ew._claim({"_id": span_id})
    assert first is not None
    assert ew._claim({"_id": span_id}) is None
    db.spans.update_one({"_id": span_id}, {"$set": {
        "evaluations.claimed_at": datetime.now(timezone.utc) - timedelta(seconds=120),
    }})
    ew.startup_cleanup(db)
    second = ew._claim({"_id": span_id})
    assert second is not None
    ew.process_span(first, seed=42)
    assert db.spans.find_one({"_id": span_id})["evaluations"]["status"] == "processing"
    ew.process_span(second, seed=42)
    assert db.spans.find_one({"_id": span_id})["evaluations"]["status"] == "completed"
