"""Read-only snapshot reconciliation of retained TraceLeaf data."""
from __future__ import annotations

import argparse
from datetime import datetime, timedelta, timezone
from decimal import Decimal
import json
import math
from pathlib import Path
import time
from typing import Any
from uuid import uuid4

from bson.decimal128 import Decimal128
from pymongo import MongoClient
from pymongo.write_concern import WriteConcern

from src import config, history_report as history

EPSILON = Decimal('0.000001')
STATUSES = ('MATCH', 'REFRESH_REQUIRED', 'MISMATCH', 'INSUFFICIENT_EVIDENCE')
PRIORITY = {'MATCH': 0, 'INSUFFICIENT_EVIDENCE': 1, 'REFRESH_REQUIRED': 2, 'MISMATCH': 3}


def _amount(value):
    if isinstance(value, bool):
        return None
    if isinstance(value, Decimal128):
        value = value.to_decimal()
    elif isinstance(value, (int, float, Decimal)):
        value = Decimal(str(value))
    else:
        return None
    if not value.is_finite():
        return None
    try:
        if not math.isfinite(float(value)):
            return None
    except (OverflowError, ValueError):
        return None
    return value


def _json_amount(value):
    value = _amount(value)
    return float(value) if value is not None else None


def _iso(value):
    if not isinstance(value, datetime):
        return None
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc).isoformat().replace('+00:00', 'Z')


def _id(value):
    return None if value is None else str(value)


def _priced_cost_expr():
    return {'$let': {'vars': {'converted': {'$convert': {'input': '$cost_usd', 'to': 'double', 'onError': None, 'onNull': None}}},
                     'in': {'$and': [{'$isNumber': '$cost_usd'}, {'$not': [{'$in': ['$$converted', [None, float('nan'), float('inf'), float('-inf')]]}]}]}}}


def _consume(cursor):
    try:
        return list(cursor)
    finally:
        cursor.close()


def _read_trace_rows(db, *, session, workspace):
    pipeline = []
    if workspace is not None:
        pipeline.append({'$match': {'workspace_id': workspace}})
    pipeline += [
        {'$lookup': {'from': 'spans', 'localField': '_id', 'foreignField': 'trace_id', 'pipeline': [
            {'$set': {'_priced': _priced_cost_expr()}},
            {'$group': {'_id': None, 'span_count': {'$sum': 1},
                        'priced_span_count': {'$sum': {'$cond': ['$_priced', 1, 0]}},
                        'unpriced_span_count': {'$sum': {'$cond': ['$_priced', 0, 1]}},
                        'retained_cost_usd': {'$sum': {'$cond': ['$_priced', '$cost_usd', 0]}},
                        'staging_span_count': {'$sum': {'$cond': [{'$in': ['staging', {'$cond': [{'$isArray': '$tags'}, '$tags', []]}]}, 1, 0]}}}},
        ], 'as': 'stats'}},
        {'$project': {'workspace_id': 1, 'tags': 1, 'total_cost_usd': 1, 'stats': {'$arrayElemAt': ['$stats', 0]}}},
    ]
    return _consume(db.traces.aggregate(pipeline, session=session))


def _detail(kind, identifier, workspace, status, reasons, observed, delta=None):
    return {'entity_type': kind, 'entity_id': identifier, 'workspace_id': _id(workspace),
            'status': status, 'reason_codes': reasons, 'observed': observed, 'delta_usd': _json_amount(delta)}


def _check(name, checked, matched, details, *, empty_reason=None, forced=None):
    details.sort(key=lambda d: (d['entity_type'], json.dumps(d['entity_id'], sort_keys=True, ensure_ascii=False)))
    reasons = []
    for detail in details:
        for reason in detail['reason_codes']:
            if reason not in reasons:
                reasons.append(reason)
    if empty_reason and not reasons:
        reasons.append(empty_reason)
    status = forced or (max((d['status'] for d in details), key=PRIORITY.get) if details else ('INSUFFICIENT_EVIDENCE' if empty_reason else 'MATCH'))
    return {'id': name, 'status': status, 'checked_count': checked, 'matched_count': matched, 'reason_codes': reasons, 'details': details}


def _history_key(row):
    key = row['_id']
    return {k: (key[k].date().isoformat() if k == 'day' and isinstance(key.get(k), datetime) else key.get(k)) for k in history.DIMENSIONS}


def _history_counters(row):
    if row is None:
        return None
    return {k: (_json_amount(row.get(k)) if k == 'cost_usd' else row.get(k)) for k in history.COUNTERS}


