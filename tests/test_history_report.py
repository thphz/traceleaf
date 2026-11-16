"""Contract tests for the materialized history report on isolated databases."""

from datetime import date, datetime, timedelta, timezone
from threading import Event, Thread
from uuid import uuid4

import pytest
from pymongo import MongoClient
from pymongo.errors import ConnectionFailure, OperationFailure, PyMongoError, ServerSelectionTimeoutError

pytest.importorskip("flask")
from src import config, dashboard as dash, history_report as history


UTC = timezone.utc
HEADERS = {"X-TraceLeaf-Request": "1"}
COUNTERS = (
    "span_count", "llm_calls", "priced_span_count", "unpriced_span_count",
    "cost_usd", "input_tokens", "output_tokens", "cache_read_tokens",
    "cache_write_tokens", "reasoning_tokens", "evaluated_span_count", "flagged_span_count",
)


def seed_history_fixture(db):
    """Insert the canonical five spans, including an orphan and an offset timestamp."""
    t1 = datetime(2026, 9, 30, 23, 59, 59, tzinfo=UTC)
    t2 = datetime(2026, 10, 1, tzinfo=UTC)
    db.traces.insert_many([
        {"_id": "tr_history_a", "workspace_id": "ws_history_a", "start_time": t1,
         "status": "success", "total_cost_usd": 0.00953},
        {"_id": "tr_history_b", "workspace_id": "ws_history_b",
         "start_time": datetime(2026, 9, 30, 20, tzinfo=timezone(timedelta(hours=-7))),
         "status": "success", "total_cost_usd": 0.01},
    ])

    def span(sid, trace, kind, operation, started, cost, **fields):
        return {"_id": sid, "trace_id": trace, "span_kind": kind,
                "operation_name": operation, "start_time": started,
                "status": {"code": "OK"}, "cost_usd": cost, **fields}

    def usage(input_tokens, output_tokens, cache_read_tokens):
        return {"input_tokens": input_tokens, "output_tokens": output_tokens,
                "cache_read_tokens": cache_read_tokens, "cache_write_tokens": 0,
                "reasoning_tokens": 0}

    def evaluation(kind, model, flag):
        return {"status": "completed", "hallucination": {
            "evaluator_type": kind, "model": model, "flag": flag}}

    db.spans.insert_many([
        span("s1", "tr_history_a", "LLM", "chat", t1, 0.00753,
             provider="openai", model_config={"request_model": "model-a", "response_model": "model-a"},
             usage=usage(2100, 420, 1536), evaluations=evaluation("nli_classifier", "mock-nli-v1", False)),
        span("s2", "tr_history_a", "LLM", "chat", t2, None,
             provider="openai", model_config={"request_model": "model-a"},
             usage=usage(900, 100, 0), evaluations={"status": "pending"}),
        span("s3", "tr_history_a", "TOOL", "execute_tool", t2 + timedelta(seconds=1), 0.002,
             evaluations=evaluation("custom", "mock-tool", True)),
        span("s4", "tr_history_b", "LLM", "chat",
             datetime(2026, 9, 30, 20, tzinfo=timezone(timedelta(hours=-7))), 0.01,
             provider="openrouter", model_config={"response_model": "model-b"},
             usage=usage(1000, 200, 500), evaluations=evaluation("typesafe", "jev", True)),
        span("s5", "tr_history_missing", "AGENT", "invoke_agent", t2 + timedelta(hours=4), 0),
    ])


@pytest.fixture
def db():
    client = MongoClient(config.MONGO_URI, serverSelectionTimeoutMS=2000)
    try:
        try:
            client.admin.command("ping")
        except (ServerSelectionTimeoutError, ConnectionFailure):
            pytest.skip("MongoDB khong ket noi — bo qua test history tren DB that")
        name = "traceleaf_history_test_" + uuid4().hex
        assert name.startswith("traceleaf_history_test_") and name != config.DB_NAME
        try:
            yield client[name]
        finally:
            assert name.startswith("traceleaf_history_test_") and name != config.DB_NAME
            client.drop_database(name)
    finally:
        client.close()


@pytest.fixture
def client(monkeypatch):
    dash.app.config["TESTING"] = True
    with dash.app.test_client() as c:
        c.environ_base["HTTP_X_TRACELEAF_REQUEST"] = "1"
        yield c


@pytest.fixture
def api(client, db, monkeypatch):
    monkeypatch.setattr(dash, "DB", db)
    return client


def get_report(client, **query):
    response = client.get("/api/history", query_string=query)
    assert response.status_code == 200
    return response.get_json()


