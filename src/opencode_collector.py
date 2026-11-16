"""TraceLeaf OpenCode Collector (P2b).

Keo session that tu OpenCode server REST (v2) va anh xa ve luoc do
traces/spans theo chuan OTel GenAI/OpenInference cua do an.
Chi doc (GET), khong tu tao session/prompt.

API that da doi chieu (OpenCode v2.0.26, prefix /api):
- GET /api/session -> {data: [session]} (session phang: id, projectID,
  agent, model{id,providerID}, cost, tokens{input,output,reasoning,
  cache{read,write}}, time{created,updated}, title, location{directory})
- GET /api/session/<id>/message -> {data: [message], cursor: {next,previous}}
  message phang: id, type (user/assistant/system), time{created,streamed,
  completed}, agent, model{id,providerID}, content[] (text/tool/reasoning...),
  finish, cost, tokens (nhu session)
- tool-call nam trong content[] cua assistant: {type tool, id call_*,
  name, state{status,input,output,error}, time{created,ran,completed}}
- Auth: HTTP Basic user "opencode" + OPENCODE_SERVER_PASSWORD (neu serve dat).

Luu y semantics tokens: input cua OpenCode KHONG gom cache.read —
collector map input_tokens = input + cache.read (giu tong that + thoa
bat bien cache_read <= input_tokens §6).
"""

from __future__ import annotations

import argparse
import base64
from datetime import datetime, timezone
import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Any

import pymongo
import pymongo.database

from src import config

# Workspace riêng cho nguồn thật, tách khỏi ws_banking của simulator
WORKSPACE_OPENCODE = "ws_opencode"
TAGS = ["opencode", "production"]

# MongoClient và Database dùng chung ở cấp module (giống simulator)
CLIENT: pymongo.MongoClient = pymongo.MongoClient(config.MONGO_URI)
DB: pymongo.database.Database = CLIENT[config.DB_NAME]


def _auth_headers() -> dict[str, str]:
    """Header Accept JSON + Basic auth neu co password (env tuy chon)."""
    headers = {"Accept": "application/json"}
    password = os.getenv("OPENCODE_SERVER_PASSWORD", "")
    user = os.getenv("OPENCODE_SERVER_USERNAME", "opencode")
    if password:
        token = base64.b64encode(f"{user}:{password}".encode()).decode()
        headers["Authorization"] = f"Basic {token}"
    return headers


def _get_json(base_url: str, path: str, params: dict[str, Any] | None = None) -> Any:
    """GET JSON, raise RuntimeError kem status khi loi."""
    url = base_url.rstrip("/") + path
    if params:
        url += "?" + urllib.parse.urlencode({k: v for k, v in params.items() if v is not None})
    req = urllib.request.Request(url, headers=_auth_headers())
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            return json.loads(resp.read().decode())
    except urllib.error.HTTPError as exc:
        raise RuntimeError(f"GET {path} -> HTTP {exc.code}") from exc
    except urllib.error.URLError as exc:
        # Server dừng/khởi động lại giữa demo live — watch() phải tiếp tục chạy thay vì lỗi
        raise RuntimeError(f"GET {path} -> loi ket noi: {exc.reason}") from exc


def _unwrap_list(payload: Any) -> list[dict[str, Any]]:
    """API v2 boc list trong {data: [...]}; giu tuong thich list tran."""
    if isinstance(payload, dict) and isinstance(payload.get("data"), list):
        return payload["data"]
    if isinstance(payload, list):
        return payload
    return []


def _list_sessions(base_url: str) -> list[dict[str, Any]]:
    return _unwrap_list(_get_json(base_url, "/api/session"))


def _get_session(base_url: str, session_id: str) -> dict[str, Any]:
    payload = _get_json(base_url, f"/api/session/{session_id}")
    if isinstance(payload, dict) and isinstance(payload.get("data"), dict):
        return payload["data"]
    if isinstance(payload, dict):
        return payload
    raise RuntimeError(f"session {session_id} tra ve shape la")


