"""TraceLeaf Eval Worker (P4b).

Module danh gia ao giac bat dong bo dua tren MongoDB Change Streams
va fallback polling.

Dac ta theo docs/ke-hoach-trien-khai-code.md §5.6.3 va §4.4:
- NLI path: 100% luu luong, mo phong do tre 50-150ms, mock deterministic theo seed.
- Judge path: lay mau JUDGE_SAMPLE_RATE (tu config) hoac span loi.
- Cap nhat span: evaluations.hallucination {flag, score, model, evaluator_type, evaluated_at},
  evaluations.judge_rationale, evaluations.status = "completed".
- Neu flag == True: cap nhat has_hallucination = True tren trace cha.
- Change Streams: watch operationType insert tren db.spans.
- Fallback polling: find pending + claim processing co dieu kien (500ms).
- Startup: quet va reset cac span processing cu > 60s ve pending.
"""

from __future__ import annotations

import argparse
from datetime import datetime, timedelta, timezone
import hashlib
import json
import os
import random
import threading
import time
from typing import Any
import urllib.request
import urllib.error
import re
import uuid

import pymongo
from pymongo import MongoClient, ReturnDocument
import pymongo.database
import pymongo.errors

from src import config

# MongoClient và Database dùng chung ở cấp module theo AGENTS §10.2
CLIENT: MongoClient = MongoClient(config.MONGO_URI)
DB: pymongo.database.Database = CLIENT[config.DB_NAME]


def _is_expected_hallucination(span: dict[str, Any]) -> bool:
    """Kiem tra co expected_hallucination tu io.metadata hoac tags."""
    io_meta = span.get("io", {}).get("metadata", {})
    if isinstance(io_meta, dict) and "expected_hallucination" in io_meta:
        return bool(io_meta["expected_hallucination"])

    meta = span.get("metadata", {})
    if isinstance(meta, dict) and "expected_hallucination" in meta:
        return bool(meta["expected_hallucination"])

    eval_meta = span.get("evaluations", {})
    if isinstance(eval_meta, dict) and "expected_hallucination" in eval_meta:
        return bool(eval_meta["expected_hallucination"])

    # Dự phòng cho scenario hallucination nếu metadata bị thiếu
    if "hallucination" in span.get("tags", []) and span.get("span_kind") == "LLM":
        return True

    return False


def _simulate_latency(span: dict[str, Any], *, seed: int = config.RANDOM_SEED) -> float:
    """Mo phong do tre NLI 50-150ms, tat dinh theo seed va span_id."""
    span_id = str(span.get("_id", ""))
    h = int(hashlib.sha256(f"latency:{seed}:{span_id}".encode("utf-8")).hexdigest()[:8], 16)
    rng = random.Random(h)
    delay_s = rng.uniform(0.050, 0.150)
    time.sleep(delay_s)
    return delay_s


class SlidingWindowRateLimiter:
    """Rate limiter thread-safe dung sliding window (mac dinh 3 calls / 60s / process)."""

    def __init__(self, max_calls: int = 3, window_seconds: float = 60.0):
        self.max_calls = max_calls
        self.window_seconds = window_seconds
        self._timestamps: list[float] = []
        self._lock = threading.Lock()

    def acquire(self) -> bool:
        with self._lock:
            now = time.monotonic()
            cutoff = now - self.window_seconds
            self._timestamps = [t for t in self._timestamps if t > cutoff]
            if len(self._timestamps) >= self.max_calls:
                return False
            self._timestamps.append(now)
            return True

    def reset(self) -> None:
        with self._lock:
            self._timestamps.clear()


RATE_LIMITER = SlidingWindowRateLimiter(
    max_calls=getattr(config, "EXTERNAL_EVAL_MAX_CALLS", 3),
    window_seconds=getattr(config, "EXTERNAL_EVAL_WINDOW_S", 60.0),
)
_last_rl_log: float = 0.0
_last_err_log: float = 0.0
_log_lock = threading.Lock()


