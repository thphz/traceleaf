"""Read-only integrity contract tests against an isolated MongoDB database."""
import json
import sys
import threading
from datetime import datetime, timedelta, timezone
from uuid import uuid4

import pytest
from pymongo import MongoClient
from pymongo.errors import ConnectionFailure, PyMongoError, ServerSelectionTimeoutError
from pymongo.write_concern import WriteConcern

pytest.importorskip("flask")
from src import config, dashboard as dash, data_integrity as integrity, history_report as history

HEADERS = {"X-TraceLeaf-Request": "1"}
IDS = ("trace_costs", "orphan_spans", "history_consistency", "processing_completeness", "budget_reconciliation")


@pytest.fixture
def db():
    client = MongoClient(config.MONGO_URI, serverSelectionTimeoutMS=2000)
    try:
        try:
            client.admin.command("ping")
        except (ServerSelectionTimeoutError, ConnectionFailure):
            pytest.skip("MongoDB unavailable; integrity integration tests require a replica set")
        name = "traceleaf_integrity_test_" + uuid4().hex
        assert name.startswith("traceleaf_integrity_test_") and name != config.DB_NAME
        try:
            yield client.get_database(name, write_concern=WriteConcern("majority"))
        finally:
            assert name.startswith("traceleaf_integrity_test_") and name != config.DB_NAME
            client.drop_database(name)
    finally:
        client.close()


@pytest.fixture
def seeded(db):
    integrity.seed_integrity_demo(db)
    history.rebuild_history(db)
    return db


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setitem(dash.app.config, "TESTING", True)
    with dash.app.test_client() as client:
        client.environ_base["HTTP_X_TRACELEAF_REQUEST"] = "1"
        yield client


def checks(report):
    assert [item["id"] for item in report["checks"]] == list(IDS)
    return {item["id"]: item for item in report["checks"]}


def detail(check, entity_id):
    return next(item for item in check["details"] if item["entity_id"] == entity_id)


def scan(db, workspace=None):
    report = integrity.scan_integrity(db, workspace=workspace)
    json.dumps(report, allow_nan=False)
    assert report["format_version"] == 1 and report["consistency"] == "snapshot"
    return report


def first_llm(db):
    return db.spans.find_one({"trace_id": "tr_integrity_a", "span_kind": "LLM"})


def snapshot(db):
    names = sorted(db.list_collection_names())
    return (list(db.list_collections()), {name: sorted(db[name].find({}), key=lambda d: repr(d["_id"])) for name in names})


def test_baseline_is_read_only_and_has_observed_totals(seeded):
    before = snapshot(seeded)
    report = scan(seeded)
    result = checks(report)
    assert report["counts"] == {"traces": 2, "spans": 3, "budgets": 2, "history_buckets": 3}
    assert report["summary"] == {"MATCH": 4, "REFRESH_REQUIRED": 0, "MISMATCH": 0, "INSUFFICIENT_EVIDENCE": 1}
    assert [result[k]["status"] for k in IDS] == ["MATCH"] * 4 + ["INSUFFICIENT_EVIDENCE"]
    assert result["trace_costs"]["matched_count"] == 2
    assert result["processing_completeness"]["details"] == []
    a = detail(result["budget_reconciliation"], "ws_integrity_a")
    b = detail(result["budget_reconciliation"], "ws_integrity_b")
    assert a["observed"]["retained_cost_usd"] == pytest.approx(0.00953)
    assert b["observed"]["retained_cost_usd"] == pytest.approx(0.01)
    assert a["delta_usd"] == pytest.approx(0) and b["delta_usd"] == pytest.approx(0)
    assert "charge_ledger_missing" in a["reason_codes"]
    assert snapshot(seeded) == before


@pytest.mark.parametrize("delta,status", [(0.0000009, "MATCH"), (0.000001, "MISMATCH"), (0.1, "MISMATCH")])
def test_trace_tolerance_does_not_round(seeded, delta, status):
    seeded.traces.update_one({"_id": "tr_integrity_a"}, {"$set": {"total_cost_usd": 0.00953 + delta}})
    item = checks(scan(seeded))["trace_costs"]
    assert item["status"] == status
    if status == "MISMATCH":
        assert detail(item, "tr_integrity_a")["delta_usd"] == pytest.approx(delta, abs=1e-12)
        assert "trace_cost_delta" in item["reason_codes"]


