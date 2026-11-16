"""TraceLeaf Dashboard (P7) — quan ly va xem realtime du lieu qua Flask + SSE.

Cac trang: Overview / Traces / Hallucinations / Budget & Alerts / Pricing.
GET /api/* chi doc MongoDB; 2 endpoint ghi han che co xac nhan phia client:
POST /api/review (annotated review) va POST /api/breaker/reset.
/api/events day realtime bang Change Streams, fallback polling 2s.
"""

from __future__ import annotations

import argparse
from datetime import date, datetime, timezone
import json
import os
import re
import sys
import threading
import time
import uuid
from pathlib import Path
from typing import Any

# Console Windows cp1252 lỗi với ký tự Unicode -> ép UTF-8 (bài học P6)
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")

from flask import Flask, Response, jsonify, render_template, request, stream_with_context
from bson import ObjectId
from pymongo import MongoClient
import pymongo.errors
from werkzeug.exceptions import BadRequest, RequestEntityTooLarge

from src import config
from src import opencode_collector as oc_collector
from src import cost_engine, data_integrity, eval_worker, history_report

BASE_DIR = Path(__file__).resolve().parent.parent
app = Flask(
    __name__,
    template_folder=str(BASE_DIR / "templates"),
    static_folder=str(BASE_DIR / "static"),
)
app.config["MAX_CONTENT_LENGTH"] = 1 * 1024 * 1024  # 1 MiB


@app.errorhandler(413)
def _request_entity_too_large(exc):
    return jsonify({"error": "Payload too large (max 1MB)"}), 413


CLIENT: MongoClient = MongoClient(config.MONGO_URI)
DB = CLIENT[config.DB_NAME]
_history_refresh_lock = threading.Lock()

REVIEW_VERDICTS = {"confirmed", "dismissed"}
OC_BASE_URL_DEFAULT = "http://127.0.0.1:4096"
LOOPBACK_HOSTS = {"127.0.0.1", "localhost", "::1"}


@app.before_request
def _security_guard():
    """Kiem tra Host loopback, Origin phu hop va bat buoc header X-TraceLeaf-Request tren POST."""
    from urllib.parse import urlsplit

    try:
        parsed_host = urlsplit("//" + request.host)
        if parsed_host.username or parsed_host.password:
            return jsonify({"error": "Forbidden: Malformed Host"}), 403
        if parsed_host.path not in ("", "/") or parsed_host.query or parsed_host.fragment:
            return jsonify({"error": "Forbidden: Malformed Host"}), 403
        h_port = parsed_host.port
        if h_port is not None and not (1 <= h_port <= 65535):
            return jsonify({"error": "Forbidden: Malformed Host"}), 403
        host_name = (parsed_host.hostname or "").lower()
    except Exception:
        return jsonify({"error": "Forbidden: Malformed Host"}), 403

    if host_name not in LOOPBACK_HOSTS:
        return jsonify({"error": "Forbidden: Non-loopback Host"}), 403

    if request.headers.get("Sec-Fetch-Site") == "cross-site":
        return jsonify({"error": "Forbidden: Cross-site request"}), 403

    origin = request.headers.get("Origin")
    if origin is not None:
        if not origin or origin == "null":
            return jsonify({"error": "Forbidden: Invalid Origin"}), 403
        try:
            po = urlsplit(origin)
            ph = urlsplit(request.host_url)
            if po.scheme not in ("http", "https") or po.username or po.password:
                return jsonify({"error": "Forbidden: Invalid Origin"}), 403
            if po.path not in ("", "/") or po.query or po.fragment:
                return jsonify({"error": "Forbidden: Invalid Origin"}), 403
            o_port = po.port
            if o_port is not None and not (1 <= o_port <= 65535):
                return jsonify({"error": "Forbidden: Malformed Origin"}), 403
            eff_o_port = o_port or (443 if po.scheme == "https" else 80)
            eff_h_port = ph.port or (443 if ph.scheme == "https" else 80)
        except Exception:
            return jsonify({"error": "Forbidden: Malformed Origin"}), 403

        if (po.scheme, po.hostname, eff_o_port) != (ph.scheme, ph.hostname, eff_h_port):
            return jsonify({"error": "Forbidden: Origin mismatch"}), 403

    if request.method == "POST":
        if request.headers.get("X-TraceLeaf-Request") != "1":
            return jsonify({"error": "Missing or invalid X-TraceLeaf-Request header"}), 403
        if request.mimetype != "application/json":
            return jsonify({"error": "Content-Type must be application/json"}), 415