def evaluate_with_jev(span: dict[str, Any]) -> dict[str, Any] | None:
    """Đánh giá hallucination thực tế bằng TypeSafe Jev-1.14 qua OpenRouter API.

    Dùng primitive quyết định định kiểu (score/noul) để xác định tính trung thực
    của kết quả so với input context. Khi không có API key hoặc kết nối lỗi,
    trả về None để tự động fallback về nli_score tất định.
    """
    global _last_rl_log, _last_err_log
    # 1. Kiểm tra opt-in từ config (mặc định: False)
    if not getattr(config, "ENABLE_EXTERNAL_EVAL", False):
        return None

    # 2. Bỏ qua span simulated/test để đảm bảo tất định
    if (
        _is_expected_hallucination(span)
        or "simulated" in span.get("tags", [])
        or "test" in span.get("tags", [])
        or str(span.get("trace_id", "")).startswith("tr_sim_")
        or str(span.get("trace_id", "")).startswith("tr_test_")
    ):
        return None

    if span.get("span_kind") not in (None, "LLM"):
        return None
    api_key = config.OPENROUTER_API_KEY
    if not api_key:
        return None
    io_data = span.get("io") or {}
    inp = io_data.get("input")
    out = io_data.get("output")
    if not inp or not out:
        return None
    if isinstance(inp, dict) and "messages" in inp and not inp.get("messages"):
        return None
    if isinstance(out, dict) and "content" in out and not str(out.get("content") or "").strip():
        return None

    # 3. Rate limiter cửa sổ trượt an toàn luồng (tối đa 3 lần gọi / 60s / process)
    if not RATE_LIMITER.acquire():
        now = time.monotonic()
        with _log_lock:
            if now - _last_rl_log >= 10.0:
                _last_rl_log = now
                print(
                    f"[eval_worker] External evaluation rate limit active "
                    f"({RATE_LIMITER.max_calls}/{int(RATE_LIMITER.window_seconds)}s). Fallback to mock."
                )
        return None

    if isinstance(inp, dict) and isinstance(inp.get("messages"), list):
        user_parts = [str(m.get("content", "")) for m in inp["messages"] if m.get("role") != "tool"]
        tool_parts = [str(m.get("content", "")) for m in inp["messages"] if m.get("role") == "tool"]
        inp_str = "\n".join(user_parts)
        tools_line = f"Executed Tools in Turn: {'; '.join(tool_parts)}\n" if tool_parts else ""
    else:
        inp_str = json.dumps(inp, ensure_ascii=False) if isinstance(inp, (dict, list)) else str(inp)
        tools_line = ""
    out_str = (
        str(out.get("content", ""))
        if isinstance(out, dict) and "content" in out
        else (json.dumps(out, ensure_ascii=False) if isinstance(out, (dict, list)) else str(out))
    )
    meta = io_data.get("metadata") if isinstance(io_data.get("metadata"), dict) else {}
    project_id = meta.get("project_id") or ""
    is_opencode = "opencode" in (span.get("tags") or []) or str(span.get("_id", "")).startswith("oc_")
    env_prefix = (
        f"Agent Environment: OpenCode coding agent in workspace repository ({project_id}).\n{tools_line}\n"
        if is_opencode
        else tools_line
    )

    state_text = (
        f"{env_prefix}"
        f"User Input:\n{inp_str[:2500]}\n\n"
        f"Assistant Response:\n{out_str[:2500]}"
    )

    req_body = {
        "model": "typesafe/jev-1.14",
        "state": state_text,
        "questions": {
            "is_hallucination": {
                "type": "noul",
                "instructions": (
                    "Rate the probability that the Model Response is a hallucination that contradicts "
                    "the Context / User Input or fabricates false technical facts. Acknowledge that the "
                    "assistant operates inside the user's repository and has system/skill context."
                ),
            }
        },
    }
    req = urllib.request.Request(
        "https://openrouter.ai/api/alpha/decisions",
        data=json.dumps(req_body).encode("utf-8"),
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
            "HTTP-Referer": "https://github.com/traceleaf",
            "X-Title": "TraceLeaf Observability",
        },
    )

    try:
        with urllib.request.urlopen(req, timeout=3.5) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            noul_val = data.get("answers", {}).get("is_hallucination", {}).get("noul", 0.0)
            score = float(noul_val)
            score = max(0.0, min(1.0, score))
            return {
                "flag": score >= 0.5,
                "score": round(score, 2),
                "model": "typesafe/jev-1.14",
                "evaluator_type": "typesafe_system_one",
                "evaluated_at": datetime.now(timezone.utc),
            }
    except Exception as exc:
        now = time.monotonic()
        with _log_lock:
            if now - _last_err_log >= 10.0:
                _last_err_log = now
                print(f"[eval_worker] External evaluation API unavailable ({type(exc).__name__}). Fallback to mock.")
        return None