def test_zero_null_pending_and_evaluation_state(seeded):
    span = first_llm(seeded)
    seeded.spans.update_one({"_id": span["_id"]}, {"$set": {"cost_usd": None, "evaluations.status": "pending"}})
    r = checks(scan(seeded))
    assert r["trace_costs"]["status"] == "INSUFFICIENT_EVIDENCE"
    assert "unpriced_spans" in detail(r["trace_costs"], "tr_integrity_a")["reason_codes"]
    d = detail(r["processing_completeness"], str(span["_id"]))
    assert set(d["reason_codes"]) == {"unpriced_span", "evaluation_pending"}
    seeded.spans.update_one({"_id": span["_id"]}, {"$set": {"cost_usd": 0, "evaluations.status": "processing"}})
    r = checks(scan(seeded))
    assert r["trace_costs"]["status"] == "MISMATCH"
    assert detail(r["processing_completeness"], str(span["_id"]))["reason_codes"] == ["evaluation_pending"]
    seeded.spans.update_one({"_id": span["_id"]}, {"$set": {"evaluations.status": "completed"}, "$unset": {"evaluations.hallucination.flag": ""}})
    assert "evaluation_unavailable" in checks(scan(seeded))["processing_completeness"]["reason_codes"]


@pytest.mark.parametrize("cost", [float("nan"), float("inf"), float("-inf")])
def test_nonfinite_values_never_escape_json(seeded, cost):
    span = first_llm(seeded)
    seeded.spans.update_one({"_id": span["_id"]}, {"$set": {"cost_usd": cost}})
    r = checks(scan(seeded))
    assert r["trace_costs"]["status"] == "INSUFFICIENT_EVIDENCE"
    assert "unpriced_span" in r["processing_completeness"]["reason_codes"]
    assert r["history_consistency"]["status"] == "INSUFFICIENT_EVIDENCE"
    assert "invalid_cost_data" in r["history_consistency"]["reason_codes"]
    assert r["budget_reconciliation"]["status"] == "INSUFFICIENT_EVIDENCE"


def test_late_update_and_history_refresh(seeded):
    span = first_llm(seeded)
    seeded.spans.update_one({"_id": span["_id"]}, {"$inc": {"cost_usd": 0.003}})
    seeded.traces.update_one({"_id": "tr_integrity_a"}, {"$inc": {"total_cost_usd": 0.003}})
    r = checks(scan(seeded))
    assert r["trace_costs"]["status"] == "MATCH"
    assert r["processing_completeness"]["status"] == "MATCH"
    assert r["history_consistency"]["status"] == "REFRESH_REQUIRED"
    assert "history_counters_changed" in r["history_consistency"]["reason_codes"]
    history.rebuild_history(seeded)
    assert checks(scan(seeded))["history_consistency"]["status"] == "MATCH"


def test_deleted_source_and_staging_are_not_attributed_to_ttl(seeded):
    span = first_llm(seeded)
    seeded.spans.delete_one({"_id": span["_id"]})  # Controlled source removal, not a TTL assertion.
    seeded.traces.update_one({"_id": "tr_integrity_a"}, {"$set": {"tags": ["staging"]}})
    r = checks(scan(seeded))
    assert r["history_consistency"]["status"] == "REFRESH_REQUIRED"
    assert "history_bucket_removed" in r["history_consistency"]["reason_codes"]
    assert "retention_possible" in r["trace_costs"]["reason_codes"]
    seeded.spans.delete_many({"trace_id": "tr_integrity_a"})
    assert "no_spans_for_total" in checks(scan(seeded))["trace_costs"]["reason_codes"]


