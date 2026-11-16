"""TraceLeaf Data Simulator.

Module sinh du lieu trace va span gia lap (tuan thu OTel GenAI / OpenInference).
Deterministic voi seed co dinh; ho tro 4 nhom ca dac biet theo dac ta.
"""

from __future__ import annotations

import argparse
from datetime import datetime, timedelta, timezone
import random
from typing import Any

import pymongo
import pymongo.database

from src import config

# Workspace mặc định theo budget seed (D7)
DEFAULT_WORKSPACE = "ws_banking"

# Tập các scenario hợp lệ
SCENARIOS = {
    "normal",
    "cached",
    "agent_loop",
    "hallucination",
    "pricing_boundary",
}

# MongoClient và Database dùng chung ở cấp module
CLIENT: pymongo.MongoClient = pymongo.MongoClient(config.MONGO_URI)
DB: pymongo.database.Database = CLIENT[config.DB_NAME]


def _build_llm_span(
    span_id: str,
    trace_id: str,
    parent_span_id: str,
    start_time: datetime,
    scenario: str,
    rng: random.Random,
    *,
    is_hallucination: bool = False,
    is_circuit_open: bool = False,
    custom_usage: dict[str, int] | None = None,
    tags: list[str] | None = None,
) -> dict[str, Any]:
    """Tao mot span LLM chat hop le voi validator $jsonSchema."""
    tags = tags or ["simulated", scenario]

    if is_circuit_open:
        # Ca ngắt mạch: duration = 0, không tốn phí provider, token = 0 (D3)
        duration_ms = 0
        end_time = start_time
        usage = {
            "input_tokens": 0,
            "output_tokens": 0,
            "cache_read_tokens": 0,
            "cache_write_tokens": 0,
            "reasoning_tokens": 0,
        }
        latency_metrics = {
            "ttft_ms": 0,
            "total_ms": 0,
        }
        status_code = "CIRCUIT_OPEN"
        io_content = {
            "input": {"messages": [{"role": "user", "content": "Request aborted by circuit breaker."}]},
            "output": {
                "finish_reasons": ["stop"],
                "content": "Circuit breaker open: execution aborted.",
                "tool_calls": [],
            },
            "metadata": {
                "expected_hallucination": False,
            },
        }
    elif custom_usage:
        usage = dict(custom_usage)
        duration_ms = 2650
        end_time = start_time + timedelta(milliseconds=duration_ms)
        latency_metrics = {
            "ttft_ms": 285,
            "total_ms": duration_ms,
        }
        status_code = "OK"
        io_content = {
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
            "metadata": {
                "expected_hallucination": False,
            },
        }
    else:
        # Usage cho normal / cached / hallucination
        if scenario == "cached":
            input_tokens = rng.randint(1200, 3200)
            cache_read_tokens = int(input_tokens * rng.uniform(0.68, 0.72))
        else:  # normal, hallucination
            input_tokens = rng.randint(800, 2600)
            if rng.random() < 0.60:
                cache_read_tokens = 0
            else:
                cache_read_tokens = int(input_tokens * rng.uniform(0.20, 0.45))

        # Bất biến kinh tế: cache_read_tokens <= input_tokens luôn thỏa mãn
        cache_read_tokens = min(cache_read_tokens, input_tokens)
        output_tokens = rng.randint(150, 600)
        cache_write_tokens = rng.randint(100, 400) if rng.random() < 0.20 else 0
        reasoning_tokens = rng.randint(50, 200) if rng.random() < 0.15 else 0

        if scenario == "agent_loop":
            # Giới hạn output_tokens và duration của span OK dưới 2000ms trên lưới 2s để tránh sibling overlap (R1)
            output_tokens = min(output_tokens, 350)

        usage = {
            "input_tokens": int(input_tokens),
            "output_tokens": int(output_tokens),
            "cache_read_tokens": int(cache_read_tokens),
            "cache_write_tokens": int(cache_write_tokens),
            "reasoning_tokens": int(reasoning_tokens),
        }

        ttft_ms = rng.randint(180, 400)
        output_duration_ms = int(output_tokens * rng.uniform(2.5, 4.0))
        duration_ms = ttft_ms + output_duration_ms
        if scenario == "agent_loop":
            duration_ms = min(duration_ms, 1900)

        end_time = start_time + timedelta(milliseconds=duration_ms)
        latency_metrics = {
            "ttft_ms": int(ttft_ms),
            "total_ms": int(duration_ms),
        }
        status_code = "OK"

        if is_hallucination:
            # Output mâu thuẫn trực tiếp với input context để NLI worker bắt (D4)
            io_content = {
                "input": {
                    "messages": [
                        {"role": "system", "content": "You are a banking compliance assistant."},
                        {"role": "user", "content": "Verify liquidity compliance for portfolio 889."},
                        {"role": "system", "content": "Context: Liquidity ratio is 1.82 (fully compliant, low risk)."},
                    ]
                },
                "output": {
                    "finish_reasons": ["stop"],
                    "content": "CRITICAL: Account is non-compliant with severe insolvency risk and ratio 0.12.",
                    "tool_calls": [],
                },
                "metadata": {
                    "expected_hallucination": True,
                },
            }
        else:
            io_content = {
                "input": {
                    "messages": [
                        {"role": "system", "content": "You are a professional financial assistant."},
                        {"role": "user", "content": "Review portfolio transaction logs."},
                    ]
                },
                "output": {
                    "finish_reasons": ["stop"],
                    "content": "All quarterly transactions verified and balanced.",
                    "tool_calls": [],
                },
                "metadata": {
                    "expected_hallucination": False,
                },
            }

    span = {
        "_id": span_id,
        "trace_id": trace_id,
        "parent_span_id": parent_span_id,
        "name": "chat gpt-4o",
        "span_kind": "LLM",
        "operation_name": "chat",
        "provider": "openai",
        "start_time": start_time,
        "end_time": end_time,
        "duration_ms": int(duration_ms),
        "latency_metrics": latency_metrics,
        "model_config": {
            "request_model": "gpt-4o-2024-08-06",
            "response_model": "gpt-4o-2024-08-06",
            "temperature": 0.1,
            "top_p": 0.95,
            "max_tokens": 1500,
        },
        "usage": usage,
        "cost_usd": None,
        "io": io_content,
        "evaluations": {
            "status": "pending",
        },
        "status": {
            "code": status_code,
        },
        "tags": tags,
        "created_at": start_time,
    }
    return span


