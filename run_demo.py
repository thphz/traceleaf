"""TraceLeaf End-to-End Demo Orchestrator (P6).

Dieu phoi 10 buoc demo theo dac ta docs/ke-hoach-trien-khai-code.md §5.9:
  1. reset + init + seed (mongosh hoac fallback pymongo)
  2. Khoi eval worker o thread con; simulator.generate(200)
  3. cost_engine duyet span pending -> cap nhat cost_usd; in 5 trace dat nhat
  4. Budget: in timeline canh bao 50/80/100 + bang chung khong lap
  5. Circuit breaker: in trace agent_loop bi chan o span nao
  6. Worker: in so span completed, danh sach trace has_hallucination: true
  7. Aggregation: in bang P50/P95/P99 + cost theo model ($percentile t-digest)
  8. Index before/after: in bang so sanh explain()
  9. Tong ket: checklist PASS/FAIL tung ky vong (DoD)
  10. Collector OpenCode (demo live tuy chon, bo qua neu khong co server)
"""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
import os
import shutil
import subprocess
import sys
# Cấu hình stdout/stderr sang UTF-8 để tránh lỗi charmap encoding trên Windows console (cp1252)
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
import threading
import time
from uuid import uuid4
from typing import Any

from pymongo import MongoClient
import pymongo.database
import pymongo.errors

from src import budget_alert
from src import config
from src import cost_engine
from src import eval_worker
from src import opencode_collector
from src import simulator

CLIENT: MongoClient = MongoClient(config.MONGO_URI)
DB: pymongo.database.Database = CLIENT[config.DB_NAME]
RESULTS_DIR = "results"


def _save_sample(filename: str, data: Any) -> None:
    """Luu ket qua mau vao results/*.sample.json tuan thu quy uoc .gitignore."""
    os.makedirs(RESULTS_DIR, exist_ok=True)
    filepath = os.path.join(RESULTS_DIR, filename)
    with open(filepath, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, default=str)