def test_orphan_and_workspace_scope(seeded):
    orphan = dict(first_llm(seeded), _id="s_orphan", trace_id="tr_missing", cost_usd=0)
    seeded.spans.insert_one(orphan)
    all_result = checks(scan(seeded))
    assert all_result["orphan_spans"]["status"] == "MISMATCH"
    assert "missing_parent_trace" in detail(all_result["orphan_spans"], "s_orphan")["reason_codes"]
    assert all_result["history_consistency"]["status"] == "REFRESH_REQUIRED"
    scoped = scan(seeded, "ws_integrity_a")
    result = checks(scoped)
    assert scoped["counts"]["spans"] == 2 and result["trace_costs"]["matched_count"] == 1
    assert result["orphan_spans"]["checked_count"] is None
    assert result["orphan_spans"]["reason_codes"] == ["orphan_workspace_unknown"]
    empty = checks(scan(seeded, '{"$ne":null}'))
    assert empty["trace_costs"]["status"] == "INSUFFICIENT_EVIDENCE"
    assert "no_traces" in empty["trace_costs"]["reason_codes"]


def test_budget_residual_cycle_missing_and_ambiguous(seeded):
    seeded.budgets.update_one({"workspace_id": "ws_integrity_a"}, {"$inc": {"current_spend_usd": 2.6}, "$set": {"cycle_start": datetime(2026, 10, 1, tzinfo=timezone.utc)}})
    r = checks(scan(seeded))["budget_reconciliation"]
    a = detail(r, "ws_integrity_a")
    assert a["delta_usd"] == pytest.approx(2.6)
    assert {"charge_ledger_missing", "budget_cycle_unverifiable"} <= set(a["reason_codes"])
    original = seeded.budgets.find_one({"workspace_id": "ws_integrity_a"})
    original["_id"] = "duplicate_budget"
    seeded.budgets.insert_one(original)
    seeded.budgets.delete_many({"workspace_id": "ws_integrity_b"})
    r = checks(scan(seeded))["budget_reconciliation"]
    a, b = detail(r, "ws_integrity_a"), detail(r, "ws_integrity_b")
    assert "budget_ambiguous" in a["reason_codes"] and a["delta_usd"] is None
    assert len(a["observed"]["budgets"]) == 2
    assert "budget_missing" in b["reason_codes"] and b["delta_usd"] is None
    span = first_llm(seeded)
    seeded.spans.update_one({"_id": span["_id"]}, {"$set": {"cost_usd": None}})
    assert "source_cost_incomplete" in detail(checks(scan(seeded))["budget_reconciliation"], "ws_integrity_a")["reason_codes"]


def test_history_missing_schema_invalid_and_counter_changes(db):
    integrity.seed_integrity_demo(db)
    assert "history_not_built" in checks(scan(db))["history_consistency"]["reason_codes"]
    assert "history_daily" not in db.list_collection_names()
    db.create_collection("history_daily", validator={"$jsonSchema": {"bsonType": "object"}})
    before = snapshot(db)
    r = checks(scan(db))
    assert "history_schema_incompatible" in r["history_consistency"]["reason_codes"]
    assert r["trace_costs"]["status"] == "MATCH" and snapshot(db) == before
    db.drop_collection("history_daily")
    history.rebuild_history(db)
    bucket = db.history_daily.find_one({"doc_type": "bucket"})
    db.history_daily.update_one({"_id": bucket["_id"]}, {"$inc": {"input_tokens": 1}})
    r = checks(scan(db))["history_consistency"]
    assert "history_counters_changed" in r["reason_codes"]
    assert any("input_tokens" in d["observed"]["changed_fields"] for d in r["details"])
    db.history_daily.update_one({"_id": "metadata"}, {"$set": {"format_version": 2}}, bypass_document_validation=True)
    assert "history_schema_incompatible" in checks(scan(db))["history_consistency"]["reason_codes"]


def test_history_invalid_document_is_scoped(seeded):
    doc = seeded.history_daily.find_one({"doc_type": "bucket", "workspace_id": "ws_integrity_b"})
    seeded.history_daily.update_one({"_id": doc["_id"]}, {"$set": {"input_tokens": "invalid"}}, bypass_document_validation=True)
    assert "history_schema_incompatible" in checks(scan(seeded))["history_consistency"]["reason_codes"]
    assert checks(scan(seeded, "ws_integrity_a"))["history_consistency"]["status"] == "MATCH"


