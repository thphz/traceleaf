"""TraceLeaf Dashboard (P7) — quan ly va xem realtime du lieu qua Flask + SSE.

Cac trang: Overview / Traces / Hallucinations / Budget & Alerts / Pricing.
GET /api/* chi doc MongoDB; 2 endpoint ghi han che co xac nhan phia client:
POST /api/review (annotated review) va POST /api/breaker/reset.
/api/events day realtime bang Change Streams, fallback polling 2s.
"""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
import os
import sys
import threading
import time
from pathlib import Path
from typing import Any

# Console Windows cp1252 crash voi ky tu Unicode -> ep UTF-8 (bai hoc P6)
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")

from flask import Flask, Response, jsonify, render_template, request, stream_with_context
from bson import ObjectId
from pymongo import MongoClient
import pymongo.errors

from src import config
from src import opencode_collector as oc_collector
from src import cost_engine, eval_worker

BASE_DIR = Path(__file__).resolve().parent.parent
app = Flask(
    __name__,
    template_folder=str(BASE_DIR / "templates"),
    static_folder=str(BASE_DIR / "static"),
)

CLIENT: MongoClient = MongoClient(config.MONGO_URI)
DB = CLIENT[config.DB_NAME]

REVIEW_VERDICTS = {"confirmed", "dismissed"}


def _jsonable(doc: Any) -> Any:
    """Chuyen BSON (datetime, ObjectId) sang JSON duoc."""
    if isinstance(doc, datetime):
        return doc.isoformat()
    if isinstance(doc, ObjectId):
        return str(doc)
    if isinstance(doc, dict):
        return {k: _jsonable(v) for k, v in doc.items()}
    if isinstance(doc, (list, tuple)):
        return [_jsonable(v) for v in doc]
    return doc


def _overview() -> dict[str, Any]:
    budget = DB.budgets.find_one({"workspace_id": "ws_banking"}) or DB.budgets.find_one({}) or {}
    limit = float(budget.get("budget_limit_usd", config.BUDGET_LIMIT_USD))
    spend = float(budget.get("current_spend_usd", 0.0))
    top = list(
        DB.traces.find({}, {"_id": 1, "workspace_id": 1, "status": 1, "total_cost_usd": 1, "tags": 1})
        .sort("total_cost_usd", -1)
        .limit(5)
    )
    recent_alerts = list(DB.alerts.find({}).sort("at", -1).limit(10))
    return {
        "budget": {
            "workspace_id": budget.get("workspace_id", "ws_banking"),
            "limit_usd": limit,
            "spend_usd": round(spend, 5),
            "ratio": round(spend / limit, 4) if limit > 0 else 0.0,
            "triggered": budget.get("triggered", []),
            "breaker_open": bool(budget.get("circuit_breaker_open", False)),
        },
        "counts": {
            "traces": DB.traces.count_documents({}),
            "spans": DB.spans.count_documents({}),
            "pending": DB.spans.count_documents({"evaluations.status": "pending"}),
            "completed": DB.spans.count_documents({"evaluations.status": "completed"}),
            "hallucination_traces": DB.traces.count_documents({"has_hallucination": True}),
            "alerts": DB.alerts.count_documents({}),
        },
        "top_traces": _jsonable(top),
        "recent_alerts": _jsonable(recent_alerts),
    }


@app.get("/")
def index():
    """Trang dashboard duy nhat (5 tabs phia client)."""
    return render_template("dashboard.html")


@app.get("/api/overview")
def api_overview():
    return jsonify(_jsonable(_overview()))


@app.get("/api/traces")
def api_traces():
    """Danh sach trace + loc workspace/tag/status."""
    q: dict[str, Any] = {}
    if request.args.get("workspace"):
        q["workspace_id"] = request.args["workspace"]
    if request.args.get("tag"):
        q["tags"] = request.args["tag"]
    if request.args.get("status"):
        q["status"] = request.args["status"]
    limit = min(int(request.args.get("limit", 50)), 200)
    rows = list(DB.traces.find(q).sort("start_time", -1).limit(limit))
    return jsonify(_jsonable(rows))