def _history_check(catalog, rows, invalid, raw):
    if catalog == 'absent':
        return _check('history_consistency', 0, 0, [], empty_reason='history_not_built', forced='REFRESH_REQUIRED')
    if catalog != 'compatible' or invalid:
        details = [_detail('history_bucket', _id(r.get('_id')), r.get('workspace_id'), 'INSUFFICIENT_EVIDENCE', ['history_schema_incompatible'], {}, None) for r in invalid]
        return _check('history_consistency', 0, 0, details, empty_reason='history_schema_incompatible', forced='INSUFFICIENT_EVIDENCE')
    metadata = [r for r in rows if r.get('_id') == 'metadata' or r.get('doc_type') == 'metadata']
    if not metadata:
        return _check('history_consistency', 0, 0, [], empty_reason='history_not_built', forced='REFRESH_REQUIRED')
    stored = [r for r in rows if r.get('doc_type') == 'bucket']
    def keyed(items):
        return {json.dumps(_history_key(r), sort_keys=True, ensure_ascii=False): r for r in items}
    source_map, stored_map = keyed(raw), keyed(stored)
    details = []
    matched = 0
    keys = sorted(source_map.keys() | stored_map.keys())
    for encoded in keys:
        source, saved = source_map.get(encoded), stored_map.get(encoded)
        key = json.loads(encoded)
        sc = _amount(source.get('cost_usd')) if source else None
        tc = _amount(saved.get('cost_usd')) if saved else None
        delta = tc - sc if sc is not None and tc is not None else None
        invalid_cost = (source is not None and sc is None) or (saved is not None and tc is None)
        changed = []
        if source is not None and saved is not None:
            for field in history.COUNTERS:
                a, b = source.get(field), saved.get(field)
                if field == 'cost_usd':
                    if delta is None or abs(delta) >= EPSILON:
                        changed.append(field)
                elif isinstance(a, bool) or isinstance(b, bool) or not isinstance(a, int) or not isinstance(b, int) or a != b:
                    changed.append(field)
        if invalid_cost:
            status, reason = 'INSUFFICIENT_EVIDENCE', 'invalid_cost_data'
        elif source is None:
            status, reason = 'REFRESH_REQUIRED', 'history_bucket_removed'
        elif saved is None:
            status, reason = 'REFRESH_REQUIRED', 'history_bucket_added'
        elif changed:
            status, reason = 'REFRESH_REQUIRED', 'history_counters_changed'
        else:
            matched += 1
            continue
        details.append(_detail('history_bucket', key, key.get('workspace_id'), status, [reason],
                               {'key': key, 'source': _history_counters(source), 'stored': _history_counters(saved), 'changed_fields': changed}, delta))
    return _check('history_consistency', len(keys), matched, details)


