"""Test P3: cost_engine cong thuc 4.1-4.4 tren MongoDB that + unit tinh khiet.

4 case bat buoc C1-C4 theo spec §5.5; C6-C11 kiem tich hop apply/recompute.
Workspace test rieng: ws_test_p3. Khong cham ws_banking.
"""

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone

import pytest
from pymongo import MongoClient
from pymongo.errors import ConnectionFailure, ServerSelectionTimeoutError

from src import config
from src import cost_engine

TEST_WS = "ws_test_p3"
TRACE_PFX = "tr_test_p3_"
SPAN_PFX = "sp_test_p3_"
PRICE_PFX = "price_test_p3_"
MODEL = "test-p3-model"

RATES_Q3 = {
    "uncached_input": 2.50,
    "cache_read_input": 1.25,
    "cache_write_input": 2.50,
    "standard_output": 10.00,
    "reasoning_output": 10.00,
}
RATES_Q2 = {
    "uncached_input": 3.00,
    "cache_read_input": 1.50,
    "cache_write_input": 3.75,
    "standard_output": 12.00,
    "reasoning_output": 12.00,
}


def _dt(y, m, d, hh=0, mm=0):
    return datetime(y, m, d, hh, mm, tzinfo=timezone.utc)


# --- Unit test thuần túy (không cần DB) ---


def test_c1_formula_q3():
    """C1: input 2100 / cache_read 1536 / output 420, gia Q3 -> 0.00753."""
    usage = {
        "input_tokens": 2100,
        "output_tokens": 420,
        "cache_read_tokens": 1536,
        "cache_write_tokens": 0,
        "reasoning_tokens": 0,
    }
    assert cost_engine.span_cost(usage, RATES_Q3) == pytest.approx(0.00753, abs=1e-5)


def test_c2_cache_read_exceeds_input_raises():
    """C2: cache_read > input -> ValueError."""
    with pytest.raises(ValueError, match="cache_read"):
        cost_engine.span_cost({"input_tokens": 1000, "output_tokens": 10, "cache_read_tokens": 1200}, RATES_Q3)


def test_c4_missing_optional_fields_default_zero():
    """C4: thieu optional -> coi nhu 0, khong loi."""
    usage = {"input_tokens": 1000, "output_tokens": 200}
    assert cost_engine.span_cost(usage, RATES_Q3) == pytest.approx(0.0045, abs=1e-9)


def test_c5_rounds_to_5_decimals():
    usage = {"input_tokens": 1, "output_tokens": 1}
    # (1*2.5 + 1*10)/1M = 0.0000125 -> 0.00001 (round half even -> 0.00001)
    assert cost_engine.span_cost(usage, RATES_Q3) == pytest.approx(0.00001, abs=1e-9)


# --- Fixture DB thật (bỏ qua nếu không có Mongo) ---


@pytest.fixture(scope="session")
def mongo_client():
    client = MongoClient(config.MONGO_URI, serverSelectionTimeoutMS=2000)
    try:
        client.admin.command("ping")
    except (ServerSelectionTimeoutError, ConnectionFailure):
        pytest.skip("MongoDB khong ket noi — bo qua test cost_engine tren DB that")
    return client