def refresh(client):
    response = client.post("/api/history/refresh", json={})
    assert response.status_code == 200
    assert response.get_json()["ok"] is True
    return response.get_json()


def documents(collection):
    return sorted(collection.find({}), key=lambda doc: repr(doc["_id"]))


def business_buckets(db):
    return sorted(db.history_daily.find({"doc_type": "bucket"}), key=lambda doc: repr(doc["_id"]))


def assert_zero(summary):
    assert all(summary[key] == 0 for key in COUNTERS)
    assert summary["cache_hit_ratio"] is None


def without_timestamp(report):
    return {key: value for key, value in report.items() if key != "refreshed_at"}


def test_full_report_filters_and_source_immutability(api, db):
    seed_history_fixture(db)
    before = (documents(db.traces), documents(db.spans))
    refresh(api)
    assert (documents(db.traces), documents(db.spans)) == before
    report = get_report(api)
    assert report["status"] == "ready" and report["scope"] == "all_spans"
    assert report["timezone"] == "UTC" and report["refreshed_at"].endswith("Z")
    assert report["available_range"] == {"from": "2026-09-30", "to": "2026-10-01"}
    assert report["filters"] == {"from": "2026-09-30", "to": "2026-10-01", "workspace": None,
                                 "kind": None, "provider": None, "model": None}
    assert report["options"] == {"workspaces": ["ws_history_a", "ws_history_b"],
                                  "kinds": ["AGENT", "LLM", "TOOL"],
                                  "providers": ["openai", "openrouter"], "models": ["model-a", "model-b"]}
    s = report["summary"]
    assert (s["span_count"], s["llm_calls"], s["priced_span_count"], s["unpriced_span_count"]) == (5, 3, 4, 1)
    assert s["cost_usd"] == pytest.approx(0.01953, abs=1e-7)
    assert (s["input_tokens"], s["output_tokens"], s["cache_read_tokens"]) == (4000, 720, 2036)
    assert (s["cache_write_tokens"], s["reasoning_tokens"], s["evaluated_span_count"], s["flagged_span_count"]) == (0, 0, 3, 2)
    assert s["cache_hit_ratio"] == pytest.approx(0.509)
    assert [row["day"] for row in report["daily"]] == ["2026-09-30", "2026-10-01"]
    assert [row["span_count"] for row in report["daily"]] == [1, 4]
    assert [(q["evaluator_type"], q["evaluator_model"], q["evaluated_span_count"],
             q["flagged_span_count"], q["flagged_ratio"]) for q in report["quality"]] == [
                 ("custom", "mock-tool", 1, 1, 1), ("nli_classifier", "mock-nli-v1", 1, 0, 0),
                 ("typesafe", "jev", 1, 1, 1)]
    assert all("score" not in q for q in report["quality"])
    orphan = next(row for row in report["breakdown"] if row["span_kind"] == "AGENT")
    assert orphan["workspace_id"] is None and orphan["priced_span_count"] == 1
    tool = next(row for row in report["breakdown"] if row["span_kind"] == "TOOL")
    assert tool["cost_usd"] == pytest.approx(0.002) and tool["provider"] is None

    first = get_report(api, **{"from": "2026-09-30", "to": "2026-09-30"})
    second = get_report(api, **{"from": "2026-10-01", "to": "2026-10-01"})
    assert first["summary"]["span_count"] == 1 and first["summary"]["cost_usd"] == pytest.approx(0.00753)
    assert second["summary"]["span_count"] == 4 and second["summary"]["cost_usd"] == pytest.approx(0.012)
    assert first["available_range"] == report["available_range"]
    ws = get_report(api, workspace="ws_history_a")
    assert ws["summary"]["span_count"] == 3 and ws["summary"]["cost_usd"] == pytest.approx(0.00953)
    tool = get_report(api, kind="TOOL")
    assert tool["summary"]["span_count"] == 1 and tool["summary"]["cost_usd"] == pytest.approx(0.002)
    assert tool["summary"]["cache_hit_ratio"] is None
    for query in ({"provider": "openrouter"}, {"model": "model-b"}, {"provider": "openrouter", "model": "model-b"}):
        assert get_report(api, **query)["summary"]["span_count"] == 1
    empty = get_report(api, **{"from": "2026-01-01", "to": "2026-01-02"})
    assert empty["status"] == "ready" and empty["available_range"] == report["available_range"]
    assert_zero(empty["summary"])
    assert empty["daily"] == empty["breakdown"] == empty["quality"] == []
    assert_zero(get_report(api, workspace='{"$ne":null}')["summary"])