def nli_score(span: dict[str, Any], *, seed: int = config.RANDOM_SEED) -> float:
    """Chấm điểm faithfulness NLI mô phỏng, tất định theo seed và span_id.

    - Ca ảo giác (expected_hallucination = True): score >= 0.5 (khoảng [0.70, 0.95]).
    - Ca bình thường (expected_hallucination = False): score < 0.5 (khoảng [0.02, 0.20]).
    """
    span_id = str(span.get("_id", ""))
    h = int(hashlib.sha256(f"nli:{seed}:{span_id}".encode("utf-8")).hexdigest()[:8], 16)
    rng = random.Random(h)

    if _is_expected_hallucination(span):
        score = rng.uniform(0.70, 0.95)
    else:
        score = rng.uniform(0.02, 0.20)

    return round(score, 2)


def should_sample(span: dict[str, Any], *, seed: int = config.RANDOM_SEED) -> bool:
    """Kiểm tra span có được chọn cho LLM-as-a-Judge đánh giá hay không.

    - 100% chọn nếu span bị lỗi (status.code == 'ERROR').
    - Lấy mẫu theo tỷ lệ config.JUDGE_SAMPLE_RATE (mặc định 10%), tất định theo seed.
    """
    status_code = span.get("status", {}).get("code")
    if status_code == "ERROR":
        return True

    span_id = str(span.get("_id", ""))
    h = int(hashlib.sha256(f"judge:{seed}:{span_id}".encode("utf-8")).hexdigest()[:8], 16)
    rng = random.Random(h)
    return rng.random() < config.JUDGE_SAMPLE_RATE


def judge(span: dict[str, Any], *, seed: int = config.RANDOM_SEED) -> str:
    """Mock LLM-as-a-Judge đánh giá Chain-of-Thought (CoT)."""
    status_code = span.get("status", {}).get("code")
    if status_code == "ERROR":
        return "CoT Evaluation: Span failed with status ERROR. Tool or provider failure detected."

    if _is_expected_hallucination(span):
        return (
            "CoT Evaluation: Output contradicts reference context and portfolio data. "
            "Severe factual inconsistency detected; hallucination confirmed."
        )

    return (
        "CoT Evaluation: Output is fully aligned with contextual facts and tool responses. "
        "No hallucination detected."
    )