@pytest.fixture()
def clean_db(mongo_client):
    db = mongo_client[config.DB_NAME]

    def _cleanup():
        db.model_pricing.delete_many({"_id": {"$regex": f"^{PRICE_PFX}"}})
        db.budgets.delete_many({"workspace_id": TEST_WS})
        db.alerts.delete_many({"workspace_id": TEST_WS})
        db.traces.delete_many({"_id": {"$regex": f"^{TRACE_PFX}"}})
        db.spans.delete_many({"_id": {"$regex": f"^{SPAN_PFX}"}})

    _cleanup()
    db.model_pricing.insert_many(
        [
            {
                "_id": f"{PRICE_PFX}q2",
                "provider": "test",
                "model_pattern": "^test-p3-model$",
                "effective_from": _dt(2026, 7, 1),
                "effective_to": _dt(2026, 10, 1),
                "unit": "USD_PER_1M_TOKENS",
                "rates": dict(RATES_Q2),
            },
            {
                "_id": f"{PRICE_PFX}q3",
                "provider": "test",
                "model_pattern": "^test-p3-model$",
                "effective_from": _dt(2026, 10, 1),
                "effective_to": None,
                "unit": "USD_PER_1M_TOKENS",
                "rates": dict(RATES_Q3),
            },
        ]
    )
    db.budgets.insert_one(
        {
            "workspace_id": TEST_WS,
            "budget_limit_usd": 5.0,
            "current_spend_usd": 0.0,
            "cycle_start": None,
            "cycle_end": None,
            "alert_thresholds": [0.5, 0.8, 1.0],
            "triggered": [],
            "circuit_breaker_open": False,
        }
    )
    yield db
    _cleanup()


def _mk_trace_span(db, name, at, usage, model=MODEL):
    tid = f"{TRACE_PFX}{name}"
    sid = f"{SPAN_PFX}{name}"
    db.traces.insert_one(
        {
            "_id": tid,
            "workspace_id": TEST_WS,
            "start_time": at,
            "status": "success",
            "total_tokens": {"input": 0, "output": 0, "cache_read": 0, "cache_write": 0, "reasoning": 0},
            "total_cost_usd": 0.0,
        },
        bypass_document_validation=True,
    )
    db.spans.insert_one(
        {
            "_id": sid,
            "trace_id": tid,
            "span_kind": "LLM",
            "operation_name": "chat",
            "start_time": at,
            "status": {"code": "OK"},
            "model_config": {"request_model": model, "response_model": model},
            "usage": dict(usage),
            "cost_usd": None,
        },
        bypass_document_validation=True,
    )
    return tid, sid


def test_c3_dynamic_pricing_q2_gt_q3(clean_db):
    """C3: cung usage, at truoc/sau 2026-10-01 -> Q2 dat hon Q3."""
    usage = {"input_tokens": 2100, "output_tokens": 420, "cache_read_tokens": 1536}
    p_q2 = cost_engine.lookup_pricing(MODEL, _dt(2026, 9, 15))
    p_q3 = cost_engine.lookup_pricing(MODEL, _dt(2026, 10, 5))
    assert p_q2 is not None and p_q3 is not None
    assert p_q2["_id"] == f"{PRICE_PFX}q2"
    assert p_q3["_id"] == f"{PRICE_PFX}q3"
    c_q2 = cost_engine.span_cost(usage, p_q2["rates"])
    c_q3 = cost_engine.span_cost(usage, p_q3["rates"])
    assert c_q2 > c_q3
    assert c_q3 == pytest.approx(0.00753, abs=1e-5)


def test_c6_apply_span_updates_trace_and_budget(clean_db):
    db = clean_db
    at = _dt(2026, 10, 6, 8, 15)
    usage = {"input_tokens": 2100, "output_tokens": 420, "cache_read_tokens": 1536,
             "cache_write_tokens": 0, "reasoning_tokens": 0}
    tid, sid = _mk_trace_span(db, "apply", at, usage)
    cost = cost_engine.apply_span(sid)
    assert cost == pytest.approx(0.00753, abs=1e-5)
    assert db.spans.find_one({"_id": sid})["cost_usd"] == pytest.approx(0.00753, abs=1e-9)
    tr = db.traces.find_one({"_id": tid})
    assert tr["total_cost_usd"] == pytest.approx(0.00753, abs=1e-6)
    assert tr["total_tokens"] == {"input": 2100, "output": 420, "cache_read": 1536,
                                 "cache_write": 0, "reasoning": 0}
    budget = db.budgets.find_one({"workspace_id": TEST_WS})
    assert budget["current_spend_usd"] == pytest.approx(0.00753, abs=1e-9)