def step_1_init() -> dict[str, Any]:
    """Buoc 1: reset + init collections strict validator + seed du lieu nen."""
    print("\n" + "=" * 70)
    print("BUOC 1: KHOI TAO DATABASE & SEED DU LIEU NEN (P1)")
    print("=" * 70)

    mongosh_bin = shutil.which("mongosh")
    if mongosh_bin:
        print(f"[step 1] Tim thay mongosh tai: {mongosh_bin}")
        for script in ["mongo/00_reset.js", "mongo/01_collections.js", "mongo/03_seed.js"]:
            cmd = [mongosh_bin, config.MONGO_URI, script]
            print(f"[step 1] Chay {script}...")
            subprocess.run(cmd, check=True)
    else:
        print("[step 1] Khong tim thay mongosh tren he thong. Chay fallback truc tiep qua pymongo...")
        # 1. Đặt lại cơ sở dữ liệu
        CLIENT.drop_database(config.DB_NAME)
        print(f"[step 1] Da drop database '{config.DB_NAME}'.")

        # 2. Tạo collection và validator nghiêm ngặt
        spans_validator = {
            "$jsonSchema": {
                "required": ["_id", "trace_id", "span_kind", "operation_name", "start_time", "status"],
                "properties": {
                    "trace_id": {"bsonType": "string"},
                    "parent_span_id": {"bsonType": ["string", "null"]},
                    "span_kind": {"enum": ["LLM", "AGENT", "TOOL", "CHAIN", "RETRIEVER", "EMBEDDING"]},
                    "operation_name": {"enum": ["invoke_agent", "chat", "retrieval", "execute_tool"]},
                    "start_time": {"bsonType": "date"},
                    "end_time": {"bsonType": "date"},
                    "duration_ms": {"bsonType": "int", "minimum": 0},
                    "provider": {"bsonType": "string"},
                    "model_config": {"bsonType": "object"},
                    "latency_metrics": {"bsonType": "object"},
                    "usage": {
                        "bsonType": "object",
                        "required": ["input_tokens", "output_tokens"],
                        "properties": {
                            "input_tokens": {"bsonType": "int", "minimum": 0},
                            "output_tokens": {"bsonType": "int", "minimum": 0},
                            "cache_read_tokens": {"bsonType": "int", "minimum": 0},
                            "cache_write_tokens": {"bsonType": "int", "minimum": 0},
                            "reasoning_tokens": {"bsonType": "int", "minimum": 0},
                        },
                    },
                    "cost_usd": {"bsonType": ["double", "int", "null"]},
                    "io": {"bsonType": "object"},
                    "evaluations": {"bsonType": "object"},
                    "status": {
                        "bsonType": "object",
                        "required": ["code"],
                        "properties": {
                            "code": {"enum": ["OK", "ERROR", "CIRCUIT_OPEN"]},
                        },
                    },
                    "tags": {"bsonType": "array", "items": {"bsonType": "string"}},
                    "created_at": {"bsonType": "date"},
                },
            }
        }

        traces_validator = {
            "$jsonSchema": {
                "required": ["workspace_id", "start_time", "status", "total_cost_usd"],
                "properties": {
                    "workspace_id": {"bsonType": "string"},
                    "project_id": {"bsonType": "string"},
                    "conversation_id": {"bsonType": "string"},
                    "session_id": {"bsonType": "string"},
                    "user_id": {"bsonType": "string"},
                    "start_time": {"bsonType": "date"},
                    "end_time": {"bsonType": "date"},
                    "duration_ms": {"bsonType": "int", "minimum": 0},
                    "status": {"bsonType": "string"},
                    "root_span_id": {"bsonType": "string"},
                    "total_tokens": {
                        "bsonType": "object",
                        "properties": {
                            "input": {"bsonType": "int", "minimum": 0},
                            "output": {"bsonType": "int", "minimum": 0},
                            "cache_read": {"bsonType": "int", "minimum": 0},
                            "cache_write": {"bsonType": "int", "minimum": 0},
                            "reasoning": {"bsonType": "int", "minimum": 0},
                        },
                    },
                    "total_cost_usd": {"bsonType": ["double", "int"]},
                    "has_error": {"bsonType": "bool"},
                    "has_hallucination": {"bsonType": "bool"},
                    "tags": {"bsonType": "array", "items": {"bsonType": "string"}},
                    "created_at": {"bsonType": "date"},
                },
            }
        }

        pricing_validator = {
            "$jsonSchema": {
                "required": ["provider", "model_pattern", "effective_from", "rates"],
                "properties": {
                    "provider": {"bsonType": "string"},
                    "model_pattern": {"bsonType": "string"},
                    "effective_from": {"bsonType": "date"},
                    "effective_to": {"bsonType": ["date", "null"]},
                    "unit": {"enum": ["USD_PER_1M_TOKENS"]},
                    "rates": {
                        "bsonType": "object",
                        "required": ["uncached_input", "cache_read_input", "cache_write_input", "standard_output", "reasoning_output"],
                        "properties": {
                            "uncached_input": {"bsonType": "number"},
                            "cache_read_input": {"bsonType": "number"},
                            "cache_write_input": {"bsonType": "number"},
                            "standard_output": {"bsonType": "number"},
                            "reasoning_output": {"bsonType": "number"},
                        },
                    },
                },
            }
        }

        budgets_validator = {
            "$jsonSchema": {
                "required": ["workspace_id", "budget_limit_usd", "current_spend_usd"],
                "properties": {
                    "workspace_id": {"bsonType": "string"},
                    "budget_limit_usd": {"bsonType": ["double", "int"]},
                    "current_spend_usd": {"bsonType": ["double", "int"]},
                    "cycle_start": {"bsonType": ["date", "null"]},
                    "cycle_end": {"bsonType": ["date", "null"]},
                    "alert_thresholds": {"bsonType": "array", "items": {"bsonType": ["double", "int"]}},
                    "triggered": {"bsonType": "array"},
                    "circuit_breaker_open": {"bsonType": "bool"},
                },
            }
        }

        for name, val in [
            ("spans", spans_validator),
            ("traces", traces_validator),
            ("model_pricing", pricing_validator),
            ("budgets", budgets_validator),
        ]:
            DB.create_collection(name, validator=val, validationLevel="strict", validationAction="error")
            print(f"[step 1] Tao collection '{name}' kem strict validator.")

        # 3. Tạo dữ liệu ban đầu
        # Bảng giá: 2 kỳ gpt-4o + 1 kỳ glm-5.3-flash
        DB.model_pricing.insert_many([
            {
                "_id": "price_openai_gpt4o_q2",
                "provider": "openai",
                "model_pattern": "^gpt-4o-2024-08-06$",
                "effective_from": datetime(2026, 7, 1, tzinfo=timezone.utc),
                "effective_to": datetime(2026, 10, 1, tzinfo=timezone.utc),
                "unit": "USD_PER_1M_TOKENS",
                "rates": {
                    "uncached_input": 3.00,
                    "cache_read_input": 1.50,
                    "cache_write_input": 3.75,
                    "standard_output": 12.00,
                    "reasoning_output": 12.00,
                },
            },
            {
                "_id": "price_openai_gpt4o_q3",
                "provider": "openai",
                "model_pattern": "^gpt-4o-2024-08-06$",
                "effective_from": datetime(2026, 10, 1, tzinfo=timezone.utc),
                "effective_to": None,
                "unit": "USD_PER_1M_TOKENS",
                "rates": {
                    "uncached_input": 2.50,
                    "cache_read_input": 1.25,
                    "cache_write_input": 2.50,
                    "standard_output": 10.00,
                    "reasoning_output": 10.00,
                },
            },
            {
                "_id": "price_zai_glm53flash_202610",
                "provider": "zai",
                "model_pattern": "glm-5\\.3-flash",
                "effective_from": datetime(2026, 10, 12, tzinfo=timezone.utc),
                "effective_to": None,
                "unit": "USD_PER_1M_TOKENS",
                "rates": {
                    "uncached_input": 0.15,
                    "cache_read_input": 0.03,
                    "cache_write_input": 0.15,
                    "standard_output": 0.50,
                    "reasoning_output": 0.50,
                },
            },
            # Seed OR 15/10/2026: giá kênh OpenRouter (đồng bộ mongo/03_seed.js,
            # trường thiếu giả định: cache_write = uncached, reasoning = output)
            {
                "_id": "price_or_deepseek_v41flash_202610",
                "provider": "openrouter",
                "model_pattern": "^deepseek/deepseek-v4\\.1-flash$",
                "effective_from": datetime(2026, 10, 15, tzinfo=timezone.utc),
                "effective_to": None,
                "unit": "USD_PER_1M_TOKENS",
                "source": "openrouter /api/v1/models 2026-10-15",
                "rates": {
                    "uncached_input": 0.01584,
                    "cache_read_input": 0.0054,
                    "cache_write_input": 0.01584,
                    "standard_output": 0.891,
                    "reasoning_output": 0.891,
                },
            },
            {
                "_id": "price_or_musespark13_202610",
                "provider": "openrouter",
                "model_pattern": "muse-spark-1\\.3-contributor",
                "effective_from": datetime(2026, 10, 15, tzinfo=timezone.utc),
                "effective_to": None,
                "unit": "USD_PER_1M_TOKENS",
                "source": "openrouter /api/v1/models 2026-10-15",
                "rates": {
                    "uncached_input": 0.10,
                    "cache_read_input": 0.002,
                    "cache_write_input": 0.10,
                    "standard_output": 0.20,
                    "reasoning_output": 0.20,
                },
            },
            {
                "_id": "price_or_gemini38flash_202610",
                "provider": "openrouter",
                "model_pattern": "gemini-3\\.8-flash",
                "effective_from": datetime(2026, 10, 15, tzinfo=timezone.utc),
                "effective_to": None,
                "unit": "USD_PER_1M_TOKENS",
                "source": "openrouter /api/v1/models 2026-10-15",
                "rates": {
                    "uncached_input": 0.75,
                    "cache_read_input": 0.075,
                    "cache_write_input": 0.0416667,
                    "standard_output": 3.75,
                    "reasoning_output": 3.75,
                },
            },
            {
                "_id": "price_or_glm53flash_202610",
                "provider": "openrouter",
                "model_pattern": "glm-5\\.3-flash",
                "effective_from": datetime(2026, 10, 15, tzinfo=timezone.utc),
                "effective_to": None,
                "unit": "USD_PER_1M_TOKENS",
                "source": "openrouter /api/v1/models 2026-10-15",
                "rates": {
                    "uncached_input": 0.036,
                    "cache_read_input": 0.01125,
                    "cache_write_input": 0.036,
                    "standard_output": 0.90,
                    "reasoning_output": 0.90,
                },
            },
        ])

        # Budget ws_banking 5.0 USD
        DB.budgets.insert_one({
            "workspace_id": "ws_banking",
            "budget_limit_usd": config.BUDGET_LIMIT_USD,
            "current_spend_usd": 0.0,
            "cycle_start": None,
            "cycle_end": None,
            "alert_thresholds": list(config.ALERT_THRESHOLDS),
            "triggered": [],
            "circuit_breaker_open": False,
        })

        # 1 trace tĩnh banking + 2 spans
        t0 = datetime(2026, 10, 6, 8, 15, 30, tzinfo=timezone.utc)
        DB.traces.insert_one({
            "_id": "tr_seed_banking",
            "workspace_id": "ws_banking",
            "project_id": "wealth_management_agent",
            "conversation_id": "conv_4455667788",
            "session_id": "sess_9988771122",
            "user_id": "usr_banking_1092",
            "start_time": t0,
            "end_time": datetime(2026, 10, 6, 8, 15, 34, 820000, tzinfo=timezone.utc),
            "duration_ms": 4820,
            "status": "success",
            "root_span_id": "sp_seed_banking_root",
            "total_tokens": {"input": 0, "output": 0, "cache_read": 0, "cache_write": 0, "reasoning": 0},
            "total_cost_usd": 0.0,
            "has_error": False,
            "has_hallucination": False,
            "tags": ["production", "vip_customer"],
            "created_at": t0,
        })

        DB.spans.insert_many([
            {
                "_id": "sp_seed_banking_root",
                "trace_id": "tr_seed_banking",
                "parent_span_id": None,
                "name": "invoke_agent",
                "span_kind": "AGENT",
                "operation_name": "invoke_agent",
                "start_time": t0,
                "end_time": datetime(2026, 10, 6, 8, 15, 34, 820000, tzinfo=timezone.utc),
                "duration_ms": 4820,
                "cost_usd": None,
                "evaluations": {"status": "pending"},
                "status": {"code": "OK"},
                "tags": ["production", "vip_customer"],
                "created_at": t0,
            },
            {
                "_id": "sp_seed_banking_llm",
                "trace_id": "tr_seed_banking",
                "parent_span_id": "sp_seed_banking_root",
                "name": "chat gpt-4o",
                "span_kind": "LLM",
                "operation_name": "chat",
                "provider": "openai",
                "start_time": datetime(2026, 10, 6, 8, 15, 31, 100000, tzinfo=timezone.utc),
                "end_time": datetime(2026, 10, 6, 8, 15, 33, 750000, tzinfo=timezone.utc),
                "duration_ms": 2650,
                "latency_metrics": {"ttft_ms": 285, "total_ms": 2650},
                "model_config": {
                    "request_model": "gpt-4o-2024-08-06",
                    "response_model": "gpt-4o-2024-08-06",
                    "temperature": 0.1,
                    "top_p": 0.95,
                    "max_tokens": 1500,
                },
                "usage": {
                    "input_tokens": 2100,
                    "output_tokens": 420,
                    "cache_read_tokens": 1536,
                    "cache_write_tokens": 0,
                    "reasoning_tokens": 0,
                },
                "cost_usd": None,
                "io": {
                    "input": {
                        "messages": [
                            {"role": "system", "content": "You are a professional financial assistant."},
                            {"role": "user", "content": "Analyze the liquidity ratio for client portfolio 889."},
                        ]
                    },
                    "output": {
                        "finish_reasons": ["stop"],
                        "content": "Client portfolio 889 maintains an optimal quick ratio of 1.45.",
                        "tool_calls": [],
                    },
                },
                "evaluations": {"status": "pending"},
                "status": {"code": "OK"},
                "tags": ["production", "vip_customer"],
                "created_at": datetime(2026, 10, 6, 8, 15, 31, 100000, tzinfo=timezone.utc),
            },
        ])

    pricing_count = DB.model_pricing.count_documents({})
    budget_doc = DB.budgets.find_one({"workspace_id": "ws_banking"})
    trace_count = DB.traces.count_documents({})
    span_count = DB.spans.count_documents({})

    print(f"[step 1] Ket qua: 4 collections san sang.")
    print(f"         - model_pricing: {pricing_count} ban ghi (ky vong: 7 = 2 gpt-4o + 1 glm z.ai + 4 openrouter)")
    print(f"         - budgets: workspace {budget_doc.get('workspace_id')}, limit {budget_doc.get('budget_limit_usd')} USD")
    print(f"         - traces / spans khoi tao: {trace_count} trace, {span_count} spans")

    res = {
        "step": 1,
        "pricing_count": pricing_count,
        "budget_limit_usd": budget_doc.get("budget_limit_usd") if budget_doc else None,
        "initial_traces": trace_count,
        "initial_spans": span_count,
    }
    _save_sample("step1_seed.sample.json", res)
    return res


