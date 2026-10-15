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