def test_c7_apply_idempotent_no_double_count(clean_db):
    db = clean_db
    tid, sid = _mk_trace_span(db, "idem", _dt(2026, 10, 6), {"input_tokens": 100, "output_tokens": 50})
    c1 = cost_engine.apply_span(sid)
    c2 = cost_engine.apply_span(sid)
    assert c1 == c2
    tr = db.traces.find_one({"_id": tid})
    assert tr["total_cost_usd"] == pytest.approx(c1, abs=1e-9)


def test_c8_recompute_trace_matches_sum(clean_db):
    db = clean_db
    at = _dt(2026, 10, 6)
    tid, s1 = _mk_trace_span(db, "re1", at, {"input_tokens": 1000, "output_tokens": 200})
    _, s2 = _mk_trace_span(db, "re2", at, {"input_tokens": 500, "output_tokens": 100})
    # Chuyển s2 về cùng trace để tổng 2 span
    db.spans.update_one({"_id": s2}, {"$set": {"trace_id": tid}})
    db.traces.delete_one({"_id": f"{TRACE_PFX}re2"})
    cost_engine.apply_span(s1)
    cost_engine.apply_span(s2)
    # Làm lệch có ý rồi recompute phải kéo về đúng tổng
    db.traces.update_one({"_id": tid}, {"$set": {"total_cost_usd": 999.0}})
    cost_engine.recompute_trace(tid)
    spans = list(db.spans.find({"trace_id": tid}))
    expect = round(sum(float(s["cost_usd"]) for s in spans), 5)
    assert db.traces.find_one({"_id": tid})["total_cost_usd"] == pytest.approx(expect, abs=1e-6)


def test_c9_span_without_usage_cost_zero(clean_db):
    db = clean_db
    at = _dt(2026, 10, 6)
    tid = f"{TRACE_PFX}nousage"
    sid = f"{SPAN_PFX}nousage"
    db.traces.insert_one({"_id": tid, "workspace_id": TEST_WS, "start_time": at,
                          "status": "success", "total_cost_usd": 0.0},
                         bypass_document_validation=True)
    db.spans.insert_one({"_id": sid, "trace_id": tid, "span_kind": "AGENT",
                         "operation_name": "invoke_agent", "start_time": at,
                         "status": {"code": "OK"}, "cost_usd": None},
                        bypass_document_validation=True)
    assert cost_engine.apply_span(sid) == 0.0
    assert db.traces.find_one({"_id": tid})["total_cost_usd"] == 0.0


def test_c10_unknown_model_remains_pending_and_can_be_repriced(clean_db):
    db = clean_db
    tid, sid = _mk_trace_span(db, "unk", _dt(2026, 10, 6),
                              {"input_tokens": 100, "output_tokens": 50}, model="no-such-model-xyz")
    with pytest.raises(ValueError, match="No pricing"):
        cost_engine.apply_span(sid)
    assert db.spans.find_one({"_id": sid})["cost_usd"] is None
    assert db.traces.find_one({"_id": tid})["total_cost_usd"] == 0
    assert db.budgets.find_one({"workspace_id": TEST_WS})["current_spend_usd"] == 0
    db.model_pricing.insert_one({
        "_id": f"{PRICE_PFX}late", "model_pattern": "^no-such-model-xyz$",
        "provider": "test", "effective_from": _dt(2026, 1, 1),
        "effective_to": None, "unit": "USD_PER_1M_TOKENS", "rates": RATES_Q3,
    })
    assert cost_engine.apply_span(sid) > 0


def test_c11_unknown_span_raises(clean_db):
    with pytest.raises(ValueError, match="khong ton tai"):
        cost_engine.apply_span(f"{SPAN_PFX}missing")


def test_c12_normalize_strips_channel_suffixes():
    assert cost_engine.normalize_model("muse-spark-1.3-contributor-free") == "muse-spark-1.3-contributor"
    assert cost_engine.normalize_model("ag/gemini-3.8-flash-high") == "ag/gemini-3.8-flash"
    assert cost_engine.normalize_model("deepseek/deepseek-v4.1-flash") == "deepseek/deepseek-v4.1-flash"
    assert cost_engine.normalize_model("gpt-4o-2024-08-06:batch") == "gpt-4o-2024-08-06"
    assert cost_engine.normalize_model("") == ""