def test_repeated_refresh_is_idempotent_and_late_updates_require_refresh(api, db):
    seed_history_fixture(db)
    refresh(api)
    buckets = business_buckets(db)
    original = get_report(api)
    refresh(api)
    assert business_buckets(db) == buckets
    assert without_timestamp(get_report(api)) == without_timestamp(original)
    db.spans.update_one({"_id": "s2"}, {"$set": {"cost_usd": 0.003, "evaluations": {
        "status": "completed", "hallucination": {"evaluator_type": "nli_classifier", "model": "mock-nli-v1", "flag": True}}}})
    assert without_timestamp(get_report(api)) == without_timestamp(original)
    refresh(api)
    updated = get_report(api)
    assert updated["summary"]["cost_usd"] == pytest.approx(0.02253, abs=1e-7)
    assert updated["summary"]["unpriced_span_count"] == 0
    nli = next(q for q in updated["quality"] if q["evaluator_type"] == "nli_classifier")
    assert (nli["evaluated_span_count"], nli["flagged_span_count"], nli["flagged_ratio"]) == (2, 1, 0.5)


def test_removed_source_and_empty_source_are_republished(api, db):
    seed_history_fixture(db)
    refresh(api)
    db.spans.delete_one({"_id": "s1"})
    refresh(api)
    report = get_report(api)
    assert report["summary"]["cost_usd"] == pytest.approx(0.012)
    assert [d["day"] for d in report["daily"]] == ["2026-10-01"]
    db.spans.delete_many({})
    db.traces.delete_many({})
    refresh(api)
    report = get_report(api)
    assert report["status"] == "ready" and report["refreshed_at"]
    assert report["available_range"] is None
    assert report["daily"] == report["breakdown"] == report["quality"] == []
    assert_zero(report["summary"])


def test_never_refreshed_and_no_source_collection(api, db):
    report = get_report(api)
    assert report["status"] == "never_refreshed" and report["refreshed_at"] is None
    assert report["available_range"] is None
    assert report["options"] == {"workspaces": [], "kinds": [], "providers": [], "models": []}
    assert report["daily"] == report["breakdown"] == report["quality"] == []
    assert_zero(report["summary"])
    assert "history_daily" not in db.list_collection_names()
    refresh(api)
    report = get_report(api)
    assert report["status"] == "ready" and report["refreshed_at"]
    assert_zero(report["summary"])
    assert "spans" not in db.list_collection_names()


def test_out_validation_failure_preserves_previous_snapshot(db, monkeypatch):
    seed_history_fixture(db)
    history.rebuild_history(db)
    before = documents(db.history_daily)
    build = history.build_bucket_pipeline
    monkeypatch.setattr(history, "build_bucket_pipeline", lambda: build() + [{"$set": {"span_count": -1}}])
    with pytest.raises(OperationFailure) as exc:
        history.rebuild_history(db)
    assert exc.value.code == 121
    assert documents(db.history_daily) == before


def test_foreign_collection_is_never_overwritten(api, db):
    db.create_collection("history_daily", validator={"$jsonSchema": {"bsonType": "object"}},
                         validationLevel="strict", validationAction="error")
    db.history_daily.insert_one({"_id": "foreign", "value": 42})
    before = documents(db.history_daily)
    for response in (api.get("/api/history"), api.post("/api/history/refresh", json={})):
        assert response.status_code == 409
        assert response.get_json() == {"error": "history_schema_conflict", "message": "Collection history_daily không khớp định dạng báo cáo."}
    assert documents(db.history_daily) == before


@pytest.mark.parametrize("query", [
    {"from": "2026-09-30"}, {"to": "2026-10-01"},
    {"from": "2026-9-30", "to": "2026-10-01"},
    {"from": "2026-02-30", "to": "2026-03-01"},
    {"from": "2026-10-01", "to": "2026-09-30"},
    {"from": "9999-12-31", "to": "9999-12-31"}, {"kind": "INVALID"},
])
def test_invalid_filters_rejected_without_database(client, query):
    response = client.get("/api/history", query_string=query)
    assert response.status_code == 400
    assert response.get_json() == {"error": "invalid_history_filters", "message": "Bộ lọc lịch sử không hợp lệ."}


@pytest.mark.parametrize("body", [{"from": "2026-09-30"}, {"workspace": "x"}, {"collection": "other"}])
def test_nonempty_refresh_body_rejected_without_database(client, body):
    response = client.post("/api/history/refresh", json=body)
    assert response.status_code == 400
    assert response.get_json() == {"error": "invalid_history_refresh_body", "message": "Làm mới toàn bộ báo cáo yêu cầu JSON rỗng {}."}