def step_2_simulate(num_traces: int = 200, seed: int = config.RANDOM_SEED) -> dict[str, Any]:
    """Buoc 2: khoi eval_worker o thread con + chay simulator sinh du lieu."""
    print("\n" + "=" * 70)
    print(f"BUOC 2: KHOI DONG WORKER & SINH {num_traces} TRACES MO PHONG (P2 + P4b)")
    print("=" * 70)

    # Khởi động eval_worker trong background thread
    worker_stop_event = threading.Event()

    def _worker_bg():
        try:
            eval_worker.run(poll=True, seed=seed)
        except Exception as e:
            # In nếu lỗi
            pass

    t = threading.Thread(target=_worker_bg, daemon=True)
    t.start()
    print("[step 2] Eval worker background thread da khoi dong.")

    print(f"[step 2] Chay simulator.generate({num_traces}, seed={seed})...")
    trace_ids = simulator.generate(num_traces, seed=seed)

    total_traces = DB.traces.count_documents({})
    total_spans = DB.spans.count_documents({})

    agent_loop_trace = DB.traces.find_one({"tags": "agent_loop"})
    agent_loop_spans = 0
    if agent_loop_trace:
        agent_loop_spans = DB.spans.count_documents({"trace_id": agent_loop_trace["_id"]})

    print(f"[step 2] Da sinh {len(trace_ids)} traces mo phong.")
    print(f"         - Tong so traces trong DB: {total_traces}")
    print(f"         - Tong so spans trong DB: {total_spans}")
    print(f"         - Ca agent_loop co dung: {agent_loop_spans} spans (ky vong: 60)")

    res = {
        "step": 2,
        "generated_traces": len(trace_ids),
        "total_traces": total_traces,
        "total_spans": total_spans,
        "agent_loop_spans": agent_loop_spans,
    }
    _save_sample("step2_sim.sample.json", res)
    return res