def process_span(span: dict[str, Any], *, seed: int = config.RANDOM_SEED) -> dict[str, Any]:
    """Xử lý và chấm điểm một span theo đặc tả §5.6.3 (Ưu tiên Jev-1.14 cho real/live telemetry)."""
    # Dữ liệu mô phỏng hoặc test (có expected_hallucination hoặc tag simulated/test)
    # luôn tuân thủ nguyên tắc tất định (AGENTS.md §5 & §6)
    is_sim_or_test = (
        _is_expected_hallucination(span)
        or "simulated" in span.get("tags", [])
        or "test" in span.get("tags", [])
        or str(span.get("trace_id", "")).startswith("tr_sim_")
        or str(span.get("trace_id", "")).startswith("tr_test_")
    )
    jev_result = None
    if not is_sim_or_test:
        jev_result = evaluate_with_jev(span)

    if jev_result is not None:
        eval_result = jev_result
        flag = eval_result["flag"]
        verdict_str = "Hallucination / contradiction detected" if flag else "Faithful to context & workspace"
        rationale = f"TypeSafe Jev-1.14 (System One): score={eval_result['score']:.2f} — {verdict_str}."
    else:
        if is_sim_or_test:
            _simulate_latency(span, seed=seed)
        score = nli_score(span, seed=seed)
        flag = score >= 0.5
        rationale = judge(span, seed=seed) if should_sample(span, seed=seed) else None

        eval_result = {
            "flag": flag,
            "score": round(score, 2),
            "model": config.NLI_MODEL_NAME,
            "evaluator_type": "nli_classifier",
            "evaluated_at": datetime.now(timezone.utc),
        }

    update_fields: dict[str, Any] = {
        "evaluations.hallucination": eval_result,
        "evaluations.judge_rationale": rationale,
        "evaluations.status": "completed",
    }

    # Cập nhật trace cha trước: nếu thất bại, span vẫn có thể được thử lại.
    trace_id = span.get("trace_id")
    if flag and trace_id is not None:
        DB.traces.update_one({"_id": trace_id}, {"$set": {"has_hallucination": True}})

    span_id = span.get("_id")
    if span_id is not None:
        query: dict[str, Any] = {"_id": span_id}
        claim_token = span.get("evaluations", {}).get("claim_token")
        if claim_token is not None:
            query.update({"evaluations.status": "processing", "evaluations.claim_token": claim_token})
        DB.spans.update_one(query, {
            "$set": update_fields,
            "$unset": {"evaluations.claim_token": "", "evaluations.claimed_at": ""},
        })

    return update_fields


def startup_cleanup(db: pymongo.database.Database, timeout_s: int = 60) -> int:
    """Quét và reset các span bị kẹt ở trạng thái processing quá timeout_s (mặc định 60s)."""
    cutoff = datetime.now(timezone.utc) - timedelta(seconds=timeout_s)
    query = {
        "evaluations.status": "processing",
        "$or": [
            {"evaluations.claimed_at": {"$lt": cutoff}},
            {"evaluations.claimed_at": {"$exists": False}},
            {"evaluations.claimed_at": None},
        ],
    }
    res = db.spans.update_many(query, {
        "$set": {"evaluations.status": "pending"},
        "$unset": {"evaluations.claim_token": "", "evaluations.claimed_at": ""},
    })
    if res.modified_count > 0:
        print(f"[eval_worker] Reset {res.modified_count} spans ket 'processing' ve 'pending'")
    return int(res.modified_count)


def _claim(query: dict[str, Any]) -> dict[str, Any] | None:
    """Atomically claim a pending span, assigning a unique ownership token."""
    return DB.spans.find_one_and_update(
        {**query, "evaluations.status": "pending"},
        {"$set": {
            "evaluations.status": "processing",
            "evaluations.claimed_at": datetime.now(timezone.utc),
            "evaluations.claim_token": uuid.uuid4().hex,
        }},
        return_document=ReturnDocument.AFTER,
    )


def _process_claimed(span: dict[str, Any], *, seed: int) -> bool:
    try:
        process_span(span, seed=seed)
        return True
    except Exception as exc:
        # Giữ claim ở trạng thái processing; tác vụ dọn claim quá hạn sẽ thử lại
        # sau thời gian chờ, tránh lặp liên tục trên span luôn lỗi.
        print(f"[eval_worker] Loi span {span.get('_id')}: {exc}")
        return False


