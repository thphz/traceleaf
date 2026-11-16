"""Test P7: dashboard API doc + ghi han che (Flask test_client + MongoDB that)."""

import pytest

flask = pytest.importorskip("flask")
from pymongo import MongoClient
from pymongo.errors import ConnectionFailure, ServerSelectionTimeoutError

from src import config
from src import dashboard as dash

TEST_WS = "ws_test_dash"


@pytest.fixture(scope="session")
def mongo_client():
    client = MongoClient(config.MONGO_URI, serverSelectionTimeoutMS=2000)
    try:
        client.admin.command("ping")
    except (ServerSelectionTimeoutError, ConnectionFailure):
        pytest.skip("MongoDB khong ket noi — bo qua test dashboard tren DB that")
    return client


@pytest.fixture()
def client(mongo_client):
    dash.app.config["TESTING"] = True
    with dash.app.test_client() as c:
        c.environ_base["HTTP_X_TRACELEAF_REQUEST"] = "1"
        yield c
    db = mongo_client[config.DB_NAME]
    db.traces.delete_many({"workspace_id": TEST_WS})
    db.spans.delete_many({"trace_id": {"$regex": "^tr_test_dash_"}})


def test_index_page(client):
    r = client.get("/")
    assert r.status_code == 200
    assert "TraceLeaf" in r.get_data(as_text=True)


def test_review_validation_no_db(client):
    """400 khi thieu field — khong cham DB."""
    assert client.post("/api/review", json={}).status_code == 400
    assert client.post("/api/review", json={"span_id": "x", "verdict": "maybe"}).status_code == 400


def test_review_unknown_span_404(client):
    r = client.post("/api/review", json={"span_id": "sp_test_dash_missing", "verdict": "confirmed"})
    assert r.status_code == 404


def test_breaker_unknown_workspace_404(client):
    r = client.post("/api/breaker/reset", json={"workspace": "ws_test_dash_missing"})
    assert r.status_code == 404


def test_overview_shape(client):
    r = client.get("/api/overview")
    assert r.status_code == 200
    d = r.get_json()
    assert set(d["budget"]) >= {"limit_usd", "spend_usd", "triggered", "breaker_open"}
    assert set(d["counts"]) >= {"traces", "spans", "pending", "completed"}


def test_review_roundtrip(client, mongo_client):
    """Ghi review that tren ws_test_dash roi don sach."""
    from datetime import datetime, timezone
    now = datetime.now(timezone.utc)
    db = mongo_client[config.DB_NAME]
    db.traces.insert_one({"_id": "tr_test_dash_01", "workspace_id": TEST_WS,
                          "start_time": now, "status": "success",
                          "total_cost_usd": 0.0}, bypass_document_validation=True)
    db.spans.insert_one({"_id": "sp_test_dash_01", "trace_id": "tr_test_dash_01",
                         "span_kind": "LLM", "operation_name": "chat",
                         "start_time": now,
                         "status": {"code": "OK"}, "evaluations": {"status": "completed"}},
                        bypass_document_validation=True)
    r = client.post("/api/review", json={"span_id": "sp_test_dash_01", "verdict": "dismissed", "note": "fp"})
    assert r.status_code == 200
    doc = db.spans.find_one({"_id": "sp_test_dash_01"})
    assert doc["evaluations"]["reviewed"]["verdict"] == "dismissed"


def test_traces_filter(client):
    r = client.get("/api/traces?workspace=ws_banking&limit=5")
    assert r.status_code == 200
    assert isinstance(r.get_json(), list)


def test_pricing_lists_seven(client):
    d = client.get("/api/pricing").get_json()
    assert len(d) == 7
    assert {p["provider"] for p in d} >= {"openai", "zai", "openrouter"}


def test_oc_status_shape(client):
    d = client.get("/api/oc/status").get_json()
    assert "reachable" in d


def test_oc_ingest_validation(client):
    assert client.post("/api/oc/ingest", json={}).status_code == 400


def test_oc_ingest_unreachable_502(client, monkeypatch):
    monkeypatch.setenv("OPENCODE_BASE_URL", "http://127.0.0.1:9")
    r = client.post("/api/oc/ingest", json={"session_id": "ses_missing"})
    assert r.status_code == 502