def step_3_cost_engine() -> dict[str, Any]:
    """Buoc 3: cost_engine duyet tat ca spans pending -> cap nhat cost_usd; in top 5 trace dat nhat."""
    print("\n" + "=" * 70)
    print("BUOC 3: COST ENGINE TINH CHI PHI & DONG BO TRACES (P3)")
    print("=" * 70)

    print("[step 3] Chay cost_engine.process_all()...")
    summary = cost_engine.process_all()
    print(f"[step 3] Da xu ly {summary.get('processed')} spans.")

    # Lấy top 5 trace đắt nhất
    top_traces = list(
        DB.traces.find({}, {"_id": 1, "workspace_id": 1, "total_cost_usd": 1, "duration_ms": 1, "tags": 1})
        .sort("total_cost_usd", -1)
        .limit(5)
    )

    print("\n[step 3] Top 5 trace dat nhat:")
    for idx, tr in enumerate(top_traces, 1):
        print(f"  {idx}. Trace {tr['_id']} | Workspace: {tr.get('workspace_id')} | Cost: {tr.get('total_cost_usd'):.5f} USD | Duration: {tr.get('duration_ms')}ms | Tags: {tr.get('tags')}")

    # Kiểm tra bất biến: SUM(spans) == trace.total_cost_usd
    invariant_passed = True
    mismatches = 0
    all_traces = list(DB.traces.find({}, {"_id": 1, "total_cost_usd": 1}))
    for tr in all_traces:
        pipeline = [
            {"$match": {"trace_id": tr["_id"], "cost_usd": {"$ne": None}}},
            {"$group": {"_id": None, "total": {"$sum": "$cost_usd"}}},
        ]
        agg = list(DB.spans.aggregate(pipeline))
        span_sum = round(agg[0]["total"], 5) if agg else 0.0
        trace_total = round(tr.get("total_cost_usd", 0.0), 5)
        if abs(span_sum - trace_total) > 1e-6:
            invariant_passed = False
            mismatches += 1

    print(f"\n[step 3] Invariant SUM(span.cost_usd) == trace.total_cost_usd: {'PASS' if invariant_passed else 'FAIL'} (mismatches: {mismatches})")

    res = {
        "step": 3,
        "processed_spans": summary.get("processed"),
        "top_5_traces": top_traces,
        "invariant_sum_span_equals_trace": invariant_passed,
    }
    _save_sample("step3_top_cost.sample.json", res)
    return res


def step_4_budget_alerts() -> dict[str, Any]:
    """Buoc 4: in timeline canh bao budget 50/80/100 va bang chung khong lap."""
    print("\n" + "=" * 70)
    print("BUOC 4: QUAN TRI NGAN SACH 3 TANG & TIMELINE CANH BAO (P4a)")
    print("=" * 70)

    budget_doc = DB.budgets.find_one({"workspace_id": "ws_banking"})
    current_spend = budget_doc.get("current_spend_usd", 0.0) if budget_doc else 0.0
    limit = budget_doc.get("budget_limit_usd", 5.0) if budget_doc else 5.0
    triggered = budget_doc.get("triggered", []) if budget_doc else []
    alerts = list(DB.alerts.find({"workspace_id": "ws_banking"}).sort("at", 1))

    print(f"[step 4] Workspace ws_banking: spend {current_spend:.5f} / {limit:.2f} USD")
    print(f"[step 4] Cac moc da ban (triggered): {triggered}")
    print(f"[step 4] Timeline alerts ({len(alerts)} su kien):")
    for a in alerts:
        print(f"  - [{a.get('level')}] ratio={a.get('ratio'):.2f} spend={a.get('spend_usd')} USD: {a.get('message')}")
    # Kiểm tra tính không lặp: mỗi level chỉ bắn 1 lần
    levels = [a.get("level") for a in alerts]
    no_duplicates = len(levels) == len(set(levels))
    print(f"[step 4] Bang chung khong lap (unique alerts): {'PASS' if no_duplicates else 'FAIL'}")

    res = {
        "step": 4,
        "workspace_id": "ws_banking",
        "current_spend_usd": current_spend,
        "budget_limit_usd": limit,
        "triggered_levels": triggered,
        "alerts_count": len(alerts),
        "no_duplicate_alerts": no_duplicates,
        "alerts": alerts,
    }
    _save_sample("step4_budget.sample.json", res)
    return res