@pytest.mark.parametrize("field", history.DIMENSIONS)
def test_history_bucket_dimensions_must_match_id(seeded, field):
    bucket = seeded.history_daily.find_one({"doc_type": "bucket", "workspace_id": "ws_integrity_a", "span_kind": "LLM"})
    original = bucket[field]
    if field == "day":
        changed = original + timedelta(days=1)
    elif field == "workspace_id":
        changed = "ws_integrity_b"
    elif field == "span_kind":
        changed = "AGENT"
    else:
        changed = "different" if original != "different" else "another"
    seeded.history_daily.update_one({"_id": bucket["_id"]}, {"$set": {field: changed}})
    assert seeded.history_daily.count_documents({"$nor": [history.VALIDATOR]}) == 0

    for workspace in (None, "ws_integrity_a"):
        result = checks(scan(seeded, workspace))["history_consistency"]
        assert result["status"] == "INSUFFICIENT_EVIDENCE"
        assert result["reason_codes"] == ["history_schema_incompatible"]
        assert any(item["entity_id"] == str(bucket["_id"]) for item in result["details"])
    if field == "workspace_id":
        result = checks(scan(seeded, "ws_integrity_b"))["history_consistency"]
        assert result["status"] == "INSUFFICIENT_EVIDENCE"
        assert any(item["entity_id"] == str(bucket["_id"]) for item in result["details"])
    else:
        assert checks(scan(seeded, "ws_integrity_b"))["history_consistency"]["status"] == "MATCH"
    unrelated = checks(scan(seeded, "unrelated"))["history_consistency"]
    assert unrelated["status"] == "MATCH"
    assert unrelated["details"] == []


def test_history_missing_bucket_and_nonfinite_stored_cost(seeded):
    bucket = seeded.history_daily.find_one({"doc_type": "bucket"})
    seeded.history_daily.delete_one({"_id": bucket["_id"]})
    result = checks(scan(seeded))["history_consistency"]
    assert result["status"] == "REFRESH_REQUIRED"
    assert "history_bucket_added" in result["reason_codes"]
    history.rebuild_history(seeded)
    bucket = seeded.history_daily.find_one({"doc_type": "bucket"})
    seeded.history_daily.update_one({"_id": bucket["_id"]}, {"$set": {"cost_usd": float("nan")}})
    result = checks(scan(seeded))["history_consistency"]
    assert result["status"] == "INSUFFICIENT_EVIDENCE"
    assert "invalid_cost_data" in result["reason_codes"]


def test_empty_trace_zero_matches_and_invalid_stored_cost_does_not(seeded):
    seeded.spans.delete_many({"trace_id": "tr_integrity_a"})
    seeded.traces.update_one({"_id": "tr_integrity_a"}, {"$set": {"total_cost_usd": 0}})
    result = checks(scan(seeded))["trace_costs"]
    assert result["status"] == "MATCH" and result["matched_count"] == 2
    seeded.traces.update_one({"_id": "tr_integrity_a"}, {"$set": {"total_cost_usd": float("inf")}})
    result = checks(scan(seeded))["trace_costs"]
    assert result["status"] == "INSUFFICIENT_EVIDENCE"
    assert "invalid_cost_data" in result["reason_codes"]
    assert detail(result, "tr_integrity_a")["observed"]["stored_total_usd"] is None


def test_missing_metadata_and_empty_built_history(db):
    history.rebuild_history(db)
    assert checks(scan(db))["history_consistency"]["status"] == "MATCH"
    db.history_daily.delete_one({"_id": "metadata"})
    result = checks(scan(db))["history_consistency"]
    assert result["status"] == "REFRESH_REQUIRED"
    assert "history_not_built" in result["reason_codes"]
    scoped = checks(scan(db, "new_workspace"))["budget_reconciliation"]
    assert scoped["checked_count"] == 1
    assert "budget_missing" in detail(scoped, "new_workspace")["reason_codes"]


def test_empty_db_creates_nothing(db):
    before = snapshot(db)
    r = checks(scan(db))
    assert [r[k]["status"] for k in IDS] == ["INSUFFICIENT_EVIDENCE", "INSUFFICIENT_EVIDENCE", "REFRESH_REQUIRED", "INSUFFICIENT_EVIDENCE", "INSUFFICIENT_EVIDENCE"]
    assert snapshot(db) == before