def _get_messages(base_url: str, session_id: str, limit: int = 200) -> list[dict[str, Any]]:
    """Loop cursor next den het trang (API tra {data, cursor})."""
    messages: list[dict[str, Any]] = []
    cursor: str | None = None
    seen_ids: set[str] = set()
    seen_cursors: set[str] = set()
    while True:
        params: dict[str, Any] = {"limit": limit}
        if cursor:
            params["cursor"] = cursor
        payload = _get_json(base_url, f"/api/session/{session_id}/message", params)
        batch = _unwrap_list(payload)
        for msg in batch:
            mid = msg.get("id", "")
            if mid and mid not in seen_ids:
                seen_ids.add(mid)
                messages.append(msg)
        nxt = payload.get("cursor", {}).get("next") if isinstance(payload, dict) else None
        if not nxt or nxt in seen_cursors:
            break
        seen_cursors.add(nxt)
        cursor = nxt
    # Sắp xếp theo time.created để user trước assistant đúng thứ tự hội thoại
    messages.sort(key=lambda m: m.get("time", {}).get("created", 0))
    return messages


def _millis_to_dt(value: Any) -> datetime:
    """Millis UTC -> datetime aware; thieu thi tra epoch (khong dung now)."""
    try:
        return datetime.fromtimestamp(int(value) / 1000, tz=timezone.utc)
    except (TypeError, ValueError):
        return datetime.fromtimestamp(0, tz=timezone.utc)


def _as_int(value: Any) -> int:
    try:
        return max(0, int(value))
    except (TypeError, ValueError):
        return 0


def _map_usage(tokens: dict[str, Any]) -> dict[str, int]:
    """tokens v2 {input,output,reasoning,cache{read,write}} -> usage 5 int.

    OpenCode v2 bao input KHONG gom cache.read (khac convention OTel ma
    schema dung), nen input_tokens = input + cache.read de (a) giu dung
    tong token tinh phi khi doi chieu cost voi OpenCode, (b) van thoa bat
    bien §6 cache_read la tap con cua input.
    """
    cache = tokens.get("cache", {}) if isinstance(tokens, dict) else {}
    cache_read = _as_int(cache.get("read", 0))
    usage = {
        "input_tokens": _as_int(tokens.get("input", 0)) + cache_read,
        "output_tokens": _as_int(tokens.get("output", 0)),
        "cache_read_tokens": cache_read,
        "cache_write_tokens": _as_int(cache.get("write", 0)),
        "reasoning_tokens": _as_int(tokens.get("reasoning", 0)),
    }
    # Bất biến kinh tế §6: cache_read là tập con của input
    usage["cache_read_tokens"] = min(usage["cache_read_tokens"], usage["input_tokens"])
    return usage


def _text_of(parts: list[dict[str, Any]], kind: str = "text") -> str:
    texts = [p.get("text", "") for p in parts if p.get("type") == kind and p.get("text")]
    return "\n".join(texts)