def test_missing_or_incompatible_metadata_is_not_a_ready_report(api, db):
    seed_history_fixture(db)
    refresh(api)
    db.history_daily.delete_one({"_id": "metadata"})
    report = get_report(api)
    assert report["status"] == "never_refreshed"
    assert report["available_range"] is None and report["refreshed_at"] is None
    assert report["daily"] == report["breakdown"] == report["quality"] == []
    assert_zero(report["summary"])
    db.history_daily.insert_one(
        {"_id": "metadata", "doc_type": "metadata", "format_version": 99,
         "scope": "all_spans", "refreshed_at": datetime.now(UTC)},
        bypass_document_validation=True,
    )
    response = api.get("/api/history")
    assert response.status_code == 409
    assert response.get_json()["error"] == "history_schema_conflict"


def test_missing_dimensions_and_invalid_cost_and_flag(api, db):
    seed_history_fixture(db)
    db.traces.update_one({"_id": "tr_history_b"}, {"$set": {"workspace_id": ""}})
    db.spans.update_one({"_id": "s4"}, {"$set": {
        "provider": "", "model_config.response_model": "", "model_config.request_model": "fallback",
        "cost_usd": "not-a-number", "evaluations.hallucination.flag": "true",
    }})
    refresh(api)
    report = get_report(api)
    summary = report["summary"]
    assert (summary["priced_span_count"], summary["unpriced_span_count"]) == (3, 2)
    assert summary["cost_usd"] == pytest.approx(0.00953)
    assert (summary["evaluated_span_count"], summary["flagged_span_count"]) == (2, 1)
    row = next(item for item in report["breakdown"] if item["model"] == "fallback")
    assert row["provider"] is None and row["workspace_id"] is None
    assert "fallback" in report["options"]["models"] and "" not in report["options"]["workspaces"]
    assert all(item["evaluator_type"] != "typesafe" for item in report["quality"])


def test_refresh_security_and_json_guards_without_database(client):
    assert client.post("/api/history/refresh", json={}, headers={"X-TraceLeaf-Request": ""}).status_code == 403
    assert client.post("/api/history/refresh", data="{}", content_type="text/plain").status_code == 415
    assert client.post("/api/history/refresh", json={}, headers={"Host": "evil.example"}).status_code == 403
    assert client.post("/api/history/refresh", json={}, headers={"Origin": "http://evil.example"}).status_code == 403
    assert client.post("/api/history/refresh", data="{", content_type="application/json").status_code == 400
    assert client.post("/api/history/refresh", json=[]).status_code == 400
    assert client.post("/api/history/refresh", data='{"x":"' + 'a' * (1024 * 1024) + '"}',
                       content_type="application/json").status_code == 413


def test_pymongo_errors_are_safe_and_lock_is_released(client, monkeypatch):
    def fail(*args, **kwargs):
        raise PyMongoError("secret mongodb://example/private")
    monkeypatch.setattr(history, "read_history", fail)
    monkeypatch.setattr(history, "rebuild_history", fail)
    response = client.get("/api/history")
    assert response.status_code == 503
    assert response.get_json() == {"error": "history_read_failed", "message": "Không thể đọc báo cáo."}
    response = client.post("/api/history/refresh", json={})
    assert response.status_code == 503
    assert response.get_json() == {"error": "history_refresh_failed", "message": "Không thể hoàn tất làm mới báo cáo."}
    monkeypatch.setattr(history, "rebuild_history", lambda db: {"ok": True, "refreshed_at": "2026-01-01T00:00:00Z", "duration_ms": 0})
    assert client.post("/api/history/refresh", json={}).status_code == 200


def test_single_flight_allows_reads_of_previous_report(api, db, monkeypatch):
    seed_history_fixture(db)
    refresh(api)
    previous = get_report(api)
    entered, release = Event(), Event()
    result = []

    def hold(database):
        entered.set()
        if not release.wait(10):
            raise RuntimeError("refresh test timed out")
        return {"ok": True, "refreshed_at": "2026-01-01T00:00:00Z", "duration_ms": 0}

    monkeypatch.setattr(history, "rebuild_history", hold)

    def first_request():
        with dash.app.test_client() as other:
            result.append(other.post("/api/history/refresh", json={}, headers=HEADERS).status_code)

    thread = Thread(target=first_request)
    thread.start()
    try:
        assert entered.wait(10)
        response = api.post("/api/history/refresh", json={})
        assert response.status_code == 409
        assert response.get_json() == {"error": "history_refresh_in_progress", "message": "Báo cáo đang được làm mới."}
        assert get_report(api) == previous
    finally:
        release.set()
        thread.join(timeout=10)
    assert not thread.is_alive() and result == [200]