@app.get("/api/trace/<trace_id>")
def api_trace(trace_id: str):
    """1 trace + spans kem depth uoc luong theo parent_span_id."""
    trace = DB.traces.find_one({"_id": trace_id})
    if trace is None:
        return jsonify({"error": "trace not found"}), 404
    spans = list(DB.spans.find({"trace_id": trace_id}).sort("start_time", 1))
    by_id = {s["_id"]: s for s in spans}
    for s in spans:
        depth, cur = 0, s
        while cur.get("parent_span_id") and cur["parent_span_id"] in by_id and depth < 20:
            depth += 1
            cur = by_id[cur["parent_span_id"]]
        s["_depth"] = depth
    return jsonify({"trace": _jsonable(trace), "spans": _jsonable(spans)})


@app.get("/api/hallucinations")
def api_hallucinations():
    """Hang doi span bi flag ke review."""
    limit = min(int(request.args.get("limit", 50)), 200)
    rows = list(
        DB.spans.find({"evaluations.hallucination.flag": True}).sort("start_time", -1).limit(limit)
    )
    return jsonify(_jsonable(rows))


@app.get("/api/alerts")
def api_alerts():
    q: dict[str, Any] = {}
    if request.args.get("workspace"):
        q["workspace_id"] = request.args["workspace"]
    limit = min(int(request.args.get("limit", 50)), 200)
    return jsonify(_jsonable(list(DB.alerts.find(q).sort("at", -1).limit(limit))))


@app.get("/api/budgets")
def api_budgets():
    return jsonify(_jsonable(list(DB.budgets.find({}))))


@app.get("/api/pricing")
def api_pricing():
    rows = list(DB.model_pricing.find({}).sort("effective_from", 1))
    return jsonify(_jsonable(rows))


@app.get("/api/report")
def api_report():
    """Bao cao $percentile giong pipelines/model_report.js."""
    pipeline = [
        {"$match": {"span_kind": "LLM"}},
        {
            "$group": {
                "_id": "$model_config.response_model",
                "total_calls": {"$sum": 1},
                "total_cost_usd": {"$sum": "$cost_usd"},
                "latency_percentiles": {
                    "$percentile": {"input": "$duration_ms", "p": [0.50, 0.95, 0.99], "method": "approximate"}
                },
                "ttft_percentiles": {
                    "$percentile": {"input": "$latency_metrics.ttft_ms", "p": [0.50, 0.95, 0.99], "method": "approximate"}
                },
            }
        },
        {
            "$project": {
                "model": "$_id",
                "_id": 0,
                "total_calls": 1,
                "total_cost_usd": {"$round": [{"$ifNull": ["$total_cost_usd", 0.0]}, 4]},
                "latency_p50_ms": {"$arrayElemAt": ["$latency_percentiles", 0]},
                "latency_p95_ms": {"$arrayElemAt": ["$latency_percentiles", 1]},
                "latency_p99_ms": {"$arrayElemAt": ["$latency_percentiles", 2]},
                "ttft_p50_ms": {"$arrayElemAt": ["$ttft_percentiles", 0]},
                "ttft_p95_ms": {"$arrayElemAt": ["$ttft_percentiles", 1]},
                "ttft_p99_ms": {"$arrayElemAt": ["$ttft_percentiles", 2]},
            }
        },
        {"$sort": {"total_cost_usd": -1}},
    ]
    return jsonify(_jsonable(list(DB.spans.aggregate(pipeline))))


@app.post("/api/review")
def api_review():
    """Ghi han che: danh dau ket qua review tren span (can xac nhan phia client)."""
    data = request.get_json(force=True, silent=True) or {}
    span_id = data.get("span_id")
    verdict = data.get("verdict")
    if not span_id:
        return jsonify({"error": "span_id is required"}), 400
    if verdict not in REVIEW_VERDICTS:
        return jsonify({"error": "verdict must be one of confirmed|dismissed"}), 400
    res = DB.spans.update_one(
        {"_id": span_id},
        {"$set": {"evaluations.reviewed": {
            "verdict": verdict,
            "note": str(data.get("note", ""))[:500],
            "by": "dashboard",
            "at": datetime.now(timezone.utc),
        }}},
    )
    if res.matched_count == 0:
        return jsonify({"error": "span not found"}), 404
    return jsonify({"ok": True, "span_id": span_id, "verdict": verdict})