def test_snapshot_survives_concurrent_atomic_update(seeded, monkeypatch):
    read_done, release = threading.Event(), threading.Event()
    original = integrity._read_trace_rows
    def paused(*args, **kwargs):
        rows = original(*args, **kwargs)
        read_done.set()
        assert release.wait(10)
        return rows
    monkeypatch.setattr(integrity, "_read_trace_rows", paused)
    outcome = []
    def reader():
        try:
            outcome.append(scan(seeded))
        except Exception as exc:
            outcome.append(exc)
    thread = threading.Thread(target=reader)
    thread.start()
    try:
        assert read_done.wait(10)
        span = first_llm(seeded)
        with seeded.client.start_session() as session:
            with session.start_transaction(write_concern=WriteConcern("majority")):
                seeded.spans.update_one({"_id": span["_id"]}, {"$inc": {"cost_usd": 0.01}}, session=session)
                seeded.traces.update_one({"_id": "tr_integrity_a"}, {"$inc": {"total_cost_usd": 0.01}}, session=session)
                seeded.budgets.update_one({"workspace_id": "ws_integrity_a"}, {"$inc": {"current_spend_usd": 0.01}}, session=session)
    finally:
        release.set()
        thread.join(15)
    assert not thread.is_alive() and len(outcome) == 1
    assert not isinstance(outcome[0], Exception), repr(outcome[0])
    old = checks(outcome[0])
    assert old["trace_costs"]["status"] == old["history_consistency"]["status"] == "MATCH"
    assert detail(old["budget_reconciliation"], "ws_integrity_a")["delta_usd"] == pytest.approx(0)
    monkeypatch.setattr(integrity, "_read_trace_rows", original)
    new = checks(scan(seeded))
    assert new["trace_costs"]["status"] == "MATCH" and new["history_consistency"]["status"] == "REFRESH_REQUIRED"


@pytest.mark.parametrize("body", [{"workspace": " "}, {"workspace": {}}, {"workspace": []}, {"workspace": True}, {"workspace": 1}, {"extra": 1}])
def test_api_rejects_invalid_requests_before_read(client, monkeypatch, body):
    def forbidden(*args, **kwargs):
        pytest.fail("invalid request queried database")
    monkeypatch.setattr(integrity, "scan_integrity", forbidden)
    response = client.post("/api/integrity/check", json=body)
    assert response.status_code == 400
    assert response.get_json() == {"error": "invalid_integrity_request", "message": "Yêu cầu kiểm tra không hợp lệ."}


def test_api_guards(client):
    url = "/api/integrity/check"
    assert client.post(url, json={}, headers={"X-TraceLeaf-Request": ""}).status_code == 403
    assert client.post(url, json={}, headers={"Host": "evil.example"}).status_code == 403
    assert client.post(url, json={}, headers={"Origin": "http://evil.example"}).status_code == 403
    assert client.post(url, data="{}", content_type="text/plain").status_code == 415
    assert client.post(url, data="{", content_type="application/json").status_code == 400
    assert client.post(url, json=[]).status_code == 400
    assert client.post(url, data='{"x":"' + 'a' * (1024 * 1024) + '"}', content_type="application/json").status_code == 413


def test_api_failure_is_generic_then_next_request_succeeds(client, monkeypatch):
    def fail(*args, **kwargs):
        raise PyMongoError("secret mongodb://example/private")
    monkeypatch.setattr(integrity, "scan_integrity", fail)
    response = client.post("/api/integrity/check", json={})
    assert response.status_code == 503
    assert response.get_json() == {"error": "integrity_unavailable", "message": "Không thể hoàn tất kiểm tra nhất quán. Vui lòng thử lại."}
    monkeypatch.setattr(integrity, "scan_integrity", lambda db, *, workspace: {"workspace": workspace})
    response = client.post("/api/integrity/check", json={"workspace": " ws_integrity_a "})
    assert response.status_code == 200 and response.get_json() == {"workspace": "ws_integrity_a"}


def test_api_real_workspace_equality(client, seeded, monkeypatch):
    monkeypatch.setattr(dash, "DB", seeded)
    response = client.post("/api/integrity/check", json={"workspace": " ws_integrity_a "})
    assert response.status_code == 200
    report = response.get_json()
    assert report["scope"]["workspace"] == "ws_integrity_a"
    assert checks(report)["trace_costs"]["matched_count"] == 1
    response = client.post("/api/integrity/check", json={"workspace": '{"$ne":null}'})
    assert response.status_code == 200 and response.get_json()["counts"]["traces"] == 0