def test_c13_lookup_falls_back_to_normalized_id(clean_db):
    """ID kenh router (hau to -free/-high) van tra dung bang gia goc."""
    db = clean_db
    db.model_pricing.insert_one({
        "_id": f"{PRICE_PFX}norm",
        "provider": "test",
        "model_pattern": "^musespark-test-9$",
        "effective_from": _dt(2026, 1, 1),
        "effective_to": None,
        "unit": "USD_PER_1M_TOKENS",
        "rates": dict(RATES_Q3),
    })
    db.model_pricing.insert_one({
        "_id": f"{PRICE_PFX}vendor",
        "provider": "test",
        "model_pattern": "^testvendor/musespark-test-10$",
        "effective_from": _dt(2026, 1, 1),
        "effective_to": None,
        "unit": "USD_PER_1M_TOKENS",
        "rates": dict(RATES_Q3),
    })
    try:
        hit = cost_engine.lookup_pricing("musespark-test-9-free", _dt(2026, 10, 20))
        assert hit is not None and hit["_id"] == f"{PRICE_PFX}norm"
        hit_bare = cost_engine.lookup_pricing("musespark-test-10-free", _dt(2026, 10, 20))
        assert hit_bare is not None and hit_bare["_id"] == f"{PRICE_PFX}vendor"
    finally:
        db.model_pricing.delete_many({"_id": {"$in": [f"{PRICE_PFX}norm", f"{PRICE_PFX}vendor"]}})


def test_c14_apply_stamps_pricing_id(clean_db):
    """apply_span dong dau pricing_id de dashboard doi chieu 'tinh dung gia'."""
    db = clean_db
    tid, sid = _mk_trace_span(db, "priceid", _dt(2026, 10, 6), {"input_tokens": 100, "output_tokens": 50})
    cost_engine.apply_span(sid)
    doc = db.spans.find_one({"_id": sid})
    assert doc["pricing_id"] == f"{PRICE_PFX}q3"


def test_concurrent_apply_is_exactly_once(clean_db):
    db = clean_db
    tid, sid = _mk_trace_span(db, "concurrent", _dt(2026, 10, 6),
                             {"input_tokens": 1000000, "output_tokens": 0})
    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(cost_engine.apply_span, [sid] * 16))
    assert results == [2.5] * 16
    assert db.traces.find_one({"_id": tid})["total_cost_usd"] == 2.5
    assert db.traces.find_one({"_id": tid})["total_tokens"]["input"] == 1000000
    assert db.budgets.find_one({"workspace_id": TEST_WS})["current_spend_usd"] == 2.5
    assert db.alerts.count_documents({"workspace_id": TEST_WS, "level": "WARN_50"}) == 1


def test_interrupted_transaction_rolls_back_and_retries(clean_db, monkeypatch):
    from src import budget_alert

    db = clean_db
    tid, sid = _mk_trace_span(db, "interrupted", _dt(2026, 10, 6),
                             {"input_tokens": 1000000, "output_tokens": 0})
    original = budget_alert.charge

    def interrupt(*args, **kwargs):
        original(*args, **kwargs)
        raise RuntimeError("interrupted")

    monkeypatch.setattr(budget_alert, "charge", interrupt)
    with pytest.raises(RuntimeError, match="interrupted"):
        cost_engine.apply_span(sid)
    assert db.spans.find_one({"_id": sid})["cost_usd"] is None
    assert db.traces.find_one({"_id": tid})["total_cost_usd"] == 0
    assert db.budgets.find_one({"workspace_id": TEST_WS})["current_spend_usd"] == 0
    assert db.alerts.count_documents({"workspace_id": TEST_WS}) == 0
    monkeypatch.setattr(budget_alert, "charge", original)
    assert cost_engine.apply_span(sid) == 2.5
    assert db.traces.find_one({"_id": tid})["total_cost_usd"] == 2.5
    assert db.budgets.find_one({"workspace_id": TEST_WS})["current_spend_usd"] == 2.5
    assert db.alerts.count_documents({"workspace_id": TEST_WS, "level": "WARN_50"}) == 1