def _get_json_dict() -> tuple[dict[str, Any] | None, Any]:
    """Parse JSON body, bat buoc root phai la JSON object (dict).

    Tra ve (data, None) neu hop le, hoac (None, error_response) neu loi.
    """
    try:
        data = request.get_json(silent=False)
    except RequestEntityTooLarge:
        raise
    except BadRequest:
        return None, (jsonify({"error": "Malformed JSON body"}), 400)
    except Exception:
        return None, (jsonify({"error": "Malformed JSON body"}), 400)
    if not isinstance(data, dict):
        return None, (jsonify({"error": "JSON body must be an object"}), 400)
    return data, None


@app.post("/api/integrity/check")
def api_integrity_check():
    data, err = _get_json_dict()
    if err:
        return err
    workspace = data.get("workspace")
    if (set(data) - {"workspace"} or
            (workspace is not None and (not isinstance(workspace, str) or not workspace.strip()))):
        return jsonify({"error": "invalid_integrity_request", "message": "Yêu cầu kiểm tra không hợp lệ."}), 400
    if workspace is not None:
        workspace = workspace.strip()
    try:
        return jsonify(data_integrity.scan_integrity(DB, workspace=workspace))
    except pymongo.errors.PyMongoError:
        app.logger.exception("Integrity snapshot failed")
        return jsonify({"error": "integrity_unavailable", "message": "Không thể hoàn tất kiểm tra nhất quán. Vui lòng thử lại."}), 503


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

    # 1. Tổng hợp kinh tế token (hỗ trợ cả schema usage và token_counts)
    tok_agg = list(
        DB.spans.aggregate(
            [
                {
                    "$group": {
                        "_id": None,
                        "input_tokens": {"$sum": {"$ifNull": ["$usage.input_tokens", "$token_counts.input", 0]}},
                        "output_tokens": {"$sum": {"$ifNull": ["$usage.output_tokens", "$token_counts.output", 0]}},
                        "cache_read_tokens": {
                            "$sum": {"$ifNull": ["$usage.cache_read_tokens", "$token_counts.cache_read", 0]}
                        },
                        "reasoning_tokens": {
                            "$sum": {"$ifNull": ["$usage.reasoning_tokens", "$token_counts.reasoning", 0]}
                        },
                        "total_cost_usd": {"$sum": {"$ifNull": ["$cost_usd", 0.0]}},
                    }
                }
            ]
        )
    )
    tok_doc = tok_agg[0] if tok_agg else {}
    inp_t = int(tok_doc.get("input_tokens", 0))
    cache_t = int(tok_doc.get("cache_read_tokens", 0))
    out_t = int(tok_doc.get("output_tokens", 0))
    reason_t = int(tok_doc.get("reasoning_tokens", 0))
    uncached_t = max(0, inp_t - cache_t)
    cache_hit_pct = round((cache_t / inp_t * 100), 1) if inp_t > 0 else 0.0

    # 2. Phân bố tải công việc: LLM so với TOOL và CHAIN
    workload_agg = list(
        DB.spans.aggregate(
            [
                {
                    "$group": {
                        "_id": "$span_kind",
                        "count": {"$sum": 1},
                        "total_duration_ms": {"$sum": {"$ifNull": ["$duration_ms", 0]}},
                        "avg_duration_ms": {"$avg": {"$ifNull": ["$duration_ms", 0]}},
                        "total_cost_usd": {"$sum": {"$ifNull": ["$cost_usd", 0.0]}},
                    }
                },
                {"$sort": {"count": -1}},
            ]
        )
    )

    # 3. Điểm sức khỏe chất lượng và an toàn
    health_agg = list(
        DB.spans.aggregate(
            [
                {"$match": {"evaluations.hallucination": {"$exists": True}}},
                {
                    "$group": {
                        "_id": None,
                        "avg_score": {"$avg": "$evaluations.hallucination.score"},
                        "flagged": {
                            "$sum": {
                                "$cond": [{"$eq": ["$evaluations.hallucination.flag", True]}, 1, 0]
                            }
                        },
                        "evaluated": {"$sum": 1},
                    }
                },
            ]
        )
    )
    h_doc = health_agg[0] if health_agg else {}
    avg_score = round(float(h_doc.get("avg_score", 0.0)), 3)
    trust_score_pct = round(max(0.0, 100.0 - (avg_score * 100.0)), 1)

    # 4. Ma trận ngân sách nhiều workspace
    all_budgets = list(DB.budgets.find({}))
    for b in all_budgets:
        b_limit = float(b.get("budget_limit_usd", config.BUDGET_LIMIT_USD))
        b_spend = float(b.get("current_spend_usd", 0.0))
        b["spend_usd"] = round(b_spend, 5)
        b["limit_usd"] = b_limit
        b["ratio"] = round(b_spend / b_limit, 4) if b_limit > 0 else 0.0
        b["breaker_open"] = bool(b.get("circuit_breaker_open", False))

    return {
        "budget": {
            "workspace_id": budget.get("workspace_id", "ws_banking"),
            "limit_usd": limit,
            "spend_usd": round(spend, 5),
            "ratio": round(spend / limit, 4) if limit > 0 else 0.0,
            "triggered": budget.get("triggered", []),
            "breaker_open": bool(budget.get("circuit_breaker_open", False)),
        },
        "all_budgets": _jsonable(all_budgets),
        "counts": {
            "traces": DB.traces.count_documents({}),
            "spans": DB.spans.count_documents({}),
            "pending": DB.spans.count_documents({"evaluations.status": "pending"}),
            "completed": DB.spans.count_documents({"evaluations.status": "completed"}),
            "hallucination_traces": DB.traces.count_documents({"has_hallucination": True}),
            "alerts": DB.alerts.count_documents({}),
        },
        "token_economics": {
            "input_tokens": inp_t,
            "uncached_tokens": uncached_t,
            "cache_read_tokens": cache_t,
            "output_tokens": out_t,
            "reasoning_tokens": reason_t,
            "cache_hit_pct": cache_hit_pct,
            "total_cost_usd": round(float(tok_doc.get("total_cost_usd", 0.0)), 5),
        },
        "workload": _jsonable(workload_agg),
        "health": {
            "avg_hallucination_score": avg_score,
            "trust_score_pct": trust_score_pct,
            "flagged": int(h_doc.get("flagged", 0)),
            "evaluated": int(h_doc.get("evaluated", 0)),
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


@app.get("/api/history")
def api_history():
    from_text, to_text = request.args.get("from"), request.args.get("to")
    kind = request.args.get("kind") or None
    try:
        if (from_text is None) != (to_text is None):
            raise ValueError()
        start = end = None
        if from_text is not None:
            if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", from_text) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", to_text):
                raise ValueError()
            start, end = date.fromisoformat(from_text), date.fromisoformat(to_text)
            if start > end or end == date.max:
                raise ValueError()
        if kind and kind not in history_report.KINDS:
            raise ValueError()
    except ValueError:
        return jsonify({"error": "invalid_history_filters", "message": "Bộ lọc lịch sử không hợp lệ."}), 400
    try:
        return jsonify(history_report.read_history(
            DB, from_date=start, to_date=end, workspace=request.args.get("workspace") or None,
            kind=kind, provider=request.args.get("provider") or None, model=request.args.get("model") or None,
        ))
    except history_report.HistorySchemaConflict:
        app.logger.exception("History schema conflict")
        return jsonify({"error": "history_schema_conflict", "message": "Collection history_daily không khớp định dạng báo cáo."}), 409
    except pymongo.errors.PyMongoError:
        app.logger.exception("History read failed")
        return jsonify({"error": "history_read_failed", "message": "Không thể đọc báo cáo."}), 503


@app.post("/api/history/refresh")
def api_history_refresh():
    body, error = _get_json_dict()
    if error:
        return error
    if body:
        return jsonify({"error": "invalid_history_refresh_body", "message": "Làm mới toàn bộ báo cáo yêu cầu JSON rỗng {}."}), 400
    if not _history_refresh_lock.acquire(blocking=False):
        return jsonify({"error": "history_refresh_in_progress", "message": "Báo cáo đang được làm mới."}), 409
    try:
        try:
            return jsonify(history_report.rebuild_history(DB))
        except history_report.HistorySchemaConflict:
            app.logger.exception("History schema conflict")
            return jsonify({"error": "history_schema_conflict", "message": "Collection history_daily không khớp định dạng báo cáo."}), 409
        except pymongo.errors.PyMongoError:
            app.logger.exception("History refresh failed")
            return jsonify({"error": "history_refresh_failed", "message": "Không thể hoàn tất làm mới báo cáo."}), 503
    finally:
        _history_refresh_lock.release()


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
    """1 trace + spans kem depth uoc luong bang $graphLookup NoSQL (fallback while loop)."""
    trace = DB.traces.find_one({"_id": trace_id})
    if trace is None:
        return jsonify({"error": "trace not found"}), 404

    try:
        # Duyệt đồ thị NoSQL: phân cấp trực tiếp bằng $graphLookup
        pipeline = [
            {"$match": {"trace_id": trace_id}},
            {
                "$graphLookup": {
                    "from": "spans",
                    "startWith": "$parent_span_id",
                    "connectFromField": "parent_span_id",
                    "connectToField": "_id",
                    "as": "_ancestors",
                    "maxDepth": 20,
                }
            },
            {"$addFields": {"_depth": {"$size": "$_ancestors"}}},
            {"$project": {"_ancestors": 0}},
            {"$sort": {"start_time": 1}},
        ]
        spans = list(DB.spans.aggregate(pipeline))
    except Exception:
        # Dự phòng lỗi graphLookup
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
                "total_input_tokens": {
                    "$sum": {"$ifNull": ["$usage.input_tokens", "$token_counts.input", 0]}
                },
                "total_output_tokens": {
                    "$sum": {"$ifNull": ["$usage.output_tokens", "$token_counts.output", 0]}
                },
                "cached_tokens_saved": {
                    "$sum": {"$ifNull": ["$usage.cache_read_tokens", "$token_counts.cache_read", 0]}
                },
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
                "total_input_tokens": 1,
                "total_output_tokens": 1,
                "cached_tokens_saved": 1,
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
    data, err = _get_json_dict()
    if err:
        return err
    span_id = data.get("span_id")
    if not isinstance(span_id, str) or not span_id.strip() or len(span_id) > 512:
        return jsonify({"error": "span_id must be a string (1-512 chars)"}), 400
    verdict = data.get("verdict")
    if not isinstance(verdict, str) or verdict not in REVIEW_VERDICTS:
        return jsonify({"error": "verdict must be one of confirmed|dismissed"}), 400
    note = data.get("note", "")
    if note is not None and not isinstance(note, str):
        return jsonify({"error": "note must be a string"}), 400
    note_str = str(note)[:500] if note is not None else ""
    res = DB.spans.update_one(
        {"_id": span_id},
        {"$set": {"evaluations.reviewed": {
            "verdict": verdict,
            "note": note_str,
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
    data, err = _get_json_dict()
    if err:
        return err
    workspace = data.get("workspace", "ws_banking")
    if not isinstance(workspace, str) or not workspace.strip() or len(workspace) > 512:
        return jsonify({"error": "workspace must be a string (1-512 chars)"}), 400
    doc = DB.budgets.find_one({"workspace_id": workspace})
    if doc is None:
        return jsonify({"error": "workspace not found"}), 404
    if not doc.get("circuit_breaker_open", False):
        return jsonify({"ok": False, "reason": "breaker is not open"}), 409
    DB.budgets.update_one({"workspace_id": workspace}, {"$set": {"circuit_breaker_open": False}})
    return jsonify({"ok": True, "workspace": workspace})


_CDC_METRICS: dict[str, Any] = {
    "total_events": 0,
    "last_event_at": None,
    "last_op": None,
    "stream_active": False,
    "started_at": datetime.now(timezone.utc).isoformat(),
}


def _event_stream():
    """SSE: Change Streams tren spans; fallback polling 2s khi khong co replica set."""
    global _CDC_METRICS
    yield "event: hello\ndata: {}\n\n"
    try:
        with DB.spans.watch(
            [{"$match": {"operationType": {"$in": ["insert", "update", "replace"]}}}],
            full_document="updateLookup",
        ) as stream:
            _CDC_METRICS["stream_active"] = True
            for change in stream:
                doc = change.get("fullDocument") or {}
                op = change.get("operationType")
                _CDC_METRICS["total_events"] += 1
                _CDC_METRICS["last_event_at"] = datetime.now(timezone.utc).isoformat()
                _CDC_METRICS["last_op"] = op
                payload = {"op": op, "_id": doc.get("_id", (change.get("documentKey") or {}).get("_id")),
                           "trace_id": doc.get("trace_id"), "status": (doc.get("status") or {}).get("code"),
                           "eval": (doc.get("evaluations") or {}).get("status")}
                yield f"event: span\ndata: {json.dumps(payload, default=str)}\n\n"
    except pymongo.errors.PyMongoError:
        _CDC_METRICS["stream_active"] = False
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


@app.get("/api/db/stats")
def api_db_stats():
    """Thong ke storage, WiredTiger compression va index sizes tren MongoDB (NoSQL)."""
    try:
        db_stats = DB.command("dbStats")
        spans_stats = DB.command("collStats", "spans")
        traces_stats = DB.command("collStats", "traces")

        data_size = db_stats.get("dataSize", 0)
        storage_size = db_stats.get("storageSize", 0)
        compression_ratio = round(data_size / storage_size, 2) if storage_size > 0 else 1.0

        return jsonify({
            "database": {
                "db": config.DB_NAME,
                "collections": db_stats.get("collections", 0),
                "objects": db_stats.get("objects", 0),
                "data_size_bytes": data_size,
                "storage_size_bytes": storage_size,
                "indexes": db_stats.get("indexes", 0),
                "index_size_bytes": db_stats.get("indexSize", 0),
                "compression_ratio": compression_ratio,
            },
            "spans": {
                "count": spans_stats.get("count", 0),
                "size_bytes": spans_stats.get("size", 0),
                "storage_size_bytes": spans_stats.get("storageSize", 0),
                "avg_obj_size_bytes": spans_stats.get("avgObjSize", 0),
                "index_sizes": spans_stats.get("indexSizes", {}),
                "total_index_size": spans_stats.get("totalIndexSize", 0),
            },
            "traces": {
                "count": traces_stats.get("count", 0),
                "size_bytes": traces_stats.get("size", 0),
                "storage_size_bytes": traces_stats.get("storageSize", 0),
                "index_sizes": traces_stats.get("indexSizes", {}),
            },
        })
    except Exception as exc:
        return jsonify({"error": str(exc)}), 500


@app.post("/api/db/explain")
def api_db_explain():
    """Chay explain('executionStats') so sanh co index (IXSCAN) vs quet toan bo (COLLSCAN)."""
    data, err = _get_json_dict()
    if err:
        return err
    q_type = data.get("query_type", "hallucination")
    if not isinstance(q_type, str) or q_type not in ("hallucination", "error", "workspace"):
        return jsonify({"error": "query_type must be one of hallucination|error|workspace"}), 400

    if q_type == "hallucination":
        filt = {"evaluations.hallucination.flag": True}
        coll = DB.spans
        idx_name = "idx_spans_hallucination_partial"
        desc = "Truy vấn tìm Spans bị gắn cờ Ảo giác (Partial Index)"
    elif q_type == "error":
        filt = {"status.code": {"$in": ["ERROR", "CIRCUIT_OPEN"]}}
        coll = DB.spans
        idx_name = "idx_spans_error_partial"
        desc = "Truy vấn tìm Spans lỗi / Circuit Open (Partial Index)"
    else:  # workspace
        workspace = data.get("workspace", "ws_banking")
        if not isinstance(workspace, str) or not workspace.strip() or len(workspace) > 512:
            return jsonify({"error": "workspace must be a string (1-512 chars)"}), 400
        filt = {"workspace_id": workspace}
        coll = DB.traces
        idx_name = "idx_traces_workspace_start_desc"
        desc = "Truy vấn lọc Traces theo Workspace & thời gian (Compound Index)"

    def extract_stats(exp):
        exec_stats = exp.get("executionStats") or {}
        stages = exec_stats.get("executionStages") or {}
        stage_name = stages.get("stage", "UNKNOWN")
        input_stage = stages.get("inputStage") or {}
        if input_stage.get("stage"):
            stage_name = f"{stage_name} -> {input_stage.get('stage')}"

        return {
            "stage": stage_name,
            "totalDocsExamined": exec_stats.get("totalDocsExamined", 0),
            "totalKeysExamined": exec_stats.get("totalKeysExamined", 0),
            "nReturned": exec_stats.get("nReturned", 0),
            "executionTimeMillis": exec_stats.get("executionTimeMillis", 0),
        }

    try:
        # 1. Chạy có dùng index bằng MongoDB command explain executionStats
        try:
            exp_indexed = DB.command(
                "explain",
                {"find": coll.name, "filter": filt, "hint": idx_name},
                verbosity="executionStats",
            )
            stats_indexed = extract_stats(exp_indexed)
            stats_indexed["indexUsed"] = idx_name
        except Exception:
            exp_indexed = DB.command(
                "explain",
                {"find": coll.name, "filter": filt},
                verbosity="executionStats",
            )
            stats_indexed = extract_stats(exp_indexed)
            stats_indexed["indexUsed"] = "default/auto"

        # 2. Chạy quét toàn bộ không index (COLLSCAN bằng hint {$natural: 1})
        exp_unindexed = DB.command(
            "explain",
            {"find": coll.name, "filter": filt, "hint": {"$natural": 1}},
            verbosity="executionStats",
        )
        stats_unindexed = extract_stats(exp_unindexed)
        stats_unindexed["indexUsed"] = "COLLSCAN ($natural: 1)"

        return jsonify({
            "ok": True,
            "query_type": q_type,
            "description": desc,
            "filter": filt,
            "indexed": stats_indexed,
            "unindexed": stats_unindexed,
            "improvement": {
                "docs_scanned_reduced": max(0, stats_unindexed["totalDocsExamined"] - stats_indexed["totalDocsExamined"]),
                "ratio": round(stats_unindexed["totalDocsExamined"] / max(1, stats_indexed["totalDocsExamined"]), 2),
            }
        })
    except Exception as exc:
        return jsonify({"error": str(exc)}), 500


@app.post("/api/db/validate-test")
def api_db_validate_test():
    """Sandbox kiem tra $jsonSchema validation: chap nhan doc hop le, bat ma loi 121 khi vi pham."""
    data, err = _get_json_dict()
    if err:
        return err
    sample_doc = data.get("document")

    if not sample_doc or not isinstance(sample_doc, dict):
        return jsonify({"error": "document is required as JSON object"}), 400

    fake_id = f"test_val_{uuid.uuid4().hex}"
    doc_to_test = dict(sample_doc)
    doc_to_test["_id"] = fake_id

    # Phân tích chuỗi ISO thành datetime (BSON Date) cho các trường thời gian
    for dt_field in ["start_time", "end_time", "created_at"]:
        val = doc_to_test.get(dt_field)
        if isinstance(val, str):
            try:
                doc_to_test[dt_field] = datetime.fromisoformat(val.replace("Z", "+00:00"))
            except Exception:
                pass

    try:
        with CLIENT.start_session() as session:
            session.start_transaction()
            try:
                DB.spans.insert_one(doc_to_test, session=session)
            finally:
                session.abort_transaction()
        return jsonify({
            "valid": True,
            "status": "VALID",
            "message": "Tài liệu vượt qua kiểm tra $jsonSchema strict trên MongoDB (Dữ liệu hoàn toàn hợp lệ)",
        })
    except pymongo.errors.OperationFailure as exc:
        if exc.code != 121:
            return jsonify({"error": str(exc)}), 500
        return jsonify({
            "valid": False,
            "status": "VALIDATION_FAILED",
            "error_code": exc.code,
            "error_name": "DocumentValidationFailure (Code 121)",
            "details": _jsonable(exc.details) if exc.details else str(exc),
            "message": str(exc),
        }), 422
    except Exception as exc:
        return jsonify({"error": str(exc)}), 500


@app.get("/api/db/cdc-stats")
def api_db_cdc_stats():
    """Thong ke Oplog Change Streams event metrics."""
    return jsonify({
        "cdc_metrics": _CDC_METRICS,
        "replica_set": "rs0",
        "stream_collection": "spans",
        "timestamp": datetime.now(timezone.utc).isoformat(),
    })


def _oc_base() -> str:
    """Base URL OpenCode server — doc MOI LAN (launcher dat env sau khi import)."""
    return os.getenv("OPENCODE_BASE_URL") or OC_BASE_URL_DEFAULT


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
    data, err = _get_json_dict()
    if err:
        return err
    session_id = data.get("session_id")
    if (not isinstance(session_id, str) or not session_id.strip() or len(session_id) > 512
            or any(ord(ch) < 32 or ord(ch) == 127 or ch in "/\\?#" for ch in session_id)):
        return jsonify({"error": "session_id must be a valid string (1-512 chars)"}), 400
    try:
        sessions = {s.get("id"): s for s in oc_collector._list_sessions(_oc_base()) if s.get("id")}
    except Exception as exc:
        return jsonify({"error": str(exc)[:300]}), 502
    if not sessions:
        return jsonify({"error": "no sessions available on server"}), 404
    if session_id != "latest" and session_id not in sessions:
        return jsonify({"error": "session not found on server"}), 404
    if session_id == "latest":
        session_id = max(sessions.values(), key=lambda s: (s.get("time") or {}).get("updated", 0))["id"]
    try:
        result = _ingest_session(str(session_id))
    except Exception as exc:
        return jsonify({"error": str(exc)[:300]}), 502
    DB["tracked"].update_one(
        {"_id": session_id},
        {"$set": {"trace_id": result["trace_id"],
                  "updated": (sessions[session_id].get("time") or {}).get("updated", 0),
                  "at": datetime.now(timezone.utc)},
         "$unset": {"ingest_error": "", "failed_updated": "", "retry_after": "", "failure_count": ""}},
        upsert=True,
    )
    return jsonify(_jsonable(result))


def _ingest_session(session_id: str) -> dict[str, Any]:
    """Ingest tron 1 session: collect + budget + cost + worker. Idempotent (upsert)."""
    trace_ids = oc_collector.collect(_oc_base(), session_id)
    if not trace_ids:
        return {
            "trace_id": "", "spans": 0, "llm": 0, "tool": 0,
            "computed_cost_usd": 0.0, "reported_cost_usd": 0.0,
            "priced_spans": 0, "unpriced_models": [],
            "worker_processed": 0, "hallucination_flags": 0,
        }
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
            if time.time() < doc.get("retry_after", 0):
                continue
            try:
                result = _ingest_session(sid)
            except Exception as exc:
                failures = min(doc.get("failure_count", 0) + 1, 7)
                DB["tracked"].update_one(
                    {"_id": sid},
                    {"$set": {"failed_updated": upd, "failure_count": failures,
                              "retry_after": time.time() + min(60 * 2 ** (failures - 1), 3600),
                              "ingest_error": str(exc)[:300]}},
                )
                continue
            DB["tracked"].update_one(
                {"_id": sid},
                {"$set": {"updated": upd, "trace_id": result["trace_id"],
                          "at": datetime.now(timezone.utc)},
                 "$unset": {"ingest_error": "", "failed_updated": "", "retry_after": "", "failure_count": ""}},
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
    if args.host.lower() not in LOOPBACK_HOSTS:
        parser.error("dashboard chi ho tro host loopback: localhost, 127.0.0.1, ::1")
    watcher = threading.Thread(target=oc_watch_loop, kwargs={"interval_s": args.watch_interval}, daemon=True)
    watcher.start()
    print(f"[dashboard] http://{args.host}:{args.port} (Ctrl+C de dung)")
    app.run(host=args.host, port=args.port, threaded=True)


if __name__ == "__main__":
    main()