def poll_once(batch_filter: str | None = None, *, seed: int = config.RANDOM_SEED) -> int:
    """Quét và xử lý tất cả các span đang pending trong database một lượt."""
    query: dict[str, Any] = {}
    if batch_filter:
        query["$or"] = [
            {"trace_id": {"$regex": f"^{re.escape(batch_filter)}"}},
            {"tags": batch_filter},
        ]

    processed = 0
    while True:
        span = _claim(query)
        if span is None:
            break
        if _process_claimed(span, seed=seed):
            processed += 1

    return processed


def poll_loop(
    batch_filter: str | None = None,
    interval_s: float = 0.5,
    *,
    seed: int = config.RANDOM_SEED,
) -> None:
    """Vòng lặp fallback polling định kỳ interval_s (mặc định 500ms)."""
    print(f"[eval_worker] Fallback polling moi {interval_s}s (Ctrl+C de dung)...")
    try:
        while True:
            startup_cleanup(DB)
            count = poll_once(batch_filter, seed=seed)
            if count == 0:
                time.sleep(interval_s)
    except KeyboardInterrupt:
        print("\n[eval_worker] Dung polling boi nguoi dung.")


def run(
    batch: str | None = None,
    *,
    poll: bool = False,
    once: bool = False,
    seed: int = config.RANDOM_SEED,
) -> int:
    """Chạy eval_worker: Change Streams (mặc định) hoặc fallback polling."""
    startup_cleanup(DB)

    if once:
        count = poll_once(batch, seed=seed)
        print(f"[eval_worker] Hoan tat xu ly {count} spans pending (--once).")
        return count

    if poll:
        poll_loop(batch, seed=seed)
        return 0

    try:
        pipeline = [{"$match": {"operationType": "insert"}}]
        print("[eval_worker] Bat dau watch MongoDB Change Streams tren spans...")
        # watch() mở con trỏ máy chủ trước khi quét span đang chờ. Các bản ghi
        # thêm trong lúc quét được giữ trong stream; claim nguyên tử đảm bảo
        # các trường hợp trùng lặp không gây ảnh hưởng.
        with DB.spans.watch(pipeline, max_await_time_ms=500) as stream:
            poll_once(batch, seed=seed)
            next_recovery = time.monotonic() + 5
            while stream.alive:
                change = stream.try_next()
                if change:
                    doc = change.get("fullDocument")
                    if doc and doc.get("evaluations", {}).get("status") == "pending":
                        if not batch or batch in doc.get("tags", []) or str(doc.get("trace_id", "")).startswith(batch):
                            span = _claim({"_id": doc["_id"]})
                            if span is not None:
                                _process_claimed(span, seed=seed)
                if time.monotonic() >= next_recovery:
                    startup_cleanup(DB)
                    poll_once(batch, seed=seed)
                    next_recovery = time.monotonic() + 5
    except (pymongo.errors.OperationFailure, pymongo.errors.PyMongoError) as exc:
        print(f"[eval_worker] Change Streams khong kha dung ({exc}). Chuyen sang fallback polling.")
        poll_loop(batch, seed=seed)
    except KeyboardInterrupt:
        print("\n[eval_worker] Dung worker boi nguoi dung.")

    return 0


def main() -> None:
    """CLI entrypoint cho eval_worker."""
    parser = argparse.ArgumentParser(description="TraceLeaf Eval Worker (P4b)")
    parser.add_argument(
        "--batch",
        type=str,
        default=None,
        help="Bo loc batch theo tag hoac trace_id prefix (tuy chon)",
    )
    parser.add_argument(
        "--poll",
        action="store_true",
        help="Bat buoc dung fallback polling thay vi Change Streams",
    )
    parser.add_argument(
        "--once",
        action="store_true",
        help="Chi xu ly cac span dang pending roi thoat, khong lap",
    )
    parser.add_argument(
        "--seed",
        type=int,
        default=config.RANDOM_SEED,
        help=f"Random seed (mac dinh: {config.RANDOM_SEED})",
    )
    args = parser.parse_args()

    run(batch=args.batch, poll=args.poll, once=args.once, seed=args.seed)


if __name__ == "__main__":
    main()