def test_missing_budget_keeps_span_pending(clean_db):
    db = clean_db
    tid, sid = _mk_trace_span(db, "missingbudget", _dt(2026, 10, 6),
                             {"input_tokens": 1000, "output_tokens": 0})
    budget = db.budgets.find_one_and_delete({"workspace_id": TEST_WS})
    with pytest.raises(ValueError, match="Unknown workspace"):
        cost_engine.apply_span(sid)
    assert db.spans.find_one({"_id": sid})["cost_usd"] is None
    assert db.traces.find_one({"_id": tid})["total_cost_usd"] == 0
    db.budgets.insert_one(budget)
    assert cost_engine.apply_span(sid) > 0
    assert db.traces.find_one({"_id": tid})["total_cost_usd"] > 0


def test_concurrent_different_spans_share_trace_and_budget(clean_db):
    db = clean_db
    tid, first = _mk_trace_span(db, "parallel1", _dt(2026, 10, 6),
                                {"input_tokens": 100000, "output_tokens": 0})
    other_tid, second = _mk_trace_span(db, "parallel2", _dt(2026, 10, 6),
                                       {"input_tokens": 100000, "output_tokens": 0})
    db.spans.update_one({"_id": second}, {"$set": {"trace_id": tid}})
    db.traces.delete_one({"_id": other_tid})
    with ThreadPoolExecutor(max_workers=2) as pool:
        assert list(pool.map(cost_engine.apply_span, [first, second])) == [0.25, 0.25]
    trace = db.traces.find_one({"_id": tid})
    assert trace["total_cost_usd"] == 0.5
    assert trace["total_tokens"]["input"] == 200000
    assert db.budgets.find_one({"workspace_id": TEST_WS})["current_spend_usd"] == 0.5


def test_process_trace_skips_unpriced_spans_and_evaluates_breaker_once(clean_db, monkeypatch):
    """process_trace giu cost_usd=None cho span thieu gia va chi goi breaker_reason 1 lan."""
    from src import budget_alert

    db = clean_db
    at = _dt(2026, 10, 6)
    tid, s_priced = _mk_trace_span(db, "pt_priced", at, {"input_tokens": 1000, "output_tokens": 200})
    other_tid, s_unpriced = _mk_trace_span(
        db, "pt_unpriced", at, {"input_tokens": 500, "output_tokens": 100}, model="unpriced-router-model"
    )
    db.spans.update_one({"_id": s_unpriced}, {"$set": {"trace_id": tid}})
    db.traces.delete_one({"_id": other_tid})

    breaker_calls: list[str] = []
    orig_breaker = budget_alert.breaker_reason

    def counting_breaker(trace_id: str):
        breaker_calls.append(trace_id)
        return orig_breaker(trace_id)

    monkeypatch.setattr(budget_alert, "breaker_reason", counting_breaker)
    res = cost_engine.process_trace(tid)
    assert res["spans"] == 2
    assert res["total_cost_usd"] == pytest.approx(0.0045, abs=1e-6)
    assert db.spans.find_one({"_id": s_priced})["cost_usd"] == pytest.approx(0.0045, abs=1e-6)
    assert db.spans.find_one({"_id": s_unpriced})["cost_usd"] is None
    assert breaker_calls == [tid]

    # Gọi lại process_trace khi span đã tính phí không nhân đôi spend
    cost_engine.process_trace(tid)
    assert db.budgets.find_one({"workspace_id": TEST_WS})["current_spend_usd"] == pytest.approx(0.0045, abs=1e-6)
