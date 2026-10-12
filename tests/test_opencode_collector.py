"""Test P2b: opencode_collector anh xa session that -> traces/spans.

Dung fixtures snapshot API v2 that (session glm-5.3-flash), mock HTTP
va MongoDB trong bo nho — khong can server/DB that.
"""

import json
from pathlib import Path

import pytest

import src.opencode_collector as oc

FIX = Path(__file__).parent / "fixtures"


def _load():
    session = json.loads((FIX / "opencode_session.json").read_text(encoding="utf-8"))["data"]
    messages = json.loads((FIX / "opencode_messages.json").read_text(encoding="utf-8"))["data"]
    return session, messages


class FakeColl:
    """Fake collection: replace_one upsert theo _id, dem theo filter don gian."""

    def __init__(self):
        self.docs: dict[str, dict] = {}

    def replace_one(self, filt, doc, upsert=False):
        self.docs[filt["_id"]] = doc

    def count_documents(self, filt):
        return sum(1 for d in self.docs.values() if _match(d, filt))

    def find_one(self, filt):
        for d in self.docs.values():
            if _match(d, filt):
                return d
        return None


def _match(doc, filt):
    for key, cond in filt.items():
        val = doc.get(key, None)
        if isinstance(cond, dict):
            for op, operand in cond.items():
                if op == "$in" and val not in operand:
                    return False
                if op == "$regex" and not str(val).startswith(operand.lstrip("^")):
                    return False
        elif isinstance(val, list):
            # Mongo match phan tu trong array
            if cond not in val:
                return False
        elif val != cond:
            return False
    return True


class FakeDB:
    def __init__(self):
        self.traces = FakeColl()
        self.spans = FakeColl()


@pytest.fixture()
def fakedb(monkeypatch):
    db = FakeDB()
    monkeypatch.setattr(oc, "DB", db)
    return db


@pytest.fixture()
def apimock(monkeypatch):
    session, messages = _load()

    def fake_get_json(base_url, path, params=None):
        if path == "/api/session":
            return {"data": [session]}
        if path.endswith("/message"):
            return {"data": messages, "cursor": {}}
        if path.startswith("/api/session/"):
            return {"data": session}
        raise AssertionError(f"unexpected path {path}")

    monkeypatch.setattr(oc, "_get_json", fake_get_json)
    return session, messages


def test_collect_counts_and_tags(fakedb, apimock):
    session, messages = apimock
    trace_ids = oc.collect("http://x", session["id"])
    assert trace_ids == [f"tr_oc_{session['id']}"]
    n_llm = sum(1 for m in messages if m.get("type") == "assistant")
    n_tool = sum(1 for m in messages for p in (m.get("content") or []) if p.get("type") == "tool")
    assert fakedb.spans.count_documents({"trace_id": trace_ids[0]}) == n_llm + n_tool
    assert fakedb.spans.count_documents({"tags": "opencode"}) == n_llm + n_tool
    trace = fakedb.traces.find_one({"_id": trace_ids[0]})
    assert trace["workspace_id"] == "ws_opencode"
    assert trace["conversation_id"] == session["id"]


def test_usage_mapping_and_reported_cost(fakedb, apimock):
    session, _ = apimock
    trace_id = oc.collect("http://x", session["id"])[0]
    span = fakedb.spans.find_one({"_id": "oc_msg_12e233f64001N404zCkt8xJDB0"})
    assert span is not None
    # tokens that: input 286 / output 372 / reasoning 90 / cache.read 166784
    # cache_read > input -> clamp ve input theo bat bien §6
    assert span["usage"] == {
        "input_tokens": 286,
        "output_tokens": 372,
        "cache_read_tokens": 286,
        "cache_write_tokens": 0,
        "reasoning_tokens": 90,
    }
    assert span["io"]["metadata"]["opencode_reported_cost"] == pytest.approx(0.00527742)
    assert span["model_config"]["response_model"] == "glm-5.3-flash"
    assert span["evaluations"] == {"status": "pending"}
    assert span["cost_usd"] is None


def test_tool_parent_and_error(fakedb, apimock):
    session, _ = apimock
    trace_id = oc.collect("http://x", session["id"])[0]
    tools = [d for d in fakedb.spans.docs.values() if d.get("span_kind") == "TOOL"]
    assert len(tools) == 1
    tool = tools[0]
    assert tool["_id"].startswith("oc_msg_12e232afc001TrI0LFYeYzQqJR_call_")
    assert tool["operation_name"] == "execute_tool"
    parent = fakedb.spans.find_one({"_id": tool["parent_span_id"]})
    assert parent is not None and parent["span_kind"] == "LLM"


def test_idempotent_collect_twice(fakedb, apimock):
    session, _ = apimock
    first = oc.collect("http://x", session["id"])
    second = oc.collect("http://x", session["id"])
    assert first == second
    assert fakedb.spans.count_documents({"trace_id": first[0]}) == 3


def test_no_session_raises(fakedb, monkeypatch):
    monkeypatch.setattr(oc, "_get_json", lambda *a, **k: {"data": []})
    with pytest.raises(RuntimeError):
        oc.collect("http://x", None)