def test_oc_watched_lists_tracked(client, mongo_client):
    db = mongo_client[config.DB_NAME]
    db["tracked"].insert_one({"_id": "ses_test_watch_01", "trace_id": "tr_x", "updated": 1})
    try:
        d = client.get("/api/oc/watched").get_json()
        assert d["auto"] is True
        assert any(t["_id"] == "ses_test_watch_01" for t in d["tracked"])
    finally:
        db["tracked"].delete_many({"_id": "ses_test_watch_01"})


def test_oc_auto_once_reingests_on_newer_updated(client, mongo_client, monkeypatch):
    """Watch server-side: updated moi hon -> ingest lai, khong thi thoi."""
    from datetime import datetime, timezone
    db = mongo_client[config.DB_NAME]
    calls = []

    def fake_list(base):
        return [{"id": "ses_test_watch_02", "time": {"updated": 200}}]

    def fake_ingest(sid):
        calls.append(sid)
        return {"trace_id": "tr_test_watch_02"}

    monkeypatch.setattr(dash.oc_collector, "_list_sessions", fake_list)
    monkeypatch.setattr(dash, "_ingest_session", fake_ingest)
    db["tracked"].insert_one({"_id": "ses_test_watch_02", "trace_id": "tr_test_watch_02",
                              "updated": 100, "at": datetime.now(timezone.utc)})
    try:
        out = dash.oc_auto_once()
        assert out["ingested"] == ["ses_test_watch_02"]
        assert db["tracked"].find_one({"_id": "ses_test_watch_02"})["updated"] == 200
        out2 = dash.oc_auto_once()
        assert out2["ingested"] == [] and calls == ["ses_test_watch_02"]
    finally:
        db["tracked"].delete_many({"_id": "ses_test_watch_02"})


def test_db_stats_endpoint(client):
    """Kiem tra /api/db/stats tra ve thong so WiredTiger va index sizes."""
    r = client.get("/api/db/stats")
    assert r.status_code == 200
    d = r.get_json()
    assert "database" in d
    assert "spans" in d
    assert "traces" in d
    assert "compression_ratio" in d["database"]
    assert "index_sizes" in d["spans"]


def test_db_explain_endpoint(client):
    """Kiem tra /api/db/explain so sanh IXSCAN vs COLLSCAN."""
    r = client.post("/api/db/explain", json={"query_type": "hallucination"})
    assert r.status_code == 200
    d = r.get_json()
    assert d["ok"] is True
    assert "indexed" in d
    assert "unindexed" in d
    assert "improvement" in d


def test_db_validate_test_endpoint(client, mongo_client):
    """Kiem tra /api/db/validate-test bat dung loi $jsonSchema strict 121 khi vi pham."""
    # 1. Tài liệu không hợp lệ: thiếu trường bắt buộc operation_name
    invalid_doc = {
        "trace_id": "tr_test_val_01",
        "span_kind": "LLM",
        "start_time": "2026-10-15T00:00:00Z",
        "status": {"code": "OK"},
    }
    r_bad = client.post("/api/db/validate-test", json={"document": invalid_doc})
    assert r_bad.status_code == 422
    d_bad = r_bad.get_json()
    assert d_bad["valid"] is False
    assert d_bad["error_code"] == 121

    # 2. Tài liệu hợp lệ
    valid_doc = {
        "trace_id": "tr_test_val_02",
        "span_kind": "LLM",
        "operation_name": "chat",
        "start_time": "2026-10-15T00:00:00Z",
        "status": {"code": "OK"},
    }
    with mongo_client[config.DB_NAME].spans.watch(
        [{"$match": {"fullDocument.trace_id": "tr_test_val_02"}}],
        max_await_time_ms=200,
    ) as stream:
        r_ok = client.post("/api/db/validate-test", json={"document": valid_doc})
        assert r_ok.status_code == 200
        assert r_ok.get_json()["valid"] is True
        assert stream.try_next() is None
    assert mongo_client[config.DB_NAME].spans.count_documents(
        {"trace_id": {"$in": ["tr_test_val_01", "tr_test_val_02"]}}
    ) == 0


def test_db_cdc_stats_endpoint(client):
    """Kiem tra /api/db/cdc-stats tra ve metrics Oplog Change Streams."""
    r = client.get("/api/db/cdc-stats")
    assert r.status_code == 200
    d = r.get_json()
    assert "cdc_metrics" in d
    assert d["replica_set"] == "rs0"
    assert d["stream_collection"] == "spans"
