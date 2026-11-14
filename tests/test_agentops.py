"""Agent Ops API: fixtures bo nho, khong can MongoDB."""
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

pytest.importorskip("flask")
from src import dashboard as dash


def evaluate(expr, doc):
    if isinstance(expr, str) and expr.startswith("$"):
        value = doc
        for part in expr[1:].split("."):
            value = value.get(part) if isinstance(value, dict) else None
        return value
    if isinstance(expr, list):
        return [evaluate(item, doc) for item in expr]
    if not isinstance(expr, dict):
        return expr
    for op, value in expr.items():
        if op == "$dateToString":
            return evaluate(value["date"], doc).strftime(value["format"])
        if op in ("$eq", "$in"):
            left, right = evaluate(value, doc)
            return left == right if op == "$eq" else left in right
        if op == "$and":
            return all(evaluate(value, doc))
        if op == "$cond":
            condition, yes, no = value
            return evaluate(yes if evaluate(condition, doc) else no, doc)
    return {key: evaluate(value, doc) for key, value in expr.items()}


class Collection:
    def __init__(self, rows):
        self.rows = rows

    def find(self, query, projection=None):
        return [row for row in self.rows if all(
            bounds["$gte"] <= row[key] <= bounds["$lte"]
            for key, bounds in query.items())]

    def aggregate(self, pipeline):
        rows = self.find(pipeline[0]["$match"])
        group = pipeline[1]["$group"]
        buckets = {}
        for row in rows:
            identity = evaluate(group["_id"], row)
            buckets.setdefault(str(identity), (identity, []))[1].append(row)
        result = []
        for identity, members in buckets.values():
            output = {"_id": identity}
            for key, accumulator in group.items():
                if key == "_id":
                    continue
                op, expr = next(iter(accumulator.items()))
                values = [evaluate(expr, row) for row in members]
                numbers = [v for v in values if isinstance(v, (int, float))]
                output[key] = sum(numbers) / len(numbers) if op == "$avg" else sum(numbers)
            result.append(output)
        return sorted(result, key=lambda row: str(row["_id"]))


@pytest.fixture
def client(monkeypatch):
    def make(tasks=(), calls=()):
        monkeypatch.setattr(dash, "DB", SimpleNamespace(tasks=Collection(tasks), llm_calls=Collection(calls)))
        return dash.app.test_client()
    return make


def test_empty(client):
    response = client().get("/api/agentops")
    assert response.status_code == 200
    assert response.get_json() == {
        "first_pass_approval_rate": 0, "avg_rounds": 0, "tasks_total": 0,
        "weekly": [], "latency_by_agent": [], "errors_by_agent": [], "tasks_per_day": []}


def test_metrics(client):
    at = datetime.now(timezone.utc) - timedelta(days=1)
    tasks = [
        {"created_at": at, "project": "alpha", "rounds": 1, "approval": {"decision": "approved"}},
        {"created_at": at, "project": "beta", "rounds": 3, "approval": {"decision": "rejected"}},
    ]
    calls = [dict(at=at, agent=agent, status=status, latency_ms=latency,
                  tokens_in=100, tokens_out=20, tokens_cached=30, equiv_cost_usd=.01)
             for agent, status, latency in [
                 ("codex", "ok", 100), ("codex", "quota", 300),
                 ("claude", "ok", 200), ("claude", "timeout", 400)]]
    d = client(tasks, calls).get("/api/agentops?days=30").get_json()
    assert d["first_pass_approval_rate"] == .5
    assert d["avg_rounds"] == 2
    assert d["tasks_total"] == 2
    assert d["weekly"] == [dict(week=at.strftime("%G-W%V"), tokens_in=400,
                                tokens_out=80, tokens_cached=120, equiv_cost_usd=.04)]
    assert d["latency_by_agent"] == [dict(agent="claude", p50=300, p95=390),
                                      dict(agent="codex", p50=200, p95=290)]
    assert d["errors_by_agent"] == [
        dict(agent="claude", counts=dict(ok=1, quota=0, auth=0, timeout=1, error=0), error_rate=.5),
        dict(agent="codex", counts=dict(ok=1, quota=1, auth=0, timeout=0, error=0), error_rate=.5)]
    assert d["tasks_per_day"] == [dict(day=at.strftime("%Y-%m-%d"), project=p, count=1)
                                   for p in ("alpha", "beta")]
    assert client(tasks, calls).get("/api/agentops?days=1").get_json()["tasks_total"] == 0


@pytest.mark.parametrize("days", ["0", "-1", "abc", "3651"])
def test_invalid_window(client, days):
    assert client().get("/api/agentops?days=" + days).status_code == 400


def test_no_decision_and_missing_latency(client):
    at = datetime.now(timezone.utc)
    d = client([dict(created_at=at, project="alpha", rounds=0, approval={})],
               [dict(at=at, agent="agy", status="auth")]).get("/api/agentops").get_json()
    assert d["first_pass_approval_rate"] == 0
    assert d["latency_by_agent"] == [dict(agent="agy", p50=0, p95=0)]
    assert d["errors_by_agent"][0]["error_rate"] == 1