@app.post("/api/breaker/reset")
def api_breaker_reset():
    """Ghi han che: mo lai breaker chi khi dang mo (can xac nhan phia client)."""
    data = request.get_json(force=True, silent=True) or {}
    workspace = data.get("workspace", "ws_banking")
    doc = DB.budgets.find_one({"workspace_id": workspace})
    if doc is None:
        return jsonify({"error": "workspace not found"}), 404
    if not doc.get("circuit_breaker_open", False):
        return jsonify({"ok": False, "reason": "breaker is not open"}), 409
    DB.budgets.update_one({"workspace_id": workspace}, {"$set": {"circuit_breaker_open": False}})
    return jsonify({"ok": True, "workspace": workspace})


def _event_stream():
    """SSE: Change Streams tren spans; fallback polling 2s khi khong co replica set."""
    yield "event: hello\ndata: {}\n\n"
    try:
        with DB.spans.watch([{"$match": {"operationType": {"$in": ["insert", "update", "replace"]}}}]) as stream:
            for change in stream:
                doc = change.get("fullDocument") or {}
                payload = {"op": change.get("operationType"), "_id": doc.get("_id"),
                           "trace_id": doc.get("trace_id"), "status": (doc.get("status") or {}).get("code"),
                           "eval": (doc.get("evaluations") or {}).get("status")}
                yield f"event: span\ndata: {json.dumps(payload, default=str)}\n\n"
    except pymongo.errors.PyMongoError:
        last = ""
        while True:
            snap = json.dumps({
                "pending": DB.spans.count_documents({"evaluations.status": "pending"}),
                "completed": DB.spans.count_documents({"evaluations.status": "completed"}),
                "alerts": DB.alerts.count_documents({}),
            }, default=str)
            if snap != last:
                last = snap
                yield f"event: tick\ndata: {snap}\n\n"
            time.sleep(2)


