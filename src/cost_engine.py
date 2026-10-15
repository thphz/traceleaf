"""Module cost_engine — tinh chi phi cache-aware theo cong thuc 4.1-4.4.

Dac ta: docs/ke-hoach-trien-khai-code.md §5.5.
- lookup_pricing: regex model_pattern VA effective_from <= at < effective_to (null = vo han).
- span_cost: non-double-counting, raise ValueError khi cache_read > input.
- apply_span: $set cost_usd span, $inc trace, hook budget_alert.charge (tang 1).
- recompute_trace: doi chieu tong span == total_cost_usd trace (sai so < 1e-6).
"""

from __future__ import annotations

import argparse
import re
from datetime import datetime, timezone
from typing import Any

from pymongo import MongoClient

from src import config

# Singleton MongoClient theo AGENTS §10.2
CLIENT: MongoClient = MongoClient(config.MONGO_URI)
DB = CLIENT[config.DB_NAME]

# Don vi gia USD_PER_1M_TOKENS -> chia 1_000_000
PER_M = 1_000_000


def _ensure_aware(dt: datetime | None) -> datetime:
    """Naive -> coi nhu UTC; None -> now UTC (khong dung trong assert tat dinh)."""
    if dt is None:
        return datetime.now(timezone.utc)
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt


def _get_int(d: dict, key: str) -> int:
    v = d.get(key, 0)
    if v is None:
        return 0
    return int(v)


def _get_rate(rates: dict, key: str) -> float:
    v = rates.get(key, 0)
    if v is None:
        return 0.0
    return float(v)


def span_cost(usage: dict[str, Any], rates: dict[str, Any]) -> float:
    """Tinh C_span theo (4.1)-(4.3), lam tron 5 chu so thap phan.

    usage: input_tokens, output_tokens, cache_read_tokens?, cache_write_tokens?, reasoning_tokens?
    rates: uncached_input, cache_read_input, cache_write_input, standard_output, reasoning_output (USD/1M).
    """
    t_input = _get_int(usage, "input_tokens")
    t_output = _get_int(usage, "output_tokens")
    t_cache_read = _get_int(usage, "cache_read_tokens")
    t_cache_write = _get_int(usage, "cache_write_tokens")
    t_reasoning = _get_int(usage, "reasoning_tokens")

    # Bat bien kinh te §6: cache_read la tap con cua input
    if t_cache_read > t_input:
        raise ValueError(f"cache_read ({t_cache_read}) > input_tokens ({t_input})")

    r_uncached = _get_rate(rates, "uncached_input")
    r_cache_read = _get_rate(rates, "cache_read_input")
    r_cache_write = _get_rate(rates, "cache_write_input")
    r_output = _get_rate(rates, "standard_output")
    r_reasoning = _get_rate(rates, "reasoning_output")

    t_uncached = t_input - t_cache_read
    c_in = t_uncached * r_uncached + t_cache_read * r_cache_read + t_cache_write * r_cache_write
    c_out = t_output * r_output + t_reasoning * r_reasoning
    return round((c_in + c_out) / PER_M, 5)


# Hau to kenh/router tren model ID cua session that (vd '-free', ':batch',
# '-high') — strip de tra dung bang gia goc truoc khi bo tay.
MODEL_CHANNEL_SUFFIXES = (":free", ":batch", "-free", "-high", "-low", "-medium")


def normalize_model(model: str) -> str:
    """Chuan hoa model ID ve dang goc: cat hau to kenh lap lai den khi on dinh."""
    m = (model or "").strip()
    while True:
        for suf in MODEL_CHANNEL_SUFFIXES:
            if m.endswith(suf) and len(m) > len(suf):
                m = m[: -len(suf)]
                break
        else:
            return m


def lookup_pricing(model: str, at: datetime) -> dict | None:
    """Tra gia theo cua so thoi gian; nhieu ban ghi -> lay ban moi nhat.

    Dieu kien: re.search(model_pattern, model) VA effective_from <= at < (effective_to | vo han).
    Thu ID goc truoc, roi thu dang chuan hoa (cat hau to kenh) de bat dung model
    dang duoc chon trong session that.
    """
    for cand in dict.fromkeys([model or "", normalize_model(model)]):
        hit = _lookup_exact(cand, at)
        if hit is not None:
            return hit
    return None


def _lookup_exact(model: str, at: datetime) -> dict | None:
    at = _ensure_aware(at)
    candidates: list[dict] = []
    for doc in DB.model_pricing.find({}):
        pattern = doc.get("model_pattern", "")
        try:
            if not re.search(pattern, model or ""):
                continue
        except re.error:
            continue
        eff_from = _ensure_aware(doc.get("effective_from"))
        eff_to = doc.get("effective_to")
        eff_to = _ensure_aware(eff_to) if eff_to is not None else None
        if eff_from <= at and (eff_to is None or at < eff_to):
            candidates.append(doc)
    if not candidates:
        return None
    # Ban moi nhat = effective_from lon nhat (tie-break theo _id de tat dinh)
    candidates.sort(key=lambda d: (_ensure_aware(d.get("effective_from")), str(d.get("_id", ""))))
    return candidates[-1]


def _extract_model(span: dict) -> str:
    mc = span.get("model_config") or {}
    return str(mc.get("response_model") or mc.get("request_model") or "")