def invoke_main(monkeypatch, output):
    monkeypatch.setattr(sys, "argv", ["data_integrity", "--demo", "--output", str(output)])
    try:
        result = integrity.main()
    except SystemExit as exc:
        result = exc.code
    return 0 if result is None else result


def test_cli_demo_artifact_and_cleanup(db, tmp_path, monkeypatch):
    real_client = integrity.MongoClient
    owned = []
    class TrackingClient:
        def __init__(self, *args, **kwargs):
            self.client = real_client(*args, **kwargs)
        def __getattr__(self, name):
            return getattr(self.client, name)
        def get_database(self, name, *args, **kwargs):
            assert name.startswith("traceleaf_integrity_demo_") and name != config.DB_NAME
            owned.append(name)
            return self.client.get_database(name, *args, **kwargs)
    monkeypatch.setattr(integrity, "MongoClient", TrackingClient)
    path = tmp_path / "demo.json"
    assert invoke_main(monkeypatch, path) == 0
    artifact = json.loads(path.read_text(encoding="utf-8"))
    assert artifact["format_version"] == 1 and artifact["scenario"] == "data_integrity"
    assert artifact["seed"] == config.RANDOM_SEED and artifact["mongodb_version"]
    assert artifact["checks"]["business_expectations_met"] is True
    cases = {case["name"]: checks(case["report"]) for case in artifact["cases"]}
    assert list(cases) == ["baseline", "trace_delta", "pending_work", "late_update", "refreshed", "orphan", "budget_residual"]
    assert cases["baseline"]["trace_costs"]["matched_count"] == 2
    assert detail(cases["trace_delta"]["trace_costs"], "tr_integrity_a")["delta_usd"] == pytest.approx(0.1)
    assert cases["pending_work"]["processing_completeness"]["status"] == "INSUFFICIENT_EVIDENCE"
    assert cases["late_update"]["history_consistency"]["status"] == "REFRESH_REQUIRED"
    assert cases["refreshed"]["history_consistency"]["status"] == "MATCH"
    assert cases["orphan"]["orphan_spans"]["status"] == "MISMATCH"
    assert detail(cases["budget_residual"]["budget_reconciliation"], "ws_integrity_a")["delta_usd"] == pytest.approx(2.6)
    assert owned and all(name not in db.client.list_database_names() for name in owned)


def test_cli_fault_cleans_only_owned_database(db, tmp_path, monkeypatch):
    real_client = integrity.MongoClient
    owned = []
    class TrackingClient:
        def __init__(self, *args, **kwargs):
            self.client = real_client(*args, **kwargs)
        def __getattr__(self, name):
            return getattr(self.client, name)
        def get_database(self, name, *args, **kwargs):
            assert name.startswith("traceleaf_integrity_demo_") and name != config.DB_NAME
            owned.append(name)
            return self.client.get_database(name, *args, **kwargs)
    monkeypatch.setattr(integrity, "MongoClient", TrackingClient)
    original = integrity.seed_integrity_demo
    def fail_after_seed(tempdb):
        original(tempdb)
        raise PyMongoError("injected demo failure")
    monkeypatch.setattr(integrity, "seed_integrity_demo", fail_after_seed)
    assert invoke_main(monkeypatch, tmp_path / "failure.json") == 1
    assert owned and all(name not in db.client.list_database_names() for name in owned)
    assert db.name != config.DB_NAME


@pytest.mark.parametrize("args", [[], ["--demo"], ["--output", "unused.json"]])
def test_cli_requires_demo_and_output_without_connecting(monkeypatch, args):
    def forbidden(*unused_args, **unused_kwargs):
        pytest.fail("invalid CLI arguments connected to MongoDB")
    monkeypatch.setattr(integrity, "MongoClient", forbidden)
    monkeypatch.setattr(sys, "argv", ["data_integrity", *args])
    with pytest.raises(SystemExit) as error:
        integrity.main()
    assert error.value.code == 2