@app.get("/api/events")
def api_events():
    return Response(stream_with_context(_event_stream()), mimetype="text/event-stream",
                    headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


def _oc_base() -> str:
    """Base URL OpenCode server (bien runtime tuy chon, ngoai 8 bien .env)."""
    return os.getenv("OPENCODE_BASE_URL", "http://127.0.0.1:4096")


@app.get("/api/oc/status")
def api_oc_status():
    """Trang thai ket noi OpenCode server (khong lo secret)."""
    try:
        sessions = oc_collector._list_sessions(_oc_base())
        return jsonify({"reachable": True, "sessions": len(sessions),
                        "auth_configured": bool(os.getenv("OPENCODE_SERVER_PASSWORD"))})
    except Exception as exc:
        return jsonify({"reachable": False, "error": str(exc)[:200]})


@app.get("/api/oc/sessions")
def api_oc_sessions():
    """Liet ke session live tren OpenCode server (moi nhat truoc)."""
    try:
        sessions = oc_collector._list_sessions(_oc_base())
    except Exception as exc:
        return jsonify({"error": str(exc)[:200]}), 502
    sessions.sort(key=lambda s: (s.get("time") or {}).get("updated", 0), reverse=True)
    out = [{
        "id": s.get("id"), "title": s.get("title"),
        "model": (s.get("model") or {}).get("id"),
        "cost": s.get("cost"), "updated": (s.get("time") or {}).get("updated"),
        "tracked": DB.traces.count_documents({"_id": f"tr_oc_{s.get('id')}"}) > 0,
    } for s in sessions[:50]]
    return jsonify(_jsonable(out))


@app.post("/api/oc/ingest")
def api_oc_ingest():
    """Bat dung session dang chay: ingest -> dam bao budget -> tinh cost -> worker cham."""
    data = request.get_json(force=True, silent=True) or {}
    session_id = data.get("session_id")
    if not session_id:
        return jsonify({"error": "session_id is required"}), 400
    try:
        sessions = {s.get("id"): s for s in oc_collector._list_sessions(_oc_base())}
    except Exception as exc:
        return jsonify({"error": str(exc)[:300]}), 502
    if session_id != "latest" and session_id not in sessions:
        return jsonify({"error": "session not found on server"}), 404
    if session_id == "latest":
        session_id = max(sessions.values(), key=lambda s: (s.get("time") or {}).get("updated", 0))["id"]
    try:
        result = _ingest_session(session_id)
    except Exception as exc:
        return jsonify({"error": str(exc)[:300]}), 502
    DB["tracked"].update_one(
        {"_id": session_id},
        {"$set": {"trace_id": result["trace_id"],
                  "updated": (sessions[session_id].get("time") or {}).get("updated", 0),
                  "at": datetime.now(timezone.utc)}},
        upsert=True,
    )
    return jsonify(_jsonable(result))


def _ingest_session(session_id: str) -> dict[str, Any]:
    """Ingest tron 1 session: collect + budget + cost + worker. Idempotent (upsert)."""
    trace_ids = oc_collector.collect(_oc_base(), session_id)
    tid = trace_ids[0]
    DB.budgets.update_one(
        {"workspace_id": "ws_opencode"},
        {"$setOnInsert": {"workspace_id": "ws_opencode", "budget_limit_usd": config.BUDGET_LIMIT_USD,
                          "current_spend_usd": 0.0, "cycle_start": None, "cycle_end": None,
                          "alert_thresholds": list(config.ALERT_THRESHOLDS),
                          "triggered": [], "circuit_breaker_open": False}},
        upsert=True,
    )
    cost = cost_engine.process_trace(tid)
    done = eval_worker.poll_once(batch_filter=tid)
    spans = list(DB.spans.find({"trace_id": tid}))
    reported = round(sum(float((s.get("io") or {}).get("metadata", {}).get("opencode_reported_cost") or 0)
                         for s in spans if s.get("span_kind") == "LLM"), 8)
    flags = sum(1 for s in spans if ((s.get("evaluations") or {}).get("hallucination") or {}).get("flag"))
    llm_with_usage = [s for s in spans if s.get("span_kind") == "LLM" and s.get("usage")]
    return {
        "trace_id": tid, "spans": len(spans),
        "llm": sum(1 for s in spans if s.get("span_kind") == "LLM"),
        "tool": sum(1 for s in spans if s.get("span_kind") == "TOOL"),
        "computed_cost_usd": cost["total_cost_usd"],
        "reported_cost_usd": reported,
        "priced_spans": sum(1 for s in llm_with_usage if s.get("pricing_id")),
        "unpriced_models": sorted({str((s.get("model_config") or {}).get("response_model"))
                                   for s in llm_with_usage if not s.get("pricing_id")}),
        "worker_processed": done,
        "hallucination_flags": flags,
    }


@app.get("/api/oc/watched")
def api_oc_watched():
    """Danh sach session server dang tu dong theo doi + lan quet cuoi."""
    docs = list(DB["tracked"].find({}).sort("at", -1))
    return jsonify({"auto": True, "tracked": _jsonable(docs), "last_sweep": _oc_last_sweep.get("at")})


_oc_last_sweep: dict[str, Any] = {}


def oc_auto_once() -> dict[str, Any]:
    """1 vong quet server-side: session da dang ky co updated moi -> ingest lai."""
    out: dict[str, Any] = {"checked": 0, "ingested": []}
    try:
        sessions = {s.get("id"): s for s in oc_collector._list_sessions(_oc_base())}
    except Exception as exc:
        return {"error": str(exc)[:200]}
    for doc in list(DB["tracked"].find({})):
        sid = doc["_id"]
        s = sessions.get(sid)
        if not s:
            continue
        out["checked"] += 1
        upd = (s.get("time") or {}).get("updated", 0)
        if upd and upd > (doc.get("updated") or 0):
            try:
                result = _ingest_session(sid)
            except Exception:
                continue
            DB["tracked"].update_one(
                {"_id": sid},
                {"$set": {"updated": upd, "trace_id": result["trace_id"],
                          "at": datetime.now(timezone.utc)}},
            )
            out["ingested"].append(sid)
    _oc_last_sweep["at"] = datetime.now(timezone.utc).isoformat()
    return out


def oc_watch_loop(interval_s: int = 10) -> None:
    """Vong nen server-side: tu ingest session da dang ky khi co message moi."""
    while True:
        try:
            oc_auto_once()
        except Exception:
            pass
        time.sleep(interval_s)


def main() -> None:
    parser = argparse.ArgumentParser(description="TraceLeaf Dashboard (P7)")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=5000)
    parser.add_argument("--watch-interval", type=int, default=10,
                        help="Chu ky quet session da dang ky (giay, mac dinh: 10)")
    args = parser.parse_args()
    watcher = threading.Thread(target=oc_watch_loop, kwargs={"interval_s": args.watch_interval}, daemon=True)
    watcher.start()
    print(f"[dashboard] http://{args.host}:{args.port} (Ctrl+C de dung)")
    app.run(host=args.host, port=args.port, threaded=True)


if __name__ == "__main__":
    main()