def scan_integrity(db, *, workspace: str | None = None) -> dict[str, Any]:
    started_at, started = datetime.now(timezone.utc), time.perf_counter()
    catalog_cursor = db.list_collections(filter={'name': history.HISTORY_COLLECTION})
    catalog_rows = _consume(catalog_cursor)
    if not catalog_rows:
        catalog = 'absent'
    else:
        info = catalog_rows[0]
        options = info.get('options', {})
        catalog = 'compatible' if (info.get('type') == 'collection' and options.get('validator') == history.VALIDATOR and options.get('validationLevel') == 'strict' and options.get('validationAction') == 'error') else 'incompatible'
    with db.client.start_session(snapshot=True, causal_consistency=False) as session:
        traces = _read_trace_rows(db, session=session, workspace=workspace)
        orphans = []
        if workspace is None:
            orphans = _consume(db.spans.aggregate([
                {'$lookup': {'from': 'traces', 'localField': 'trace_id', 'foreignField': '_id', 'pipeline': [{'$limit': 1}, {'$project': {'_id': 1}}], 'as': '_parent'}},
                {'$match': {'_parent': {'$size': 0}}}, {'$project': {'trace_id': 1, 'start_time': 1}},
            ], session=session))
        pipeline = []
        if workspace is not None:
            pipeline += [{'$lookup': {'from': 'traces', 'localField': 'trace_id', 'foreignField': '_id', 'pipeline': [{'$match': {'workspace_id': workspace}}, {'$project': {'_id': 1}}, {'$limit': 1}], 'as': '_parent'}}, {'$match': {'_parent.0': {'$exists': True}}}]
        pipeline += [{'$set': {'_priced': _priced_cost_expr(), '_flag_type': {'$type': '$evaluations.hallucination.flag'}}},
                     {'$match': {'$expr': {'$or': [{'$not': ['$_priced']}, {'$ne': [{'$ifNull': ['$evaluations.status', None]}, 'completed']}, {'$ne': ['$_flag_type', 'bool']}]}}},
                     {'$project': {'trace_id': 1, '_priced': 1, '_flag_type': 1, 'evaluations.status': 1}}]
        incomplete = _consume(db.spans.aggregate(pipeline, session=session))
        budgets = _consume(db.budgets.find({'workspace_id': workspace} if workspace is not None else {}, {'workspace_id': 1, 'current_spend_usd': 1, 'cycle_start': 1, 'cycle_end': 1}, session=session))
        history_rows, invalid, raw = [], [], []
        if catalog == 'compatible':
            scope = {} if workspace is None else {'$or': [{'_id': 'metadata'}, {'doc_type': 'metadata'}, {'workspace_id': workspace}, {'_id.workspace_id': workspace}]}
            history_rows = _consume(db[history.HISTORY_COLLECTION].find(scope, session=session))
            invalid_query = {'$and': [scope, {'$nor': [history.VALIDATOR]}]} if scope else {'$nor': [history.VALIDATOR]}
            invalid = _consume(db[history.HISTORY_COLLECTION].find(invalid_query, {'_id': 1, 'workspace_id': 1}, session=session))
            invalid_ids = {str(row.get('_id')) for row in invalid}
            for row in history_rows:
                key = row.get('_id')
                if row.get('doc_type') != 'bucket' or not isinstance(key, dict) or str(key) in invalid_ids:
                    continue
                if any((_iso(row.get(field)) != _iso(key.get(field)) if field == 'day'
                        else row.get(field) != key.get(field)) for field in history.DIMENSIONS):
                    invalid.append({'_id': key, 'workspace_id': row.get('workspace_id')})
            if not invalid and any(r.get('_id') == 'metadata' and r.get('doc_type') == 'metadata' for r in history_rows):
                hp = history.build_bucket_pipeline()
                if workspace is not None:
                    hp.append({'$match': {'workspace_id': workspace}})
                raw = _consume(db.spans.aggregate(hp, session=session))
    count_spans = sum((r.get('stats') or {}).get('span_count', 0) for r in traces) + len(orphans)
    trace_details, trace_matched = [], 0
    workspaces = {}
    trace_workspace = {}
    for row in traces:
        stats = row.get('stats') or {}
        n, unpriced = stats.get('span_count', 0), stats.get('unpriced_span_count', 0)
        staging = stats.get('staging_span_count', 0)
        retained = _amount(stats.get('retained_cost_usd', 0))
        total = _amount(row.get('total_cost_usd'))
        delta = total - retained if total is not None and retained is not None else None
        wid = row.get('workspace_id')
        trace_workspace[str(row['_id'])] = wid
        state = workspaces.setdefault(wid, {'cost': Decimal(0), 'unpriced': 0, 'budgets': [], 'invalid': False})
        if retained is None:
            state['invalid'] = True
        else:
            state['cost'] += retained
        state['unpriced'] += unpriced
        if delta is None:
            status, reason = 'INSUFFICIENT_EVIDENCE', 'invalid_cost_data'
        elif unpriced:
            status, reason = 'INSUFFICIENT_EVIDENCE', 'unpriced_spans'
        elif not n and total != 0:
            status, reason = 'INSUFFICIENT_EVIDENCE', 'no_spans_for_total'
        elif abs(delta) < EPSILON:
            trace_matched += 1
            continue
        elif staging or 'staging' in (row.get('tags') or []):
            status, reason = 'INSUFFICIENT_EVIDENCE', 'retention_possible'
        else:
            status, reason = 'MISMATCH', 'trace_cost_delta'
        trace_details.append(_detail('trace', _id(row['_id']), wid, status, [reason], {'stored_total_usd': _json_amount(total), 'retained_cost_usd': _json_amount(retained), 'span_count': n, 'unpriced_span_count': unpriced, 'staging_span_count': staging}, delta))
    trace_check = _check('trace_costs', len(traces), trace_matched, trace_details, empty_reason='no_traces' if not traces else None)
    orphan_details = [_detail('span', _id(r['_id']), None, 'MISMATCH', ['missing_parent_trace'], {'trace_id': _id(r.get('trace_id')), 'start_time': _iso(r.get('start_time'))}) for r in orphans]
    if workspace is not None:
        orphan_check = _check('orphan_spans', None, 0, [], empty_reason='orphan_workspace_unknown')
    else:
        orphan_check = _check('orphan_spans', count_spans, count_spans - len(orphans), orphan_details, empty_reason='no_spans' if not count_spans else None)
    processing_details = []
    for row in incomplete:
        evaluation = row.get('evaluations') or {}
        status = evaluation.get('status') if isinstance(evaluation, dict) else None
        status = status if isinstance(status, str) else None
        reasons = []
        if not row.get('_priced'):
            reasons.append('unpriced_span')
        if status in ('pending', 'processing'):
            reasons.append('evaluation_pending')
        elif status != 'completed' or row.get('_flag_type') != 'bool':
            reasons.append('evaluation_unavailable')
        processing_details.append(_detail('span', _id(row['_id']), trace_workspace.get(str(row.get('trace_id'))), 'INSUFFICIENT_EVIDENCE', reasons, {'trace_id': _id(row.get('trace_id')), 'cost_state': 'priced' if row.get('_priced') else 'unpriced', 'evaluation_status': status, 'has_boolean_flag': row.get('_flag_type') == 'bool'}))
    processing_check = _check('processing_completeness', count_spans, count_spans - len(incomplete), processing_details, empty_reason='no_spans' if not count_spans else None)
    for budget in budgets:
        state = workspaces.setdefault(budget.get('workspace_id'), {'cost': Decimal(0), 'unpriced': 0, 'budgets': [], 'invalid': False})
        state['budgets'].append(budget)
    if workspace is not None:
        workspaces.setdefault(workspace, {'cost': Decimal(0), 'unpriced': 0, 'budgets': [], 'invalid': False})
    budget_details = []
    for wid, state in workspaces.items():
        items = state['budgets']
        reasons = ['charge_ledger_missing']
        if not items:
            reasons.append('budget_missing')
        elif len(items) > 1:
            reasons.append('budget_ambiguous')
        if any(b.get('cycle_start') is not None or b.get('cycle_end') is not None for b in items):
            reasons.append('budget_cycle_unverifiable')
        if state['unpriced'] or state['invalid']:
            reasons.append('source_cost_incomplete')
        balance = _amount(items[0].get('current_spend_usd')) if len(items) == 1 else None
        retained = None if state['invalid'] else state['cost']
        if len(items) == 1 and balance is None:
            reasons.append('invalid_cost_data')
        delta = balance - retained if balance is not None and retained is not None else None
        observed_budgets = [{'budget_id': _id(b['_id']), 'current_spend_usd': _json_amount(b.get('current_spend_usd')), 'cycle_start': _iso(b.get('cycle_start')), 'cycle_end': _iso(b.get('cycle_end'))} for b in items]
        observed_budgets.sort(key=lambda b: b['budget_id'] or '')
        budget_details.append(_detail('workspace', _id(wid), wid, 'INSUFFICIENT_EVIDENCE', reasons, {'budgets': observed_budgets, 'retained_cost_usd': _json_amount(retained), 'unpriced_span_count': state['unpriced']}, delta))
    budget_check = _check('budget_reconciliation', len(workspaces), 0, budget_details, empty_reason='no_workspaces' if not workspaces else None)
    history_check = _history_check(catalog, history_rows, invalid, raw)
    checks = [trace_check, orphan_check, history_check, processing_check, budget_check]
    finished = datetime.now(timezone.utc)
    return {'format_version': 1, 'started_at': _iso(started_at), 'finished_at': _iso(finished), 'duration_ms': (time.perf_counter() - started) * 1000, 'consistency': 'snapshot', 'scope': {'workspace': workspace, 'basis': 'retained_data'}, 'counts': {'traces': len(traces), 'spans': count_spans, 'budgets': len(budgets), 'history_buckets': sum(r.get('doc_type') == 'bucket' for r in history_rows)}, 'summary': {s: sum(c['status'] == s for c in checks) for s in STATUSES}, 'checks': checks}