def apply_span(span_id: str) -> float:
    """Tinh phi 1 span, $set span, $inc trace, hook budget_alert.charge. Idempotent."""
    span = DB.spans.find_one({"_id": span_id})
    if span is None:
        raise ValueError(f"span '{span_id}' khong ton tai")

    existing = span.get("cost_usd")
    if isinstance(existing, (int, float)) and existing is not None:
        # Da tinh -> khong $inc lai de tranh nhan doi
        return float(existing)

    usage: dict = span.get("usage") or {}
    trace_id = span.get("trace_id")
    pricing_id: str | None = None

    if not usage:
        # AGENT/TOOL/RETRIEVER khong co usage -> phi 0
        cost = 0.0
        t_input = t_output = t_cr = t_cw = t_reas = 0
    else:
        t_input = _get_int(usage, "input_tokens")
        t_output = _get_int(usage, "output_tokens")
        t_cr = _get_int(usage, "cache_read_tokens")
        t_cw = _get_int(usage, "cache_write_tokens")
        t_reas = _get_int(usage, "reasoning_tokens")

        model = _extract_model(span)
        at = _ensure_aware(span.get("start_time"))
        pricing = lookup_pricing(model, at) if model else None
        if pricing is None:
            print(f"[WARN] No pricing for model '{model}' at {at.isoformat()} -> cost 0")
            cost = 0.0
        else:
            pricing_id = str(pricing.get("_id"))
            cost = span_cost(usage, pricing.get("rates", {}))

    # Audit trail: luu dong gia da dung de doi chieu "tinh dung gia" tren dashboard
    DB.spans.update_one({"_id": span_id}, {"$set": {"cost_usd": cost, "pricing_id": pricing_id}})

    if trace_id:
        DB.traces.update_one(
            {"_id": trace_id},
            {
                "$inc": {
                    "total_cost_usd": cost,
                    "total_tokens.input": t_input if usage else 0,
                    "total_tokens.output": t_output if usage else 0,
                    "total_tokens.cache_read": t_cr if usage else 0,
                    "total_tokens.cache_write": t_cw if usage else 0,
                    "total_tokens.reasoning": t_reas if usage else 0,
                }
            },
        )
        # Hook tang 1: tru ngan sach workspace (ngoai le import cheo duy nhat theo §5.5,
        # con lai cac module giao tiep qua MongoDB theo AGENTS §5).
        trace = DB.traces.find_one({"_id": trace_id}, {"workspace_id": 1})
        if trace and trace.get("workspace_id"):
            from src import budget_alert

            budget_alert.charge(str(trace["workspace_id"]), cost, trace_id=str(trace_id))

    return cost


def recompute_trace(trace_id: str) -> None:
    """Doi chieu: tong cost span == total_cost_usd trace (dung sai < 1e-6). $set lai tong."""
    total = 0.0
    for s in DB.spans.find({"trace_id": trace_id}, {"cost_usd": 1}):
        c = s.get("cost_usd")
        if isinstance(c, (int, float)) and c is not None:
            total += float(c)
    total = round(total, 5)
    DB.traces.update_one({"_id": trace_id}, {"$set": {"total_cost_usd": total}})


def process_trace(trace_id: str) -> dict[str, Any]:
    """Tinh phi toan bo span cua 1 trace roi chot tong bang recompute (tranh lech $inc)."""
    span_ids = [s["_id"] for s in DB.spans.find({"trace_id": trace_id}, {"_id": 1})]
    total = 0.0
    for sid in span_ids:
        total += apply_span(sid)
    recompute_trace(trace_id)
    doc = DB.traces.find_one({"_id": trace_id}, {"total_cost_usd": 1})
    return {
        "trace_id": trace_id,
        "spans": len(span_ids),
        "total_cost_usd": float(doc.get("total_cost_usd", 0.0)) if doc else round(total, 5),
    }


def process_all() -> dict[str, Any]:
    """Duyet tat ca span chua co cost_usd (None)."""
    pending = list(DB.spans.find({"cost_usd": None}, {"_id": 1}))
    n = 0
    for s in pending:
        try:
            apply_span(s["_id"])
            n += 1
        except ValueError as exc:
            print(f"[WARN] bo qua {s['_id']}: {exc}")
    # Chot tong cho cac trace vua cham
    trace_ids = {s.get("trace_id") for s in DB.spans.find({"_id": {"$in": [p["_id"] for p in pending]}}, {"trace_id": 1})}
    for tid in trace_ids:
        if tid:
            recompute_trace(tid)
    return {"processed": n, "pending": len(pending)}


def main() -> None:
    parser = argparse.ArgumentParser(description="TraceLeaf Cost Engine 4.1-4.4")
    parser.add_argument("--trace", type=str, default=None, help="Tinh phi toan bo span cua trace <id>")
    parser.add_argument("--span", type=str, default=None, help="Tinh phi 1 span <id>")
    parser.add_argument("--all", action="store_true", help="Duyet tat ca span chua co cost_usd")
    args = parser.parse_args()

    if args.span:
        cost = apply_span(args.span)
        print(f"span {args.span}: cost_usd={cost:.5f}")
    elif args.trace:
        res = process_trace(args.trace)
        print(f"trace {res['trace_id']}: {res['spans']} spans, total_cost_usd={res['total_cost_usd']:.5f}")
    elif args.all:
        res = process_all()
        print(f"processed {res['processed']}/{res['pending']} spans")
    else:
        parser.print_help()


if __name__ == "__main__":
    main()
