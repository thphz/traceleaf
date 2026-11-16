"""UTC materialized history, refreshed explicitly from the retained spans."""
from __future__ import annotations

import argparse
from datetime import date, datetime, timedelta, timezone
import json
from pathlib import Path
import statistics
import sys
import time
from typing import Any
from uuid import uuid4

from bson.decimal128 import Decimal128
from pymongo import MongoClient
from pymongo.errors import CollectionInvalid, OperationFailure

HISTORY_COLLECTION = "history_daily"
KINDS = ("LLM", "AGENT", "TOOL", "CHAIN", "RETRIEVER", "EMBEDDING")
DIMENSIONS = ("day", "workspace_id", "span_kind", "provider", "model", "evaluator_type", "evaluator_model")
COUNTERS = ("span_count", "llm_calls", "priced_span_count", "unpriced_span_count", "cost_usd", "input_tokens", "output_tokens", "cache_read_tokens", "cache_write_tokens", "reasoning_tokens", "evaluated_span_count", "flagged_span_count")
TOKENS = ("input_tokens", "output_tokens", "cache_read_tokens", "cache_write_tokens", "reasoning_tokens")


class HistorySchemaConflict(Exception):
    """The collection is not owned by this version of the history service."""


_string = {"bsonType": ["string", "null"]}
_dimensions = {"day": {"bsonType": "date"}, "span_kind": {"enum": list(KINDS)}, **{k: _string for k in DIMENSIONS if k not in ("day", "span_kind")}}
_counter_schema = {k: ({"bsonType": ["double", "int", "long", "decimal"]} if k == "cost_usd" else {"bsonType": ["int", "long"], "minimum": 0}) for k in COUNTERS}
VALIDATOR = {"$jsonSchema": {"description": "TraceLeaf history_daily v1", "oneOf": [
    {"bsonType": "object", "required": ["_id", "doc_type", *DIMENSIONS, *COUNTERS], "properties": {"_id": {"bsonType": "object", "required": list(DIMENSIONS), "properties": _dimensions}, "doc_type": {"enum": ["bucket"]}, **_dimensions, **_counter_schema}},
    {"bsonType": "object", "required": ["_id", "doc_type", "format_version", "scope", "refreshed_at"], "properties": {"_id": {"enum": ["metadata"]}, "doc_type": {"enum": ["metadata"]}, "format_version": {"enum": [1]}, "scope": {"enum": ["all_spans"]}, "refreshed_at": {"bsonType": "date"}}},
]}}


def _collection_exists(db) -> bool:
    info = next(db.list_collections(filter={"name": HISTORY_COLLECTION}), None)
    if info is None:
        return False
    options = info.get("options", {})
    if options.get("validator") != VALIDATOR or options.get("validationLevel") != "strict" or options.get("validationAction") != "error" or info.get("type") != "collection":
        raise HistorySchemaConflict()
    return True


def _ensure_collection(db) -> None:
    if _collection_exists(db):
        return
    try:
        db.create_collection(HISTORY_COLLECTION, validator=VALIDATOR, validationLevel="strict", validationAction="error")
    except CollectionInvalid:
        if not _collection_exists(db):
            raise
    except OperationFailure as exc:
        if exc.code != 48 or not _collection_exists(db):
            raise


def _nonempty(expr):
    return {"$cond": [{"$and": [{"$eq": [{"$type": expr}, "string"]}, {"$ne": [expr, ""]}]}, expr, None]}