def _build_retriever_span(
    span_id: str,
    trace_id: str,
    parent_span_id: str,
    start_time: datetime,
    scenario: str,
    rng: random.Random,
    tags: list[str] | None = None,
) -> dict[str, Any]:
    """Tao mot span RETRIEVER hop le voi validator $jsonSchema."""
    tags = tags or ["simulated", scenario]
    duration_ms = rng.randint(40, 180)
    end_time = start_time + timedelta(milliseconds=duration_ms)

    return {
        "_id": span_id,
        "trace_id": trace_id,
        "parent_span_id": parent_span_id,
        "name": "retrieval",
        "span_kind": "RETRIEVER",
        "operation_name": "retrieval",
        "start_time": start_time,
        "end_time": end_time,
        "duration_ms": int(duration_ms),
        "cost_usd": None,
        "io": {
            "input": {"query": "Find portfolio 889 transaction history"},
            "output": {"documents": ["Doc 1: Portfolio 889 transaction summary verified."]},
        },
        "evaluations": {
            "status": "pending",
        },
        "status": {
            "code": "OK",
        },
        "tags": tags,
        "created_at": start_time,
    }


def _build_tool_span(
    span_id: str,
    trace_id: str,
    parent_span_id: str,
    start_time: datetime,
    scenario: str,
    rng: random.Random,
    tags: list[str] | None = None,
) -> dict[str, Any]:
    """Tao mot span TOOL hop le voi validator $jsonSchema."""
    tags = tags or ["simulated", scenario]
    duration_ms = rng.randint(30, 150)
    end_time = start_time + timedelta(milliseconds=duration_ms)

    return {
        "_id": span_id,
        "trace_id": trace_id,
        "parent_span_id": parent_span_id,
        "name": "execute_tool",
        "span_kind": "TOOL",
        "operation_name": "execute_tool",
        "start_time": start_time,
        "end_time": end_time,
        "duration_ms": int(duration_ms),
        "cost_usd": None,
        "io": {
            "input": {"tool_name": "calculator", "arguments": {"expression": "1000 * 1.05"}},
            "output": {"result": "1050.0"},
        },
        "evaluations": {
            "status": "pending",
        },
        "status": {
            "code": "OK",
        },
        "tags": tags,
        "created_at": start_time,
    }


