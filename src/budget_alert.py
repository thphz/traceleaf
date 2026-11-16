"""Module budget_alert — quan tri ngan sach 3 tang va circuit breaker.

Dac ta:
- Tang 1: theo doi dinh muc va cap nhat nguyen tu $inc vao budgets.current_spend_usd.
- Tang 2: canh bao phan tang (50%, 80%, 100%) chong lap canh bao bang mang triggered[].
- Tang 3: burn-rate anomaly va circuit breaker ngat provider khi trace vuot nguong span.
"""

from datetime import datetime, timedelta, timezone
import json
import os
import threading
import time
from typing import Any
import urllib.request
import urllib.error

from pymongo import MongoClient, ReturnDocument

from src import config

# Spec §5.6.1: ngưỡng burn rate = budget_limit / 10 mỗi phút
BURN_RATE_DIVISOR = 10

# MongoClient dùng chung ở cấp module theo AGENTS §10.2
CLIENT: MongoClient = MongoClient(config.MONGO_URI)
DB = CLIENT[config.DB_NAME]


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



def _level_name(t: float) -> str:
    """Chuyen doi ti le nguong sang chuoi ten level (WARN_50, WARN_80, HARD_100)."""
    if t < 1.0:
        return f"WARN_{round(t * 100)}"
    return "HARD_100"


def charge(workspace: str, amount_usd: float, *, trace_id: str | None = None,
           _db=None, _session=None, _breaker_reason: str | None = None) -> list[str]:
    """Tru chi phi vao ngan sach workspace va kiem tra nguong canh bao.

    Args:
        workspace: Ma workspace (workspace_id).
        amount_usd: So tien can tru (USD, >= 0).
        trace_id: Ma trace hien tai (tuy chon) dung cho kiem tra circuit breaker.

    Returns:
        Danh sach cac muc canh bao moi duoc ban trong lan goi nay (khong gom CIRCUIT_BREAKER).
    """
    if amount_usd < 0:
        raise ValueError(f"amount_usd khong duoc am, nhan {amount_usd}")

    db = DB if _db is None else _db
    doc = db.budgets.find_one_and_update(
        {"workspace_id": workspace},
        {"$inc": {"current_spend_usd": amount_usd}},
        return_document=ReturnDocument.AFTER, session=_session,
    )
    if doc is None:
        if _session is not None:
            raise ValueError(f"Unknown workspace: {workspace}")
        print(f"[WARN] Unknown workspace: {workspace}")
        return []

    current_spend = float(doc.get("current_spend_usd", 0.0))
    budget_limit = float(doc.get("budget_limit_usd", 0.0))
    ratio = (current_spend / budget_limit) if budget_limit > 0 else 0.0

    fired_levels: list[str] = []

    # Tầng 2: Kiểm tra các mốc cảnh báo theo thứ tự tăng dần
    for t in sorted(config.ALERT_THRESHOLDS):
        if ratio + 1e-9 >= t:
            level = _level_name(t)
            # Cập nhật có điều kiện để đảm bảo mỗi level chỉ được bắn đúng 1 lần
            res = db.budgets.update_one(
                {"workspace_id": workspace, "triggered": {"$ne": level}},
                {"$push": {"triggered": level}}, session=_session,
            )
            if res.modified_count == 1:
                fired_levels.append(level)
                tag = "[ALERT 100% HARD]" if level == "HARD_100" else f"[ALERT {round(t * 100)}%]"
                msg = f"{tag} {workspace} spend {current_spend:.2f}/{budget_limit:.2f} USD ({ratio * 100:.1f}%)"
                alert_doc: dict[str, Any] = {
                    "workspace_id": workspace,
                    "level": level,
                    "ratio": round(ratio, 4),
                    "spend_usd": round(current_spend, 5),
                    "limit_usd": budget_limit,
                    "message": msg,
                    "at": datetime.now(timezone.utc),  # Runtime metadata, loại khỏi kiểm tra tính tất định
                }
                db.alerts.insert_one(alert_doc, session=_session)
                if _session is None:
                    print(msg)

    reason = _breaker_reason
    if _session is None and trace_id is not None:
        reason = breaker_reason(trace_id)
    if reason:
        trip(workspace, reason, _db=db, _session=_session)
    return fired_levels


def breaker_reason(trace_id: str) -> str | None:
    """Evaluate the external semantic service outside transaction retries."""
    ok_spans = DB.spans.count_documents({
        "trace_id": trace_id, "status.code": {"$ne": "CIRCUIT_OPEN"},
    })
    if ok_spans >= config.CIRCUIT_BREAKER_MAX_SPANS:
        return "span_count_exceeded"
    if ok_spans >= 10 and check_semantic_loop_with_jev(trace_id):
        return "semantic_loop_detected"
    return None