def step_5_circuit_breaker() -> dict[str, Any]:
    """Buoc 5: in chi tiet ca agent_loop va diem ngat circuit breaker."""
    print("\n" + "=" * 70)
    print("BUOC 5: CIRCUIT BREAKER CHIEU DONG - CA AGENT LOOP (P4a + P2)")
    print("=" * 70)

    agent_loop_trace = DB.traces.find_one({"tags": "agent_loop"})
    if not agent_loop_trace:
        print("[step 5] FAIL: Khong tim thay trace agent_loop!")
        return {"step": 5, "found": False}

    trace_id = agent_loop_trace["_id"]
    spans = list(DB.spans.find({"trace_id": trace_id}).sort("start_time", 1))

    total_spans = len(spans)
    ok_spans = [s for s in spans if s.get("status", {}).get("code") == "OK"]
    cb_spans = [s for s in spans if s.get("status", {}).get("code") == "CIRCUIT_OPEN"]

    print(f"[step 5] Trace agent_loop: {trace_id}")
    print(f"         - Status trace: {agent_loop_trace.get('status')} (ky vong: circuit_open)")
    print(f"         - Tong so spans: {total_spans} (ky vong: 60)")
    print(f"         - So spans OK: {len(ok_spans)} (ky vong: 50)")
    print(f"         - So spans CIRCUIT_OPEN: {len(cb_spans)} (ky vong: 10)")

    first_cb_span = cb_spans[0] if cb_spans else None
    blocked_at = spans.index(first_cb_span) + 1 if first_cb_span else None
    print(f"[step 5] Circuit breaker ngat tai span thu: #{blocked_at} (span ID: {first_cb_span.get('_id') if first_cb_span else 'N/A'})")

    res = {
        "step": 5,
        "trace_id": trace_id,
        "trace_status": agent_loop_trace.get("status"),
        "total_spans": total_spans,
        "ok_spans_count": len(ok_spans),
        "circuit_open_spans_count": len(cb_spans),
        "blocked_at_span_index": blocked_at,
    }
    _save_sample("step5_circuit_breaker.sample.json", res)
    return res


def step_6_eval_worker() -> dict[str, Any]:
    """Buoc 6: worker hoan tat cham diem, in danh sach trace has_hallucination: true."""
    print("\n" + "=" * 70)
    print("BUOC 6: HOAN TAT DANH GIA AO GIAC BAT DONG BO (P4b)")
    print("=" * 70)

    # Chờ worker background hoàn tất hoặc quét nốt
    for _ in range(10):
        eval_worker.poll_once()
        uncompleted = DB.spans.count_documents({"evaluations.status": {"$ne": "completed"}})
        if uncompleted == 0:
            break
        time.sleep(0.5)

    completed_spans = DB.spans.count_documents({"evaluations.status": "completed"})
    pending_spans = DB.spans.count_documents({"evaluations.status": "pending"})
    total_spans = DB.spans.count_documents({})

    hallucination_traces = list(DB.traces.find({"has_hallucination": True}, {"_id": 1, "tags": 1, "start_time": 1}))

    print(f"[step 6] Tien do danh gia:")
    print(f"         - Completed spans: {completed_spans}/{total_spans} ({completed_spans / total_spans * 100:.1f}%)")
    print(f"         - Pending spans: {pending_spans}")
    print(f"[step 6] Danh sach cac trace co has_hallucination = True ({len(hallucination_traces)} traces):")
    for tr in hallucination_traces:
        print(f"  - {tr['_id']} | Tags: {tr.get('tags')}")

    res = {
        "step": 6,
        "completed_spans": completed_spans,
        "pending_spans": pending_spans,
        "hallucination_traces_count": len(hallucination_traces),
        "hallucination_traces": hallucination_traces,
    }
    _save_sample("step6_worker.sample.json", res)
    return res