def _demo_span(sid, trace_id, kind, operation, started, cost, *, provider=None, model=None, usage=None, evaluation=None):
    span = {'_id': sid, 'trace_id': trace_id, 'span_kind': kind, 'operation_name': operation,
            'start_time': started, 'status': {'code': 'OK'}, 'tags': ['production'],
            'cost_usd': cost, 'evaluations': evaluation or {'status': 'pending'}}
    if provider is not None:
        span['provider'] = provider
    if model is not None:
        span['model_config'] = {'request_model': model, 'response_model': model}
    if usage is not None:
        span['usage'] = usage
    return span


def _demo_usage(inputs, outputs, cache):
    return {'input_tokens': inputs, 'output_tokens': outputs, 'cache_read_tokens': cache,
            'cache_write_tokens': 0, 'reasoning_tokens': 0}


def _demo_evaluation(kind, model, flag):
    return {'status': 'completed', 'hallucination': {'evaluator_type': kind, 'model': model, 'flag': flag}}


def seed_integrity_demo(db) -> None:
    """Seed the documented fixture; callers must supply their own disposable DB."""
    t1 = datetime(2026, 9, 30, 23, 59, 59, tzinfo=timezone.utc)
    t2 = datetime(2026, 10, 1, 0, 0, 1, tzinfo=timezone.utc)
    t3 = datetime(2026, 9, 30, 20, tzinfo=timezone(timedelta(hours=-7)))
    db.traces.insert_many([
        {'_id': 'tr_integrity_a', 'workspace_id': 'ws_integrity_a', 'start_time': t1, 'status': 'success', 'tags': ['production'], 'total_cost_usd': 0.00953},
        {'_id': 'tr_integrity_b', 'workspace_id': 'ws_integrity_b', 'start_time': t3, 'status': 'success', 'tags': ['production'], 'total_cost_usd': 0.01},
    ])
    db.spans.insert_many([
        _demo_span('s1', 'tr_integrity_a', 'LLM', 'chat', t1, 0.00753, provider='openai', model='model-a', usage=_demo_usage(2100, 420, 1536), evaluation=_demo_evaluation('nli_classifier', 'mock-nli-v1', False)),
        _demo_span('s2', 'tr_integrity_a', 'TOOL', 'execute_tool', t2, 0.002, evaluation=_demo_evaluation('custom', 'mock-tool', True)),
        _demo_span('s3', 'tr_integrity_b', 'LLM', 'chat', t3, 0.01, provider='openrouter', model='model-b', usage=_demo_usage(1000, 200, 500), evaluation=_demo_evaluation('nli_classifier', 'mock-nli-v1', False)),
    ])
    db.budgets.insert_many([
        {'_id': 'b_a', 'workspace_id': 'ws_integrity_a', 'budget_limit_usd': 5, 'current_spend_usd': 0.00953, 'cycle_start': None, 'cycle_end': None, 'triggered': [], 'circuit_breaker_open': False},
        {'_id': 'b_b', 'workspace_id': 'ws_integrity_b', 'budget_limit_usd': 5, 'current_spend_usd': 0.01, 'cycle_start': None, 'cycle_end': None, 'triggered': [], 'circuit_breaker_open': False},
    ])