def _build_llm_span(
    span_id: str,
    trace_id: str,
    message: dict[str, Any],
    user_text: str,
    tool_messages: list[dict[str, Any]] | None = None,
    project_id: str | None = None,
) -> dict[str, Any]:
    """1 message assistant -> 1 span LLM chat."""
    model = message.get("model", {}) or {}
    msg_time = message.get("time", {}) or {}
    start_time = _millis_to_dt(msg_time.get("created"))
    end_time = _millis_to_dt(msg_time.get("completed", msg_time.get("streamed", msg_time.get("created"))))
    duration_ms = max(0, int((end_time - start_time).total_seconds() * 1000))
    content = message.get("content", []) or []
    tool_names = [p.get("name", "") for p in content if p.get("type") == "tool"]

    return {
        "_id": span_id,
        "trace_id": trace_id,
        "parent_span_id": None,
        "name": f"chat {model.get('id', 'unknown')}",
        "span_kind": "LLM",
        "operation_name": "chat",
        "provider": str(model.get("providerID", "unknown")),
        "start_time": start_time,
        "end_time": end_time,
        "duration_ms": int(duration_ms),
        # API không báo TTFT riêng
        "latency_metrics": {"ttft_ms": 0, "total_ms": int(duration_ms)},
        "model_config": {
            "request_model": str(model.get("id", "unknown")),
            "response_model": str(model.get("id", "unknown")),
        },
        "usage": _map_usage(message.get("tokens", {}) or {}),
        "cost_usd": None,
        "io": {
            "input": {
                "messages": (
                    ([{"role": "user", "content": user_text}] if user_text else [])
                    + list(tool_messages or [])
                )
            },
            "output": {
                "finish_reasons": [message.get("finish", "stop")],
                "content": _text_of(content),
                "tool_calls": tool_names,
            },
            # Cost OpenCode tự tính, P3/demo 10 đối chiếu sau
            "metadata": {
                "opencode_reported_cost": message.get("cost"),
                **({"project_id": project_id} if project_id else {}),
            },
        },
        "evaluations": {"status": "pending"},
        "status": {"code": "OK"},
        "tags": list(TAGS),
        "created_at": start_time,
    }


def _build_tool_span(
    span_id: str,
    trace_id: str,
    parent_span_id: str,
    llm_start: datetime,
    part: dict[str, Any],
) -> dict[str, Any]:
    """1 tool-call trong content[] -> 1 span TOOL con cua span LLM."""
    state = part.get("state", {}) or {}
    ptime = part.get("time", {}) or {}
    start_time = _millis_to_dt(ptime.get("created", ptime.get("ran")))
    end_time = _millis_to_dt(ptime.get("completed", ptime.get("ran")))
    duration_ms = max(0, int((end_time - start_time).total_seconds() * 1000))
    status = str(state.get("status", ""))
    is_error = status == "error"

    return {
        "_id": span_id,
        "trace_id": trace_id,
        "parent_span_id": parent_span_id,
        "name": str(part.get("name", "tool")),
        "span_kind": "TOOL",
        "operation_name": "execute_tool",
        "start_time": start_time,
        "end_time": end_time,
        "duration_ms": int(duration_ms),
        "cost_usd": None,
        "io": {
            "input": {"tool_name": part.get("name", ""), "arguments": state.get("input", {})},
            "output": {"result": state.get("output", state.get("error", ""))},
        },
        "evaluations": {"status": "pending"},
        "status": {"code": "ERROR" if is_error else "OK"},
        "tags": list(TAGS),
        "created_at": llm_start,
    }