def step_7_aggregation() -> dict[str, Any]:
    """Buoc 7: chay pipeline $percentile approximate (t-digest), in bang P50/P95/P99 va cost theo model."""
    print("\n" + "=" * 70)
    print("BUOC 7: AGGREGATION PIPELINE PHAN TICH HIEU NANG ($percentile t-digest) (P5)")
    print("=" * 70)

    pipeline = [
        {"$match": {"span_kind": "LLM"}},
        {
            "$group": {
                "_id": "$model_config.response_model",
                "total_calls": {"$sum": 1},
                "total_cost_usd": {"$sum": "$cost_usd"},
                "total_input_tokens": {"$sum": "$usage.input_tokens"},
                "total_output_tokens": {"$sum": "$usage.output_tokens"},
                "cached_tokens_saved": {"$sum": "$usage.cache_read_tokens"},
                "latency_percentiles": {
                    "$percentile": {
                        "input": "$duration_ms",
                        "p": [0.50, 0.95, 0.99],
                        "method": "approximate",
                    }
                },
                "ttft_percentiles": {
                    "$percentile": {
                        "input": "$latency_metrics.ttft_ms",
                        "p": [0.50, 0.95, 0.99],
                        "method": "approximate",
                    }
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

    report = list(DB.spans.aggregate(pipeline))

    print(f"{'Model':<25} | {'Calls':<6} | {'Cost (USD)':<10} | {'Lat P50':<8} | {'Lat P95':<8} | {'Lat P99':<8} | {'TTFT P50':<8}")
    print("-" * 90)
    for row in report:
        print(f"{str(row.get('model')):<25} | {row.get('total_calls'):<6} | {row.get('total_cost_usd'):<10.4f} | {row.get('latency_p50_ms'):<8.1f} | {row.get('latency_p95_ms'):<8.1f} | {row.get('latency_p99_ms'):<8.1f} | {row.get('ttft_p50_ms'):<8.1f}")

    _save_sample("model_report.sample.json", report)
    _save_sample("step7_model_report.sample.json", report)
    return {"step": 7, "report": report}


def step_8_index_benchmark() -> dict[str, Any]:
    """Buoc 8: do explain() before/after 5 chi muc cua P5."""
    print("\n" + "=" * 70)
    print("BUOC 8: BENCHMARK CHI MUC - EXPLAIN BEFORE & AFTER (P5)")
    print("=" * 70)

    # 1. Xóa 5 chỉ mục cũ nếu có để đo explain before
    for idx in list(DB.traces.list_indexes()):
        if idx["name"] != "_id_":
            DB.traces.drop_index(idx["name"])
    for idx in list(DB.spans.list_indexes()):
        if idx["name"] != "_id_":
            DB.spans.drop_index(idx["name"])

    q1_filter = {"workspace_id": "ws_banking", "start_time": {"$gte": datetime(2026, 10, 1, tzinfo=timezone.utc)}}
    q2_filter = {"evaluations.hallucination.flag": True, "start_time": {"$gte": datetime(2026, 10, 1, tzinfo=timezone.utc)}}

    exp1_before = DB.traces.find(q1_filter).sort("start_time", -1).explain()["executionStats"]
    exp2_before = DB.spans.find(q2_filter).sort("start_time", -1).explain()["executionStats"]

    # 2. Tạo lại 5 chỉ mục theo 02_indexes.js
    DB.traces.create_index([("workspace_id", 1), ("start_time", -1)], name="idx_traces_workspace_start_desc")
    DB.spans.create_index([("trace_id", 1), ("start_time", 1)], name="idx_spans_trace_start_asc")
    DB.spans.create_index(
        [("evaluations.hallucination.flag", 1), ("start_time", -1)],
        name="idx_spans_hallucination_partial",
        partialFilterExpression={"evaluations.hallucination.flag": True},
    )
    DB.spans.create_index(
        [("status.code", 1), ("start_time", -1)],
        name="idx_spans_error_partial",
        partialFilterExpression={"status.code": {"$in": ["ERROR", "CIRCUIT_OPEN"]}},
    )
    DB.spans.create_index(
        [("created_at", 1)],
        name="idx_spans_staging_ttl_14d",
        expireAfterSeconds=1209600,
        partialFilterExpression={"tags": "staging"},
    )

    # 3. Đo explain after
    exp1_after = DB.traces.find(q1_filter).sort("start_time", -1).explain()["executionStats"]
    exp2_after = DB.spans.find(q2_filter).sort("start_time", -1).explain()["executionStats"]

    print(f"{'Query':<35} | {'Docs Examined Before':<20} | {'Docs Examined After':<20} | {'Stage Transition'}")
    print("-" * 95)
    print(f"{'Q1: traces by workspace+time':<35} | {exp1_before['totalDocsExamined']:<20} | {exp1_after['totalDocsExamined']:<20} | {exp1_before['executionStages']['stage']} -> {exp1_after['executionStages']['stage']}")
    print(f"{'Q2: spans hallucination partial':<35} | {exp2_before['totalDocsExamined']:<20} | {exp2_after['totalDocsExamined']:<20} | {exp2_before['executionStages']['stage']} -> {exp2_after['executionStages']['stage']}")

    reduction_q1 = exp1_before["totalDocsExamined"] - exp1_after["totalDocsExamined"]
    reduction_q2 = exp2_before["totalDocsExamined"] - exp2_after["totalDocsExamined"]

    explain_data = {
        "step": 8,
        "query_1": {
            "docs_before": exp1_before["totalDocsExamined"],
            "docs_after": exp1_after["totalDocsExamined"],
            "stage_before": exp1_before["executionStages"]["stage"],
            "stage_after": exp1_after["executionStages"]["stage"],
            "reduction": reduction_q1,
        },
        "query_2": {
            "docs_before": exp2_before["totalDocsExamined"],
            "docs_after": exp2_after["totalDocsExamined"],
            "stage_before": exp2_before["executionStages"]["stage"],
            "stage_after": exp2_after["executionStages"]["stage"],
            "reduction": reduction_q2,
        },
    }
    _save_sample("step8_explain.sample.json", explain_data)
    return explain_data


def step_9_checklist() -> bool:
    """Buoc 9: tong ket checklist PASS/FAIL tat ca cac tieu chi nghiem thu (DoD)."""
    print("\n" + "=" * 70)
    print("BUOC 9: TONG KET CHECKLIST TIEN DO & BAT BIEN HE THONG (DoD)")
    print("=" * 70)

    checks: list[tuple[str, bool, str]] = []

    # 1. P1: bốn validator thực sự đang bật và số dòng giá
    pricing_count = DB.model_pricing.count_documents({})
    collections = {c["name"]: c for c in DB.list_collections()}
    validated = [
        name for name in ("traces", "spans", "model_pricing", "budgets")
        if collections.get(name, {}).get("options", {}).get("validator", {}).get("$jsonSchema")
        and collections[name]["options"].get("validationLevel", "strict") == "strict"
        and collections[name]["options"].get("validationAction", "error") == "error"
    ]
    checks.append(("P1: 4 validator strict + 7 model_pricing records", len(validated) == 4 and pricing_count == 7, f"validators={len(validated)}/4, pricing={pricing_count}/7"))

    # 2. P2: simulator traces ~200, spans ~600-900
    total_traces = DB.traces.count_documents({"workspace_id": "ws_banking"})
    total_spans = DB.spans.count_documents({})
    checks.append(("P2: Simulator sinh du 200 traces (spans ~600-900)", total_traces >= 200 and 600 <= total_spans <= 1000, f"traces={total_traces}, spans={total_spans}"))

    # 3. P2: agent_loop đúng 50 OK và 10 CIRCUIT_OPEN
    agent_loop_tr = DB.traces.find_one({"tags": "agent_loop"})
    loop_id = agent_loop_tr["_id"] if agent_loop_tr else None
    loop_ok = DB.spans.count_documents({"trace_id": loop_id, "status.code": "OK"}) if loop_id else 0
    loop_open = DB.spans.count_documents({"trace_id": loop_id, "status.code": "CIRCUIT_OPEN"}) if loop_id else 0
    loop_total = DB.spans.count_documents({"trace_id": loop_id}) if loop_id else 0
    checks.append(("P2: Agent loop 50 OK + 10 CIRCUIT_OPEN", loop_total == 60 and loop_ok == 50 and loop_open == 10, f"total={loop_total}, OK={loop_ok}, open={loop_open}"))

    # 4. P3: Case C1 đạt 0.00753 USD
    rates_q3_doc = cost_engine.lookup_pricing("gpt-4o-2024-08-06", datetime(2026, 10, 5, tzinfo=timezone.utc))
    rates_q3 = rates_q3_doc["rates"] if rates_q3_doc and "rates" in rates_q3_doc else {}
    c1_val = cost_engine.span_cost({"input_tokens": 2100, "cache_read_tokens": 1536, "output_tokens": 420, "cache_write_tokens": 0, "reasoning_tokens": 0}, rates_q3)
    c1_pass = abs(c1_val - 0.00753) < 1e-5
    checks.append(("P3: Cong thuc 4.1-4.4 case C1 dung 0.00753 USD (+-1e-5)", c1_pass, f"cost={c1_val:.5f}"))

    # 5. P3: Invariant SUM(span.cost_usd) == trace.total_cost_usd
    mismatches = 0
    for tr in DB.traces.find({}, {"_id": 1, "total_cost_usd": 1}):
        agg = list(DB.spans.aggregate([
            {"$match": {"trace_id": tr["_id"], "cost_usd": {"$ne": None}}},
            {"$group": {"_id": None, "total": {"$sum": "$cost_usd"}}},
        ]))
        span_sum = round(agg[0]["total"], 5) if agg else 0.0
        if abs(span_sum - round(tr.get("total_cost_usd", 0.0), 5)) > 1e-6:
            mismatches += 1
    uncosted = DB.spans.count_documents({"cost_usd": None})
    checks.append(("P3: SUM(span.cost_usd) == trace.total_cost_usd; khong sot span", mismatches == 0 and uncosted == 0, f"mismatches={mismatches}, uncosted={uncosted}"))

    # 6. P4a: các ngưỡng thực sự đã đạt phải được báo đúng một lần
    alerts = list(DB.alerts.find({"workspace_id": "ws_banking"}))
    levels = [a.get("level") for a in alerts]
    budget_doc = DB.budgets.find_one({"workspace_id": "ws_banking"})
    curr_spend_val = budget_doc.get("current_spend_usd", 0.0) if budget_doc else 0.0
    limit_val = budget_doc.get("budget_limit_usd", 0.0) if budget_doc else 0.0
    ratio = curr_spend_val / limit_val if limit_val > 0 else 0.0
    expected_levels = {level for threshold, level in ((0.5, "WARN_50"), (0.8, "WARN_80"), (1.0, "HARD_100")) if ratio + 1e-9 >= threshold}
    actual_levels = set(levels) - {"CIRCUIT_BREAKER"}
    budget_ok = bool(budget_doc) and expected_levels == actual_levels and levels.count("CIRCUIT_BREAKER") == 1 and len(levels) == len(set(levels))
    checks.append(("P4a: Alert dung nguong da dat, khong lap + breaker", budget_ok, f"levels={levels} (spend {curr_spend_val:.2f}/{limit_val:.2f} USD)"))
    # Kiểm chứng đủ ba ngưỡng trên workspace tạm, không thay đổi ngân sách demo.
    threshold_workspace = f"ws_test_demo_threshold_{uuid4().hex}"
    threshold_levels: list[str] = []
    threshold_ok = False
    try:
        DB.budgets.insert_one({
            "workspace_id": threshold_workspace,
            "budget_limit_usd": config.BUDGET_LIMIT_USD,
            "current_spend_usd": 0.0,
            "triggered": [],
            "circuit_breaker_open": False,
        })
        for fraction in (0.5, 0.3, 0.2, 0.01):
            budget_alert.charge(threshold_workspace, config.BUDGET_LIMIT_USD * fraction)
        threshold_levels = [a["level"] for a in DB.alerts.find({"workspace_id": threshold_workspace})]
        threshold_ok = sorted(threshold_levels) == sorted(["WARN_50", "WARN_80", "HARD_100"])
    finally:
        DB.alerts.delete_many({"workspace_id": threshold_workspace})
        DB.budgets.delete_many({"workspace_id": threshold_workspace})
    checks.append(("P4a: Thu 3 nguong 50/80/100 khong lap", threshold_ok, f"levels={sorted(threshold_levels)}"))
    # 7. P4a: Circuit breaker ngắt ở ca agent_loop
    cb_spans_count = DB.spans.count_documents({"status.code": "CIRCUIT_OPEN"})
    checks.append(("P4a: Circuit breaker ngat agent loop (spans CIRCUIT_OPEN > 0)", cb_spans_count == 10, f"circuit_open_spans={cb_spans_count}/10"))

    # 8. P4b: Worker completed 100% spans + bật cờ has_hallucination
    pending_count = DB.spans.count_documents({"evaluations.status": {"$in": ["pending", "processing"]}})
    hal_traces_count = DB.traces.count_documents({"has_hallucination": True})
    checks.append(("P4b: Worker het pending/processing, bat co hallucination", pending_count == 0 and hal_traces_count >= 5, f"unfinished={pending_count}, hal_traces={hal_traces_count}"))

    # 9. P5: kiểm tra đúng 5 chỉ mục và thực thi $percentile
    trace_indexes = {idx["name"]: idx for idx in DB.traces.list_indexes()}
    span_indexes = {idx["name"]: idx for idx in DB.spans.list_indexes()}
    expected_indexes = {
        "idx_traces_workspace_start_desc": (trace_indexes, [("workspace_id", 1), ("start_time", -1)], None, None),
        "idx_spans_trace_start_asc": (span_indexes, [("trace_id", 1), ("start_time", 1)], None, None),
        "idx_spans_hallucination_partial": (span_indexes, [("evaluations.hallucination.flag", 1), ("start_time", -1)], {"evaluations.hallucination.flag": True}, None),
        "idx_spans_error_partial": (span_indexes, [("status.code", 1), ("start_time", -1)], {"status.code": {"$in": ["ERROR", "CIRCUIT_OPEN"]}}, None),
        "idx_spans_staging_ttl_14d": (span_indexes, [("created_at", 1)], {"tags": "staging"}, 1209600),
    }
    valid_indexes = [
        name for name, (indexes, key, partial, ttl) in expected_indexes.items()
        if name in indexes and list(indexes[name]["key"].items()) == key
        and indexes[name].get("partialFilterExpression") == partial
        and indexes[name].get("expireAfterSeconds") == ttl
    ]
    try:
        percentiles = list(DB.spans.aggregate([
            {"$match": {"span_kind": "LLM"}},
            {"$group": {"_id": None, "values": {"$percentile": {
                "input": "$duration_ms", "p": [0.5, 0.95, 0.99], "method": "approximate"
            }}}},
        ]))
        percentile_ok = bool(percentiles and len(percentiles[0]["values"]) == 3 and all(v is not None for v in percentiles[0]["values"]))
    except Exception as exc:
        percentile_ok = False
        print(f"[checklist] $percentile that bai: {exc}")
    checks.append(("P5: 5 chi muc dung cau hinh + $percentile", len(valid_indexes) == 5 and percentile_ok, f"indexes={len(valid_indexes)}/5, percentile={percentile_ok}"))

    # 10. Vệ sinh database: không tồn đọng workspace test
    test_traces_junk = DB.traces.count_documents({"workspace_id": {"$regex": "^ws_test_"}})
    checks.append(("He thong: Khong ton dong workspace test rac (0 leftovers)", test_traces_junk == 0, f"test_junk={test_traces_junk}"))

    all_passed = True
    print(f"{'Tieu chi kiem tra':<65} | {'Ket qua':<8} | {'Chi tiet'}")
    print("-" * 95)
    for title, status, detail in checks:
        if not status:
            all_passed = False
        status_str = "PASS" if status else "FAIL"
        print(f"{title:<65} | {status_str:<8} | {detail}")

    print("-" * 95)
    print(f"KET LUAN TONG THE: {'TAT CA CAC MUC PASS (SAN SANG THUYET TRINH)' if all_passed else 'CO MUC FAIL - CAN KIEM TRA'}")

    res = {
        "step": 9,
        "all_passed": all_passed,
        "checks": [{"title": t, "passed": s, "detail": d} for t, s, d in checks],
    }
    _save_sample("step9_checklist.sample.json", res)
    return all_passed


def step_10_live_collector() -> dict[str, Any]:
    """Buoc 10: (Tuy chon demo live) Ingest telemetry that tu OpenCode server."""
    print("\n" + "=" * 70)
    print("BUOC 10: TELEMETRY THAT TU AGENT OPENCODE (LIVE DEMO - TUY CHON)")
    print("=" * 70)

    base_url = os.getenv("OPENCODE_BASE_URL", "http://127.0.0.1:4096")
    print(f"[step 10] Kiem tra server OpenCode tai: {base_url}...")

    try:
        sessions = opencode_collector._list_sessions(base_url)
        if not sessions:
            print("[step 10] Server OpenCode dang hoat dong nhung chua co session nao. Bo qua live ingest.")
            return {"step": 10, "status": "no_sessions"}

        now = datetime.now(timezone.utc)
        chosen = next(
            (s for s in sessions if cost_engine.lookup_pricing(str((s.get("model") or {}).get("id") or ""), now)),
            sessions[0],
        )
        latest_session_id = chosen.get("id")
        print(f"[step 10] Tim thay session moi nhat: {latest_session_id}. Tien hanh ingest...")
        trace_ids = opencode_collector.collect(base_url, latest_session_id)
        print(f"[step 10] Da ingest thanh cong trace: {trace_ids}")

        DB.budgets.update_one(
            {"workspace_id": "ws_opencode"},
            {
                "$setOnInsert": {
                    "workspace_id": "ws_opencode",
                    "budget_limit_usd": config.BUDGET_LIMIT_USD,
                    "current_spend_usd": 0.0,
                    "cycle_start": None,
                    "cycle_end": None,
                    "alert_thresholds": list(config.ALERT_THRESHOLDS),
                    "triggered": [],
                    "circuit_breaker_open": False,
                }
            },
            upsert=True,
        )

        # Tính phí thật và chấm worker toàn bộ span cho trace vừa ingest trước khi báo cáo
        cost_engine.process_trace(trace_ids[0])
        eval_worker.poll_once(batch_filter=trace_ids[0])
        trace_doc = DB.traces.find_one({"_id": trace_ids[0]})
        print(f"[step 10] Trace that: {trace_doc.get('_id')} | Workspace: {trace_doc.get('workspace_id')} | Cost: {trace_doc.get('total_cost_usd'):.5f} USD")
        return {"step": 10, "status": "ingested", "trace_id": trace_ids[0]}
    except Exception as exc:
        print(f"[step 10] Server OpenCode khong kha dung ({exc}). Bo qua live ingest theo dac ta §5.9.")
        return {"step": 10, "status": "skipped", "reason": str(exc)}


def main() -> None:
    """Entrypoint CLI cho orchestrator demo."""
    # Đảm bảo console luôn nhận UTF-8 khi khởi động main
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    if hasattr(sys.stderr, "reconfigure"):
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(description="TraceLeaf End-to-End Demo Orchestrator (P6)")
    parser.add_argument("--step", type=int, default=None, choices=range(1, 11), help="Chay rieng mot buoc cu the (1..10) de debug")
    parser.add_argument("--traces", type=int, default=200, help="So luong traces mo phong (mac dinh: 200)")
    parser.add_argument("--seed", type=int, default=config.RANDOM_SEED, help=f"Random seed tat dinh (mac dinh: {config.RANDOM_SEED})")
    args = parser.parse_args()

    start_time = time.time()

    if args.step is not None:
        step_map = {
            1: step_1_init,
            2: lambda: step_2_simulate(args.traces, seed=args.seed),
            3: step_3_cost_engine,
            4: step_4_budget_alerts,
            5: step_5_circuit_breaker,
            6: step_6_eval_worker,
            7: step_7_aggregation,
            8: step_8_index_benchmark,
            9: step_9_checklist,
            10: step_10_live_collector,
        }
        step_map[args.step]()
        print(f"\n[run_demo] Hoan tat buoc {args.step} trong {time.time() - start_time:.2f}s.")
        return

    print("=" * 80)
    print("      🍃 TRACELEAF: ORCHESTRATOR DEMO TOAN DIEN END-TO-END (P6)")
    print(f"      Moi truong: MongoDB replicaSet=rs0 | Seed={args.seed} | Traces={args.traces}")
    print("=" * 80)

    step_1_init()
    step_2_simulate(args.traces, seed=args.seed)
    step_3_cost_engine()
    step_4_budget_alerts()
    step_5_circuit_breaker()
    step_6_eval_worker()
    step_7_aggregation()
    step_8_index_benchmark()
    all_ok = step_9_checklist()
    step_10_live_collector()

    elapsed = time.time() - start_time
    print("\n" + "=" * 80)
    print(f"[run_demo] TONG KET CHUOI DEMO: {'THANH CONG' if all_ok else 'CO LOI'} (Thoi gian: {elapsed:.2f}s)")
    print("=" * 80)

    if not all_ok:
        sys.exit(1)


if __name__ == "__main__":
    main()