def build_bucket_pipeline() -> list[dict[str, Any]]:
    evaluated = {"$and": [{"$eq": ["$evaluations.status", "completed"]}, {"$eq": [{"$type": "$evaluations.hallucination.flag"}, "bool"]}]}
    dims = {
        "day": {"$dateTrunc": {"date": "$start_time", "unit": "day", "timezone": "UTC"}},
        "workspace_id": _nonempty({"$arrayElemAt": ["$trace.workspace_id", 0]}),
        "span_kind": "$span_kind", "provider": _nonempty("$provider"),
        "model": {"$ifNull": [_nonempty("$model_config.response_model"), _nonempty("$model_config.request_model")]},
        "evaluator_type": _nonempty("$evaluations.hallucination.evaluator_type"),
        "evaluator_model": _nonempty("$evaluations.hallucination.model"),
    }
    group = {"_id": dims, "span_count": {"$sum": 1}, "llm_calls": {"$sum": {"$cond": [{"$eq": ["$span_kind", "LLM"]}, 1, 0]}},
             "priced_span_count": {"$sum": {"$cond": [{"$isNumber": "$cost_usd"}, 1, 0]}},
             "unpriced_span_count": {"$sum": {"$cond": [{"$isNumber": "$cost_usd"}, 0, 1]}},
             "cost_usd": {"$sum": {"$cond": [{"$isNumber": "$cost_usd"}, "$cost_usd", 0]}},
             "evaluated_span_count": {"$sum": {"$cond": [evaluated, 1, 0]}},
             "flagged_span_count": {"$sum": {"$cond": [{"$and": [evaluated, {"$eq": ["$evaluations.hallucination.flag", True]}]}, 1, 0]}},
             **{k: {"$sum": {"$ifNull": [f"$usage.{k}", 0]}} for k in TOKENS}}
    return [
        {"$project": {k: 1 for k in ("trace_id", "start_time", "span_kind", "provider", "model_config", "usage", "cost_usd", "evaluations")}},
        {"$lookup": {"from": "traces", "localField": "trace_id", "foreignField": "_id", "pipeline": [{"$project": {"workspace_id": 1}}, {"$limit": 1}], "as": "trace"}},
        {"$group": group},
        {"$set": {"doc_type": "bucket", **{k: f"$_id.{k}" for k in DIMENSIONS}}},
    ]