def _demo_expectations(cases):
    expected = {
        'baseline': ('MATCH', 'MATCH', 'MATCH', 'MATCH', 'INSUFFICIENT_EVIDENCE'),
        'trace_delta': ('MISMATCH', 'MATCH', 'MATCH', 'MATCH', 'INSUFFICIENT_EVIDENCE'),
        'pending_work': ('INSUFFICIENT_EVIDENCE', 'MATCH', 'MATCH', 'INSUFFICIENT_EVIDENCE', 'INSUFFICIENT_EVIDENCE'),
        'late_update': ('MATCH', 'MATCH', 'REFRESH_REQUIRED', 'MATCH', 'INSUFFICIENT_EVIDENCE'),
        'refreshed': ('MATCH', 'MATCH', 'MATCH', 'MATCH', 'INSUFFICIENT_EVIDENCE'),
        'orphan': ('MATCH', 'MISMATCH', 'REFRESH_REQUIRED', 'MATCH', 'INSUFFICIENT_EVIDENCE'),
        'budget_residual': ('MATCH', 'MATCH', 'MATCH', 'MATCH', 'INSUFFICIENT_EVIDENCE'),
    }
    by_name = {case['name']: case['report'] for case in cases}
    if set(by_name) != set(expected):
        return False
    if any(tuple(c['status'] for c in by_name[name]['checks']) != statuses for name, statuses in expected.items()):
        return False
    def detail_delta(name, check, entity):
        details = next(c['details'] for c in by_name[name]['checks'] if c['id'] == check)
        return next((d['delta_usd'] for d in details if d['entity_id'] == entity), None)
    def near(value, target):
        return value is not None and abs(Decimal(str(value)) - Decimal(target)) < EPSILON
    baseline = by_name['baseline']
    late = by_name['late_update']
    def retained_sum(report):
        values = [d['observed']['retained_cost_usd'] for d in report['checks'][4]['details']]
        return sum((Decimal(str(v)) for v in values), Decimal(0)) if all(v is not None for v in values) else None
    return (baseline['counts']['traces'] == 2 and baseline['counts']['spans'] == 3
            and baseline['counts']['budgets'] == 2 and late['counts']['spans'] == 4
            and near(retained_sum(baseline), '0.01953') and near(retained_sum(late), '0.02253')
            and near(detail_delta('trace_delta', 'trace_costs', 'tr_integrity_a'), '0.1')
            and near(detail_delta('budget_residual', 'budget_reconciliation', 'ws_integrity_a'), '2.6')
            and any(d['entity_id'] == 's_orphan' for d in by_name['orphan']['checks'][1]['details'])
            and all(near(d['delta_usd'], '0') for d in baseline['checks'][4]['details']))


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description='Run the data integrity demonstration in a disposable database')
    parser.add_argument('--demo', required=True, action='store_true')
    parser.add_argument('--output', required=True)
    args = parser.parse_args(argv)
    name = 'traceleaf_integrity_demo_' + uuid4().hex
    assert name.startswith('traceleaf_integrity_demo_') and name != config.DB_NAME
    client = None
    owned = False
    try:
        client = MongoClient(config.MONGO_URI, serverSelectionTimeoutMS=2000)
        version = client.server_info()['version']
        if name in client.list_database_names():
            raise RuntimeError('temporary database name already exists')
        owned = True
        db = client.get_database(name, write_concern=WriteConcern('majority'))
        cases = []
        def capture(label):
            cases.append({'name': label, 'report': scan_integrity(db)})
        seed_integrity_demo(db)
        history.rebuild_history(db)
        capture('baseline')
        db.traces.update_one({'_id': 'tr_integrity_a'}, {'$set': {'total_cost_usd': 0.10953}})
        capture('trace_delta')
        db.traces.update_one({'_id': 'tr_integrity_a'}, {'$set': {'total_cost_usd': 0.00953}})
        db.spans.insert_one(_demo_span('s4', 'tr_integrity_a', 'LLM', 'chat', datetime(2026, 10, 1, 4, tzinfo=timezone.utc), None, provider='openai', model='model-a', usage=_demo_usage(900, 100, 0)))
        history.rebuild_history(db)
        capture('pending_work')
        with client.start_session() as session:
            with session.start_transaction(write_concern=WriteConcern('majority')):
                db.spans.update_one({'_id': 's4'}, {'$set': {'cost_usd': 0.003, 'evaluations': _demo_evaluation('nli_classifier', 'mock-nli-v1', True)}}, session=session)
                db.traces.update_one({'_id': 'tr_integrity_a'}, {'$inc': {'total_cost_usd': 0.003}}, session=session)
                db.budgets.update_one({'_id': 'b_a'}, {'$inc': {'current_spend_usd': 0.003}}, session=session)
        capture('late_update')
        history.rebuild_history(db)
        capture('refreshed')
        db.spans.insert_one(_demo_span('s_orphan', 'tr_missing', 'AGENT', 'invoke_agent', datetime(2026, 10, 1, 5, tzinfo=timezone.utc), 0, evaluation=_demo_evaluation('custom', 'mock-tool', False)))
        capture('orphan')
        db.spans.delete_one({'_id': 's_orphan'})
        history.rebuild_history(db)
        db.budgets.update_one({'_id': 'b_a'}, {'$inc': {'current_spend_usd': 2.60}})
        capture('budget_residual')
        passed = _demo_expectations(cases)
        output = {'format_version': 1, 'scenario': 'data_integrity', 'seed': config.RANDOM_SEED, 'mongodb_version': version, 'cases': cases, 'checks': {'business_expectations_met': passed}}
        Path(args.output).write_text(json.dumps(output, ensure_ascii=False, indent=2, allow_nan=False) + '\n', encoding='utf-8')
        return 0 if passed else 1
    except Exception:
        print('Không thể hoàn tất bản demo toàn vẹn hoặc ghi kết quả.', file=__import__('sys').stderr)
        return 1
    finally:
        if client is not None:
            try:
                if owned:
                    assert name.startswith('traceleaf_integrity_demo_') and name != config.DB_NAME
                    client.drop_database(name)
            finally:
                client.close()


if __name__ == '__main__':
    raise SystemExit(main())