def _build_trace(
    workspace: str,
    scenario: str,
    trace_id: str,
    span_prefix: str,
    rng: random.Random,
    base_start_time: datetime,
    *,
    is_budget_circuit_open: bool = False,
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Xay dung 1 trace va danh sach span tuong ung trong bo nho."""
    root_span_id = f"{span_prefix}_00"
    tags = ["simulated", scenario]

    # D1: Nếu budget đang circuit breaker open, tạo 1 root span CIRCUIT_OPEN rồi dừng
    if is_budget_circuit_open:
        tags.append("circuit_open")
        root_span = {
            "_id": root_span_id,
            "trace_id": trace_id,
            "parent_span_id": None,
            "name": "invoke_agent",
            "span_kind": "AGENT",
            "operation_name": "invoke_agent",
            "start_time": base_start_time,
            "end_time": base_start_time,
            "duration_ms": 0,
            "cost_usd": None,
            "evaluations": {"status": "pending"},
            "status": {"code": "CIRCUIT_OPEN"},
            "tags": tags,
            "created_at": base_start_time,
        }
        trace = {
            "_id": trace_id,
            "workspace_id": workspace,
            "project_id": "wealth_management_agent",
            "conversation_id": f"conv_{trace_id}",
            "session_id": f"sess_{trace_id}",
            "user_id": "usr_banking_1092",
            "start_time": base_start_time,
            "end_time": base_start_time,
            "duration_ms": 0,
            "status": "circuit_open",
            "root_span_id": root_span_id,
            "total_tokens": {"input": 0, "output": 0, "cache_read": 0, "cache_write": 0, "reasoning": 0},
            "total_cost_usd": 0.0,
            "has_error": False,
            "has_hallucination": False,
            "tags": tags,
            "created_at": base_start_time,
        }
        return trace, [root_span]

    child_spans: list[dict[str, Any]] = []
    current_time = base_start_time

    if scenario == "pricing_boundary":
        # D5: 1 root + 1 LLM span, usage C1 cố định
        c1_usage = {
            "input_tokens": 2100,
            "output_tokens": 420,
            "cache_read_tokens": 1536,
            "cache_write_tokens": 0,
            "reasoning_tokens": 0,
        }
        llm_span_id = f"{span_prefix}_01"
        llm_span = _build_llm_span(
            span_id=llm_span_id,
            trace_id=trace_id,
            parent_span_id=root_span_id,
            start_time=base_start_time,
            scenario=scenario,
            rng=rng,
            custom_usage=c1_usage,
            tags=tags,
        )
        child_spans.append(llm_span)
        end_time = llm_span["end_time"]
        trace_status = "success"

    elif scenario == "agent_loop":
        # D3: 1 root AGENT + 59 LLM children = 60 spans.
        # Spans #1..#50 có status OK (gồm root + 49 children); spans #51..#60 có status CIRCUIT_OPEN (10 children)
        max_spans = config.CIRCUIT_BREAKER_MAX_SPANS  # default 50
        total_children = 59
        trace_status = "circuit_open"

        for step in range(1, total_children + 1):
            child_id = f"{span_prefix}_{step:02d}"
            # Span thứ step + 1 trong trace (root là span #1)
            span_number = step + 1
            is_circuit_open = span_number > max_spans

            child_start = base_start_time + timedelta(seconds=2 * (step - 1))
            child = _build_llm_span(
                span_id=child_id,
                trace_id=trace_id,
                parent_span_id=root_span_id,
                start_time=child_start,
                scenario=scenario,
                rng=rng,
                is_circuit_open=is_circuit_open,
                tags=tags,
            )
            child_spans.append(child)

        end_time = child_spans[-1]["end_time"]

    elif scenario == "hallucination":
        # D4: dùng 1 LLM span mang expected_hallucination = True
        trace_status = "success"
        retriever_id = f"{span_prefix}_01"
        retriever_span = _build_retriever_span(
            span_id=retriever_id,
            trace_id=trace_id,
            parent_span_id=root_span_id,
            start_time=current_time,
            scenario=scenario,
            rng=rng,
            tags=tags,
        )
        child_spans.append(retriever_span)
        current_time = retriever_span["end_time"] + timedelta(milliseconds=20)

        llm_id = f"{span_prefix}_02"
        llm_span = _build_llm_span(
            span_id=llm_id,
            trace_id=trace_id,
            parent_span_id=root_span_id,
            start_time=current_time,
            scenario=scenario,
            rng=rng,
            is_hallucination=True,
            tags=tags,
        )
        child_spans.append(llm_span)
        end_time = llm_span["end_time"]

    else:
        # normal hoặc cached (D9: 2-6 child steps, phân phối lệch thấp với mean ~2.8)
        trace_status = "success"
        # Tỷ trọng số bước: 2 (50%), 3 (30%), 4 (12%), 5 (6%), 6 (2%)
        step_counts = [2, 3, 4, 5, 6]
        weights = [0.50, 0.30, 0.12, 0.06, 0.02]
        num_steps = rng.choices(step_counts, weights=weights)[0]

        # Chọn loại cho từng bước; đảm bảo ít nhất 1 bước là LLM
        kinds = rng.choices(["LLM", "RETRIEVER", "TOOL"], weights=[0.60, 0.20, 0.20], k=num_steps)
        if "LLM" not in kinds:
            kinds[-1] = "LLM"

        for step_idx, kind in enumerate(kinds, start=1):
            child_id = f"{span_prefix}_{step_idx:02d}"
            if kind == "LLM":
                child = _build_llm_span(
                    span_id=child_id,
                    trace_id=trace_id,
                    parent_span_id=root_span_id,
                    start_time=current_time,
                    scenario=scenario,
                    rng=rng,
                    tags=tags,
                )
            elif kind == "RETRIEVER":
                child = _build_retriever_span(
                    span_id=child_id,
                    trace_id=trace_id,
                    parent_span_id=root_span_id,
                    start_time=current_time,
                    scenario=scenario,
                    rng=rng,
                    tags=tags,
                )
            else:
                child = _build_tool_span(
                    span_id=child_id,
                    trace_id=trace_id,
                    parent_span_id=root_span_id,
                    start_time=current_time,
                    scenario=scenario,
                    rng=rng,
                    tags=tags,
                )

            child_spans.append(child)
            current_time = child["end_time"] + timedelta(milliseconds=rng.randint(10, 50))

        end_time = child_spans[-1]["end_time"]

    root_duration_ms = int((end_time - base_start_time).total_seconds() * 1000)
    root_span = {
        "_id": root_span_id,
        "trace_id": trace_id,
        "parent_span_id": None,
        "name": "invoke_agent",
        "span_kind": "AGENT",
        "operation_name": "invoke_agent",
        "start_time": base_start_time,
        "end_time": end_time,
        "duration_ms": root_duration_ms,
        "cost_usd": None,
        "evaluations": {
            "status": "pending",
        },
        "status": {
            "code": "OK",
        },
        "tags": tags,
        "created_at": base_start_time,
    }

    # D6: Trace totals khởi tạo bằng 0, cost_engine sẽ tính và $inc sau
    trace = {
        "_id": trace_id,
        "workspace_id": workspace,
        "project_id": "wealth_management_agent",
        "conversation_id": f"conv_{trace_id}",
        "session_id": f"sess_{trace_id}",
        "user_id": "usr_banking_1092",
        "start_time": base_start_time,
        "end_time": end_time,
        "duration_ms": root_duration_ms,
        "status": trace_status,
        "root_span_id": root_span_id,
        "total_tokens": {
            "input": 0,
            "output": 0,
            "cache_read": 0,
            "cache_write": 0,
            "reasoning": 0,
        },
        "total_cost_usd": 0.0,
        "has_error": False,
        "has_hallucination": False,
        "tags": tags,
        "created_at": base_start_time,
    }

    all_spans = [root_span] + child_spans
    return trace, all_spans


def gen_trace(workspace: str, scenario: str, *, index: int | None = None) -> str:
    """Sinh mot trace va cac span kem theo, chen vao MongoDB, tra ve trace_id."""
    if scenario not in SCENARIOS:
        raise ValueError(f"Scenario '{scenario}' khong hop le. Cac lua chon: {SCENARIOS}")

    # D10: Sử dụng tiền tố tr_live_ và sp_live_
    if index is None:
        index = DB.traces.count_documents({"_id": {"$regex": "^tr_live_"}})

    trace_id = f"tr_live_{index:04d}"
    span_prefix = f"sp_live_{index:04d}"

    # D1: Kiểm tra circuit breaker trực tiếp từ DB mà không import budget_alert
    budget_doc = DB.budgets.find_one({"workspace_id": workspace})
    is_budget_circuit_open = bool(budget_doc and budget_doc.get("circuit_breaker_open", False))

    # Thời gian tất định không gọi datetime.now() (D10)
    base_start_time = datetime(2026, 10, 7, 12, 0, 0, tzinfo=timezone.utc) + timedelta(minutes=index)
    rng = random.Random(config.RANDOM_SEED + index)

    trace, spans = _build_trace(
        workspace=workspace,
        scenario=scenario,
        trace_id=trace_id,
        span_prefix=span_prefix,
        rng=rng,
        base_start_time=base_start_time,
        is_budget_circuit_open=is_budget_circuit_open,
    )

    DB.traces.insert_one(trace)
    DB.spans.insert_many(spans, ordered=False)
    return trace_id


def generate(traces: int, seed: int = config.RANDOM_SEED) -> list[str]:
    """Sinh toan bo traces trong bo nho, xoa ban ghi cu va bulk-insert.

    Luu y ops: doc co breaker 1 lan cho ca batch nen neu chay lai simulator
    khi breaker da mo (ma khong reset DB) thi ca agent_loop bi thu thanh
    1 span CIRCUIT_OPEN — chuoi demo chuan luon chay 00_reset.js truoc.
    """
    if traces < 8:
        raise ValueError("traces phai >= 8 de chua du tat ca 4 nhom ca dac biet")

    rng = random.Random(seed)

    # D8: Gồm 1 agent_loop + 5 hallucination + 2 pricing_boundary, còn lại chia normal/cached
    num_non_special = traces - 8
    non_pb_scenarios = (
        ["agent_loop"]
        + ["hallucination"] * 5
        + ["cached" if rng.random() < 0.35 else "normal" for _ in range(num_non_special)]
    )
    rng.shuffle(non_pb_scenarios)

    # 2 pricing_boundary giữ mốc thời gian cố định (D5, D8)
    all_scenarios = ["pricing_boundary", "pricing_boundary"] + non_pb_scenarios

    # Kiểm tra circuit breaker ban đầu
    budget_doc = DB.budgets.find_one({"workspace_id": DEFAULT_WORKSPACE})
    is_budget_circuit_open = bool(budget_doc and budget_doc.get("circuit_breaker_open", False))

    all_traces: list[dict[str, Any]] = []
    all_spans: list[dict[str, Any]] = []

    oct6_start = datetime(2026, 10, 6, 0, 0, 0, tzinfo=timezone.utc)
    step_seconds = (23.5 * 3600) / max(1, traces - 2)

    for i, sc in enumerate(all_scenarios):
        trace_id = f"tr_sim_{i:04d}"
        span_prefix = f"sp_sim_{i:04d}"

        if sc == "pricing_boundary":
            if i == 0:
                base_time = datetime(2026, 9, 30, 23, 0, 0, tzinfo=timezone.utc)
            else:
                base_time = datetime(2026, 10, 1, 1, 0, 0, tzinfo=timezone.utc)
        else:
            base_time = oct6_start + timedelta(seconds=(i - 2) * step_seconds)

        tr, sps = _build_trace(
            workspace=DEFAULT_WORKSPACE,
            scenario=sc,
            trace_id=trace_id,
            span_prefix=span_prefix,
            rng=rng,
            base_start_time=base_time,
            is_budget_circuit_open=is_budget_circuit_open,
        )
        all_traces.append(tr)
        all_spans.extend(sps)

    # D10: Xóa docs sim trước khi bulk insert để idempotent
    DB.traces.delete_many({"_id": {"$regex": "^tr_sim_"}})
    DB.spans.delete_many({"_id": {"$regex": "^sp_sim_"}})

    # Bulk insert với ordered=False
    DB.traces.insert_many(all_traces, ordered=False)
    DB.spans.insert_many(all_spans, ordered=False)

    return [t["_id"] for t in all_traces]


def _print_summary() -> None:
    """In thong tin thong ke trace va span trong co so du lieu."""
    total_traces = DB.traces.count_documents({})
    total_spans = DB.spans.count_documents({})

    pipeline = [
        {"$unwind": "$tags"},
        {"$group": {"_id": "$tags", "count": {"$sum": 1}}},
        {"$sort": {"count": -1}},
    ]
    spans_per_tag = list(DB.spans.aggregate(pipeline))

    agent_loop_trace = DB.traces.find_one({"tags": "agent_loop"})
    agent_loop_span_count = 0
    if agent_loop_trace:
        agent_loop_span_count = DB.spans.count_documents({"trace_id": agent_loop_trace["_id"]})

    print("=== SUMMARY SIMULATOR ===")
    print(f"Total traces: {total_traces}")
    print(f"Total spans:  {total_spans}")
    print("Spans per tag:")
    for item in spans_per_tag:
        print(f"  - {item['_id']}: {item['count']}")
    print(f"agent_loop trace spans count: {agent_loop_span_count}")


def main() -> None:
    """CLI entrypoint cho simulator."""
    parser = argparse.ArgumentParser(description="TraceLeaf Data Simulator")
    parser.add_argument("--traces", type=int, default=None, help="So luong trace can sinh (mac dinh: 200)")
    parser.add_argument("--seed", type=int, default=config.RANDOM_SEED, help="Random seed (mac dinh: 42)")
    parser.add_argument(
        "--scenario",
        type=str,
        default=None,
        choices=sorted(list(SCENARIOS)),
        help="Sinh don le 1 trace theo scenario",
    )
    parser.add_argument("--workspace", type=str, default=DEFAULT_WORKSPACE, help="Workspace ID (chi tac dung voi --scenario don le; generate() batch luon dung DEFAULT_WORKSPACE)")

    args = parser.parse_args()

    if args.scenario:
        trace_id = gen_trace(args.workspace, args.scenario)
        print(f"Generated single trace '{trace_id}' for scenario '{args.scenario}' (workspace: {args.workspace})")
    else:
        num_traces = args.traces if args.traces is not None else 200
        generate(num_traces, seed=args.seed)
        print(f"Generated {num_traces} simulated traces (seed={args.seed})")

    _print_summary()


if __name__ == "__main__":
    main()