def _utc_iso(value: datetime) -> str:
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def rebuild_history(db) -> dict[str, Any]:
    started = time.perf_counter()
    refreshed = datetime.now(timezone.utc)
    refreshed = refreshed.replace(microsecond=(refreshed.microsecond // 1000) * 1000)
    _ensure_collection(db)
    metadata = {"_id": "metadata", "doc_type": "metadata", "format_version": 1, "scope": "all_spans", "refreshed_at": refreshed}
    cursor = db.aggregate([{"$documents": [metadata]}, {"$unionWith": {"coll": "spans", "pipeline": build_bucket_pipeline()}}, {"$out": HISTORY_COLLECTION}], allowDiskUse=True)
    try:
        for _ in cursor:
            pass
    finally:
        cursor.close()
    return {"ok": True, "refreshed_at": _utc_iso(refreshed), "duration_ms": (time.perf_counter() - started) * 1000}


def _group(identifier):
    return {"$group": {"_id": identifier, **{k: {"$sum": f"${k}"} for k in COUNTERS}}}


def _number(value):
    return float(value.to_decimal()) if isinstance(value, Decimal128) else float(value)


def _metrics(row):
    result = {k: (round(_number(row.get(k, 0)), 5) if k == "cost_usd" else int(row.get(k, 0))) for k in COUNTERS}
    result["cache_hit_ratio"] = result["cache_read_tokens"] / result["input_tokens"] if result["input_tokens"] else None
    return result


def read_history(db, *, from_date: date | None = None, to_date: date | None = None, workspace: str | None = None, kind: str | None = None, provider: str | None = None, model: str | None = None) -> dict[str, Any]:
    filters = {"from": from_date.isoformat() if from_date else None, "to": to_date.isoformat() if to_date else None, "workspace": workspace, "kind": kind, "provider": provider, "model": model}
    result = {"status": "never_refreshed", "scope": "all_spans", "timezone": "UTC", "refreshed_at": None, "available_range": None, "filters": filters, "options": {"workspaces": [], "kinds": [], "providers": [], "models": []}, "summary": _metrics({}), "daily": [], "breakdown": [], "quality": []}
    if not _collection_exists(db):
        return result
    match = {"doc_type": "bucket"}
    for key, value in (("workspace_id", workspace), ("span_kind", kind), ("provider", provider), ("model", model)):
        if value:
            match[key] = value
    if from_date or to_date:
        match["day"] = {}
        if from_date:
            match["day"]["$gte"] = datetime.combine(from_date, datetime.min.time(), timezone.utc)
        if to_date:
            match["day"]["$lt"] = datetime.combine(to_date + timedelta(days=1), datetime.min.time(), timezone.utc)
    bucket = {"$match": {"doc_type": "bucket"}}
    selected = {"$match": match}
    breakdown_dims = ("workspace_id", "span_kind", "provider", "model")
    facets = {
        "metadata": [{"$match": {"doc_type": "metadata"}}, {"$limit": 1}],
        "bounds": [bucket, {"$group": {"_id": None, "from": {"$min": "$day"}, "to": {"$max": "$day"}}}],
        "options": [bucket, {"$group": {"_id": None, **{k: {"$addToSet": f"${k}"} for k in breakdown_dims}}}],
        "summary": [selected, _group(None)],
        "daily": [selected, _group("$day"), {"$sort": {"_id": 1}}],
        "breakdown": [selected, _group({k: f"${k}" for k in breakdown_dims}), {"$sort": {"cost_usd": -1, **{f"_id.{k}": 1 for k in breakdown_dims}}}],
        "quality": [selected, _group({k: f"${k}" for k in ("evaluator_type", "evaluator_model")}), {"$match": {"evaluated_span_count": {"$gt": 0}}}, {"$sort": {"_id.evaluator_type": 1, "_id.evaluator_model": 1}}],
    }
    cursor = db[HISTORY_COLLECTION].aggregate([{"$facet": facets}])
    try:
        data = next(cursor, {})
    finally:
        cursor.close()
    if not data.get("metadata"):
        return result
    metadata = data["metadata"][0]
    if metadata.get("format_version") != 1 or metadata.get("scope") != "all_spans":
        raise HistorySchemaConflict()
    result.update(status="ready", refreshed_at=_utc_iso(metadata["refreshed_at"]))
    if data["bounds"]:
        bounds = data["bounds"][0]
        result["available_range"] = {k: bounds[k].date().isoformat() for k in ("from", "to")}
        if not from_date and not to_date:
            result["filters"]["from"] = result["available_range"]["from"]
            result["filters"]["to"] = result["available_range"]["to"]
    opts = data["options"][0] if data["options"] else {}
    for target, source in (("workspaces", "workspace_id"), ("kinds", "span_kind"), ("providers", "provider"), ("models", "model")):
        result["options"][target] = sorted(v for v in opts.get(source, []) if v)
    result["summary"] = _metrics(data["summary"][0] if data["summary"] else {})
    result["daily"] = [{"day": row["_id"].date().isoformat(), **_metrics(row)} for row in data["daily"]]
    result["breakdown"] = [{**row["_id"], **_metrics(row)} for row in data["breakdown"]]
    result["quality"] = [{**row["_id"], "evaluated_span_count": row["evaluated_span_count"], "flagged_span_count": row["flagged_span_count"], "flagged_ratio": row["flagged_span_count"] / row["evaluated_span_count"]} for row in data["quality"]]
    return result


def _seed_benchmark(db, copies: int) -> None:
    base = datetime(2026, 9, 30, 23, 59, 59, tzinfo=timezone.utc)
    spans, traces = [], []
    specs = [
        (0, "LLM", "openai", "model-a", 0.00753, (2100, 420, 1536), ("nli_classifier", "mock-nli-v1", False)),
        (1, "LLM", "openai", "model-a", None, (900, 100, 0), None),
        (2, "TOOL", None, None, 0.002, None, ("custom", "mock-tool", True)),
        (10801, "LLM", "openrouter", "model-b", 0.01, (1000, 200, 500), ("typesafe", "jev", True)),
        (14401, "AGENT", None, None, 0, None, None),
    ]
    for i in range(copies):
        a, b = f"tr_{i}_a", f"tr_{i}_b"
        traces.extend([{"_id": a, "workspace_id": "ws_history_a", "start_time": base, "status": "success", "total_cost_usd": 0.00953}, {"_id": b, "workspace_id": "ws_history_b", "start_time": base + timedelta(seconds=10801), "status": "success", "total_cost_usd": 0.01}])
        for j, (seconds, kind, provider, model, cost, usage, evaluation) in enumerate(specs):
            span = {"_id": f"s{i}_{j}", "trace_id": a if j < 3 else b if j == 3 else f"missing_{i}", "start_time": base + timedelta(seconds=seconds), "span_kind": kind, "operation_name": {"LLM": "chat", "TOOL": "execute_tool", "AGENT": "invoke_agent"}[kind], "status": {"code": "OK"}, "cost_usd": cost}
            if provider:
                span.update(provider=provider, model_config={"response_model": model})
            if usage:
                span["usage"] = dict(zip(("input_tokens", "output_tokens", "cache_read_tokens"), usage))
            if evaluation:
                span["evaluations"] = {"status": "completed", "hallucination": dict(zip(("evaluator_type", "model", "flag"), evaluation))}
            spans.append(span)
        if len(spans) >= 1000:
            db.traces.insert_many(traces)
            db.spans.insert_many(spans)
            traces, spans = [], []
    if spans:
        db.traces.insert_many(traces)
        db.spans.insert_many(spans)


def _timed_read(fn):
    start = time.perf_counter()
    rows = list(fn())
    return rows, (time.perf_counter() - start) * 1000


def _compare_buckets(raw, materialized):
    def keyed(rows):
        return {tuple(row.get(k) for k in DIMENSIONS): row for row in rows}
    left, right = keyed(raw), keyed(materialized)
    equal = left.keys() == right.keys() and len(left) == len(raw) and len(right) == len(materialized)
    difference = 0.0
    for key in left.keys() & right.keys():
        a, b = left[key], right[key]
        equal = equal and all(a[k] == b[k] for k in COUNTERS if k != "cost_usd")
        difference = max(difference, abs(_number(a["cost_usd"]) - _number(b["cost_usd"])))
    return equal and difference < 1e-6, difference


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Benchmark materialized history in temporary databases")
    parser.add_argument("--benchmark", action="store_true", required=True)
    parser.add_argument("--output", required=True)
    args = parser.parse_args(argv)
    from src import config

    client = MongoClient(config.MONGO_URI, serverSelectionTimeoutMS=2000)
    try:
        version = client.server_info()["version"]
        scales = []
        for count in (1000, 10000):
            name = "traceleaf_history_bench_" + uuid4().hex
            assert name.startswith("traceleaf_history_bench_") and name != config.DB_NAME
            db = client[name]
            try:
                _seed_benchmark(db, count // 5)
                start = time.perf_counter()
                rebuild_history(db)
                build_ms = (time.perf_counter() - start) * 1000
                raw_read = lambda: db.spans.aggregate(build_bucket_pipeline(), allowDiskUse=True)
                materialized_read = lambda: db[HISTORY_COLLECTION].find({"doc_type": "bucket"})
                _timed_read(raw_read)
                _timed_read(materialized_read)
                raw_times, materialized_times = [], []
                for _ in range(5):
                    raw, elapsed = _timed_read(raw_read)
                    raw_times.append(elapsed)
                    materialized, elapsed = _timed_read(materialized_read)
                    materialized_times.append(elapsed)
                equal, difference = _compare_buckets(raw, materialized)
                scales.append({"source_span_count": count, "bucket_count": len(materialized), "build_ms": build_ms, "raw_read_median_ms": statistics.median(raw_times), "materialized_read_median_ms": statistics.median(materialized_times), "checks": {"business_equal": equal, "cost_difference": difference}})
            finally:
                client.drop_database(name)
        output = Path(args.output)
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(json.dumps({"seed": config.RANDOM_SEED, "mongodb_version": version, "scope": "all_spans", "scales": scales}, indent=2), encoding="utf-8")
        return 0 if all(scale["checks"]["business_equal"] for scale in scales) else 1
    except Exception:
        print("History benchmark failed; check MongoDB availability and output path.", file=sys.stderr)
        return 1
    finally:
        client.close()


if __name__ == "__main__":
    raise SystemExit(main())