def check_semantic_loop_with_jev(trace_id: str) -> bool:
    """Kiem tra xem chuoi suy luan cua trace co bi ket vong lap (stuck loop) bang Jev-1.14 khong.

    Dung primitive choice cua TypeSafe de danh gia:
    ['progressing', 'stuck_loop'] voi chi phi $0.042/1M input, $0 output.
    """
    global _last_rl_log, _last_err_log
    # 1. Kiểm tra opt-in từ config (mặc định: False)
    if not getattr(config, "ENABLE_EXTERNAL_EVAL", False):
        return False

    # 2. Dữ liệu mô phỏng hoặc test tuân thủ tính tất định (AGENTS.md §5 & §6), bỏ qua gọi API ngoài
    if trace_id.startswith("tr_sim_") or trace_id.startswith("tr_test_"):
        return False
    api_key = config.OPENROUTER_API_KEY
    if not api_key:
        return False

    spans = list(
        DB.spans.find({"trace_id": trace_id}, {"operation_name": 1, "name": 1, "status": 1})
        .sort([("start_time", -1), ("_id", -1)])
        .limit(20)
    )
    if len(spans) < 10:
        return False

    # 3. Kiểm tra rate limiter an toàn luồng theo process (sau khi thỏa điều kiện spans >= 10, trước khi gọi HTTP)
    if not RATE_LIMITER.acquire():
        now = time.monotonic()
        with _log_lock:
            if now - _last_rl_log >= 10.0:
                _last_rl_log = now
                print(
                    f"[budget_alert] Semantic loop rate limit active "
                    f"({RATE_LIMITER.max_calls}/{int(RATE_LIMITER.window_seconds)}s). Fallback to span count."
                )
        return False

    names = [s.get("operation_name") or s.get("name") or "op" for s in reversed(spans)]
    summary = " -> ".join(names[-12:])

    req_body = {
        "model": "typesafe/jev-1.14",
        "state": f"Recent sequence of agent operations: {summary}",
        "questions": {
            "loop_status": {
                "type": "choice",
                "instructions": "Determine if the agent is stuck in an infinite repetitive loop or progressing constructively.",
                "criteria": {
                    "stuck_loop": "Agent is repeating the exact same operations or tools with no forward progress",
                    "progressing": "Agent is executing varied steps and making progress towards its goal",
                },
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
            "X-Title": "TraceLeaf Guardrails",
        },
    )

    try:
        with urllib.request.urlopen(req, timeout=3.0) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            choice = data.get("answers", {}).get("loop_status", {}).get("choice")
            return choice == "stuck_loop"
    except Exception as exc:
        now = time.monotonic()
        with _log_lock:
            if now - _last_err_log >= 10.0:
                _last_err_log = now
                print(f"[budget_alert] Semantic loop API unavailable ({type(exc).__name__}). Fallback to span count.")
        return False


def is_open(workspace: str) -> bool:
    """Kiem tra xem circuit breaker cua workspace da mo hay chua."""
    doc = DB.budgets.find_one({"workspace_id": workspace}, {"circuit_breaker_open": 1})
    if not doc:
        return False
    return bool(doc.get("circuit_breaker_open", False))


def trip(workspace: str, reason: str, *, _db=None, _session=None) -> None:
    """Kich hoat circuit breaker cho workspace, ghi alert va log."""
    db = DB if _db is None else _db
    budget_doc = db.budgets.find_one_and_update(
        {"workspace_id": workspace, "circuit_breaker_open": {"$ne": True}},
        {
            "$set": {"circuit_breaker_open": True},
            "$push": {"triggered": "CIRCUIT_BREAKER"},
        },
        return_document=ReturnDocument.AFTER, session=_session,
    )
    if budget_doc is not None:
        msg = f"[CIRCUIT BREAKER] {workspace} tripped: {reason}"
        spend_usd = float(budget_doc.get("current_spend_usd", 0.0))
        limit_usd = float(budget_doc.get("budget_limit_usd", 0.0))
        ratio = (spend_usd / limit_usd) if limit_usd > 0 else 0.0

        alert_doc: dict[str, Any] = {
            "workspace_id": workspace,
            "level": "CIRCUIT_BREAKER",
            "ratio": round(ratio, 4),
            "spend_usd": round(spend_usd, 5),
            "limit_usd": limit_usd,
            "reason": reason,
            "message": msg,
            "at": datetime.now(timezone.utc),  # Runtime metadata, loại khỏi kiểm tra tính tất định
        }
        db.alerts.insert_one(alert_doc, session=_session)
        if _session is None:
            print(msg)



def check_burn_rate(
    workspace: str,
    window_s: int = 60,
    *,
    until: datetime | None = None,
) -> bool:
    """Kiem tra toc do chi tieu (burn rate) trong cua so thoi gian window_s.

    Args:
        workspace: Ma workspace can kiem tra.
        window_s: Cua so thoi gian kiem tra tinh bang giay (mac dinh 60s).
        until: Moc thoi gian ket thuc cua so (mac dinh la start_time moi nhat cua span da tinh phi).

    Returns:
        True neu spend > limit va da trip circuit breaker, False neu binh thuong.
    """
    trace_ids = [t["_id"] for t in DB.traces.find({"workspace_id": workspace}, {"_id": 1})]
    if not trace_ids:
        return False

    if until is None:
        # Mặc định mốc đến là start_time mới nhất của span đã tính phí để giữ tính tất định
        latest_span = DB.spans.find_one(
            {"trace_id": {"$in": trace_ids}, "cost_usd": {"$type": "number"}},
            sort=[("start_time", -1)],
        )
        if not latest_span or "start_time" not in latest_span:
            return False
        until = latest_span["start_time"]

    window_start = until - timedelta(seconds=window_s)
    pipeline = [
        {
            "$match": {
                "trace_id": {"$in": trace_ids},
                "cost_usd": {"$type": "number"},
                "start_time": {"$gt": window_start, "$lte": until},
            }
        },
        {
            "$group": {
                "_id": None,
                "total_spend": {"$sum": "$cost_usd"},
            }
        },
    ]
    res = list(DB.spans.aggregate(pipeline))
    spend = float(res[0]["total_spend"]) if res else 0.0

    doc = DB.budgets.find_one({"workspace_id": workspace})
    if not doc:
        return False
    budget_limit_usd = float(doc.get("budget_limit_usd", config.BUDGET_LIMIT_USD))
    limit = (budget_limit_usd / BURN_RATE_DIVISOR) * (window_s / 60.0)

    if spend > limit:
        trip(workspace, "burn_rate_exceeded")
        return True
    return False