def _build_trace(
    session: dict[str, Any],
    messages: list[dict[str, Any]],
    trace_id: str,
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """1 session -> 1 trace + spans LLM/TOOL; totals 0 theo D6 de cost_engine $inc."""
    location = session.get("location", {}) or {}
    project_id = str(location.get("directory", session.get("projectID", "unknown")))
    stime = session.get("time", {}) or {}
    start_time = _millis_to_dt(stime.get("created"))
    end_time = _millis_to_dt(stime.get("updated", stime.get("created")))
    first_llm: str | None = None
    spans: list[dict[str, Any]] = []
    last_user_text = ""
    turn_tool_messages: list[dict[str, Any]] = []

    for msg in messages:
        mtype = msg.get("type", "")
        if mtype == "user":
            # Nội dung user riêng của message: nhớ để gắn vào span LLM kế tiếp
            text = msg.get("text", "") or _text_of(msg.get("content", []) or [])
            if text:
                last_user_text = text
            turn_tool_messages = []
            continue
        if mtype != "assistant":
            continue
        span_id = f"oc_{msg.get('id', 'unknown')}"
        if first_llm is None:
            first_llm = span_id
        llm = _build_llm_span(span_id, trace_id, msg, last_user_text, turn_tool_messages, project_id)
        spans.append(llm)
        for part in msg.get("content", []) or []:
            if part.get("type") != "tool":
                continue
            call_id = str(part.get("id", part.get("callID", "tool")))
            tool_span = _build_tool_span(f"{span_id}_{call_id}", trace_id, span_id, llm["start_time"], part)
            spans.append(tool_span)
            t_name = str(part.get("name", "tool"))
            t_args = (part.get("state") or {}).get("input", {})
            t_out = str((part.get("state") or {}).get("output", "") or "")[:600]
            summary = f"{t_name}({json.dumps(t_args, ensure_ascii=False)})"
            if t_out:
                summary += f" -> {t_out}"
            turn_tool_messages.append({"role": "tool", "content": summary})
    if spans:
        start_time = min(s["start_time"] for s in spans)
        end_time = max(s["end_time"] for s in spans)
    duration_ms = max(0, int((end_time - start_time).total_seconds() * 1000))

    trace = {
        "_id": trace_id,
        "workspace_id": WORKSPACE_OPENCODE,
        "project_id": str(location.get("directory", session.get("projectID", "unknown"))),
        "conversation_id": str(session.get("id", trace_id)),
        "session_id": str(session.get("id", trace_id)),
        "user_id": "opencode",
        "start_time": start_time,
        "end_time": end_time,
        "duration_ms": int(duration_ms),
        "status": "success",
        "root_span_id": first_llm or trace_id,
        "total_tokens": {"input": 0, "output": 0, "cache_read": 0, "cache_write": 0, "reasoning": 0},
        "total_cost_usd": 0.0,
        "has_error": any(s["status"]["code"] == "ERROR" for s in spans),
        "has_hallucination": False,
        "tags": list(TAGS),
        "created_at": start_time,
    }
    return trace, spans


def collect(base_url: str, session_id: str | None = None) -> list[str]:
    """Keo 1 session (mac dinh: session moi nhat) va upsert vao MongoDB.

    Idempotent: _id oc_* + replace_one upsert — chay lai khong nhan doi.
    Tra ve [trace_id].
    """
    sessions = _list_sessions(base_url)
    if not sessions:
        raise RuntimeError("server khong co session nao")
    if session_id is None:
        sessions_sorted = sorted(sessions, key=lambda s: s.get("time", {}).get("updated", 0), reverse=True)
        session = sessions_sorted[0]
        session_id = session["id"]
    else:
        session = next((s for s in sessions if s.get("id") == session_id), None)
        if session is None:
            session = _get_session(base_url, session_id)

    trace_id = f"tr_oc_{session_id}"
    messages = _get_messages(base_url, session_id)
    trace, spans = _build_trace(session, messages, trace_id)
    def persist(mongo_session):
        existing_trace = DB.traces.find_one({"_id": trace_id}, session=mongo_session)
        replacement = dict(trace)
        if existing_trace:
            replacement["total_tokens"] = existing_trace.get("total_tokens", replacement["total_tokens"])
            replacement["total_cost_usd"] = existing_trace.get("total_cost_usd", replacement["total_cost_usd"])
            replacement["has_hallucination"] = bool(existing_trace.get("has_hallucination", False))

        existing_spans = {
            s["_id"]: s
            for s in DB.spans.find({"trace_id": trace_id}, session=mongo_session)
        }
        updated_spans = []
        for original in spans:
            s = dict(original)
            old = existing_spans.get(s["_id"])
            if old:
                if "_applied_cost_usd" in old:
                    s["_applied_cost_usd"] = old["_applied_cost_usd"]
                    s["_applied_usage"] = old.get("_applied_usage") or {}
                elif isinstance(old.get("cost_usd"), (int, float)):
                    s["_applied_cost_usd"] = old["cost_usd"]
                    s["_applied_usage"] = old.get("usage") or {}
                if (isinstance(old.get("cost_usd"), (int, float))
                        and old.get("usage") == s.get("usage")
                        and old.get("model_config") == s.get("model_config")
                        and (old.get("start_time").replace(tzinfo=timezone.utc)
                             if old.get("start_time") and old["start_time"].tzinfo is None
                             else old.get("start_time")) == s.get("start_time")):
                    s["cost_usd"] = old["cost_usd"]
                    if "pricing_id" in old:
                        s["pricing_id"] = old["pricing_id"]
                if (old.get("evaluations") or {}).get("status") == "completed" and old.get("io") == s.get("io"):
                    s["evaluations"] = old["evaluations"]
            updated_spans.append(s)
        if updated_spans:
            replacement["has_hallucination"] = any(
                bool(((s.get("evaluations") or {}).get("hallucination") or {}).get("flag"))
                for s in updated_spans
            )
        DB.traces.replace_one({"_id": trace_id}, replacement, upsert=True, session=mongo_session)
        if updated_spans:
            ops = [pymongo.ReplaceOne({"_id": s["_id"]}, s, upsert=True) for s in updated_spans]
            DB.spans.bulk_write(ops, ordered=False, session=mongo_session)

    with DB.client.start_session() as mongo_session:
        mongo_session.with_transaction(persist, write_concern=pymongo.write_concern.WriteConcern("majority"))
    return [trace_id]


def watch(base_url: str, interval_s: int = 10) -> None:
    """Poll moi interval_s, upsert session moi/thay doi (demo live)."""
    seen: set[str] = set()
    print(f"[collector] watch {base_url} moi {interval_s}s (Ctrl+C de dung)")
    while True:
        try:
            sessions = _list_sessions(base_url)
        except RuntimeError as exc:
            print(f"[collector] loi poll: {exc}")
            time.sleep(interval_s)
            continue
        for session in sessions:
            sid = session.get("id", "")
            updated = session.get("time", {}).get("updated", 0)
            key = f"{sid}:{updated}"
            if key in seen:
                continue
            try:
                trace_ids = collect(base_url, sid)
                seen.add(key)
                n = DB.spans.count_documents({"trace_id": trace_ids[0]})
                print(f"[collector] {sid} -> {trace_ids[0]} ({n} spans)")
            except RuntimeError as exc:
                print(f"[collector] bo qua {sid}: {exc}")
        time.sleep(interval_s)


def _print_summary(trace_ids: list[str]) -> None:
    for trace_id in trace_ids:
        n = DB.spans.count_documents({"trace_id": trace_id})
        n_llm = DB.spans.count_documents({"trace_id": trace_id, "span_kind": "LLM"})
        n_tool = DB.spans.count_documents({"trace_id": trace_id, "span_kind": "TOOL"})
        print(f"trace {trace_id}: {n} spans ({n_llm} LLM + {n_tool} TOOL)")


def main() -> None:
    """CLI entrypoint cho collector."""
    parser = argparse.ArgumentParser(description="TraceLeaf OpenCode Collector")
    parser.add_argument("--session", type=str, default=None, help="Session ID can ingest (mac dinh: moi nhat)")
    parser.add_argument(
        "--base-url",
        type=str,
        default=os.getenv("OPENCODE_BASE_URL", "http://127.0.0.1:4096"),
        help="Base URL OpenCode server",
    )
    parser.add_argument("--watch", action="store_true", help="Poll lien tuc cho demo live")
    parser.add_argument("--interval", type=int, default=10, help="Chu ky poll giay (mac dinh: 10)")

    args = parser.parse_args()
    if args.watch:
        watch(args.base_url, args.interval)
    else:
        trace_ids = collect(args.base_url, args.session)
        print(f"Collected {len(trace_ids)} session that (tag opencode)")
        _print_summary(trace_ids)


if __name__ == "__main__":
    main()
