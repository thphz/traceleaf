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
from pymongo.write_concern import WriteConcern

from src import config

# Singleton MongoClient theo AGENTS §10.2
CLIENT: MongoClient = MongoClient(config.MONGO_URI)
DB = CLIENT[config.DB_NAME]

# Đơn vị giá USD_PER_1M_TOKENS -> chia 1_000_000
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

    # Bất biến kinh tế §6: cache_read là tập con của input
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


# Hậu tố kênh/router trên model ID của session thật (vd '-free', ':batch',
# '-high') — bỏ hậu tố để tra đúng bảng giá gốc trước khi bỏ tay.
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
            matched = bool(re.search(pattern, model or ""))
            if not matched and "/" not in (model or "") and pattern.startswith("^") and "/" in pattern:
                bare_pattern = re.sub(r"^\^[A-Za-z0-9_.-]+/", "^", pattern, count=1)
                matched = bool(re.search(bare_pattern, model or ""))
            if not matched:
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
    # Bản mới nhất = effective_from lớn nhất (chọn theo _id để tất định khi bằng nhau)
    candidates.sort(key=lambda d: (_ensure_aware(d.get("effective_from")), str(d.get("_id", ""))))
    return candidates[-1]


def _extract_model(span: dict) -> str:
    mc = span.get("model_config") or {}
    return str(mc.get("response_model") or mc.get("request_model") or "")


_UNSET = object()


def apply_span(span_id: str, *, _breaker_reason: Any = _UNSET) -> float:
    """Atomically apply a span; retrying after an aborted transaction is safe.

    A replica set (or mongos) is required. Existing costed spans are treated as
    already applied; legacy partial writes cannot be identified automatically.
    """
    span = DB.spans.find_one({"_id": span_id})
    if span is None:
        raise ValueError(f"span '{span_id}' khong ton tai")
    if isinstance(span.get("cost_usd"), (int, float)):
        return float(span["cost_usd"])

    usage = span.get("usage") or {}
    pricing = None
    if usage:
        model = _extract_model(span)
        at = _ensure_aware(span.get("start_time"))
        pricing = lookup_pricing(model, at) if model else None
        if pricing is None:
            raise ValueError(f"No pricing for model '{model}' at {at.isoformat()}")
    cost = span_cost(usage, pricing.get("rates", {})) if pricing else 0.0
    trace_id = span.get("trace_id")
    if not trace_id:
        raise ValueError(f"span '{span_id}' has no trace_id")

    from src import budget_alert
    reason = budget_alert.breaker_reason(str(trace_id)) if _breaker_reason is _UNSET else _breaker_reason

    def apply(session):
        current = DB.spans.find_one({"_id": span_id}, session=session)
        if current is None:
            raise ValueError(f"span '{span_id}' khong ton tai")
        if isinstance(current.get("cost_usd"), (int, float)):
            return float(current["cost_usd"])
        for field in ("usage", "model_config", "start_time", "trace_id"):
            if current.get(field) != span.get(field):
                raise ValueError(f"span '{span_id}' changed during pricing; retry")
        trace = DB.traces.find_one({"_id": trace_id}, session=session)
        if not trace or not trace.get("workspace_id"):
            raise ValueError(f"trace '{trace_id}' missing or has no workspace")
        applied_cost = current.get("_applied_cost_usd", 0.0)
        applied_usage = current.get("_applied_usage") or {}
        delta = cost - applied_cost
        DB.spans.update_one(
            {"_id": span_id},
            {"$set": {"cost_usd": cost, "pricing_id": str(pricing["_id"]) if pricing else None,
                      "_applied_cost_usd": cost, "_applied_usage": usage}},
            session=session,
        )
        DB.traces.update_one(
            {"_id": trace_id},
            {"$inc": {
                "total_cost_usd": delta,
                "total_tokens.input": _get_int(usage, "input_tokens") - _get_int(applied_usage, "input_tokens"),
                "total_tokens.output": _get_int(usage, "output_tokens") - _get_int(applied_usage, "output_tokens"),
                "total_tokens.cache_read": _get_int(usage, "cache_read_tokens") - _get_int(applied_usage, "cache_read_tokens"),
                "total_tokens.cache_write": _get_int(usage, "cache_write_tokens") - _get_int(applied_usage, "cache_write_tokens"),
                "total_tokens.reasoning": _get_int(usage, "reasoning_tokens") - _get_int(applied_usage, "reasoning_tokens"),
            }}, session=session,
        )
        workspace = str(trace["workspace_id"])
        if delta < 0:
            result = DB.budgets.update_one(
                {"workspace_id": workspace}, {"$inc": {"current_spend_usd": delta}}, session=session,
            )
            if result.matched_count == 0:
                raise ValueError(f"Unknown workspace: {workspace}")
            # Preserve fired alerts and breaker state; corrections do not reset policy.
            if reason:
                budget_alert.trip(workspace, reason, _db=DB, _session=session)
        else:
            budget_alert.charge(workspace, delta, trace_id=str(trace_id),
                                _db=DB, _session=session, _breaker_reason=reason)
        return cost

    with DB.client.start_session() as session:
        return session.with_transaction(apply, write_concern=WriteConcern("majority"))


def recompute_trace(trace_id: str) -> None:
    """Reconcile cost against a transaction snapshot, conflicting with concurrent applies."""
    def recompute(session):
        total = 0.0
        for span in DB.spans.find(
            {"trace_id": trace_id},
            {"cost_usd": 1, "_applied_cost_usd": 1}, session=session,
        ):
            amount = span.get("_applied_cost_usd", span.get("cost_usd"))
            if isinstance(amount, (int, float)):
                total += float(amount)
        DB.traces.update_one({"_id": trace_id}, {"$set": {"total_cost_usd": round(total, 5)}},
                             session=session)

    with DB.client.start_session() as session:
        session.with_transaction(recompute, write_concern=WriteConcern("majority"))


def process_trace(trace_id: str) -> dict[str, Any]:
    """Tinh phi toan bo span cua 1 trace roi chot tong bang recompute (tranh lech $inc)."""
    from src import budget_alert

    spans = list(
        DB.spans.find(
            {"trace_id": trace_id},
            {"_id": 1, "cost_usd": 1, "usage": 1, "model_config": 1, "start_time": 1},
        )
    )
    pending = [s for s in spans if not isinstance(s.get("cost_usd"), (int, float))]
    total = 0.0
    if pending:
        reason = budget_alert.breaker_reason(str(trace_id))
        unpriced_seen: set[tuple[str, Any]] = set()
        for s in pending:
            model_key = (_extract_model(s), _ensure_aware(s.get("start_time")).date())
            if s.get("usage") and model_key in unpriced_seen:
                continue
            try:
                total += apply_span(s["_id"], _breaker_reason=reason)
                reason = None
            except ValueError as exc:
                if "No pricing for model" not in str(exc):
                    raise
                unpriced_seen.add(model_key)
                print(f"[WARN] bo qua {s['_id']}: {exc}")
    recompute_trace(trace_id)
    doc = DB.traces.find_one({"_id": trace_id}, {"total_cost_usd": 1})
    return {
        "trace_id": trace_id,
        "spans": len(spans),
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
    # Chốt tổng cho các trace vừa chấm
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
