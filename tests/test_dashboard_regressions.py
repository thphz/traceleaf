import json
from unittest.mock import MagicMock

import pytest

pytest.importorskip('flask')
from pymongo.errors import OperationFailure
from src import dashboard as dash


@pytest.fixture
def client():
    dash.app.config['TESTING'] = True
    with dash.app.test_client() as client:
        client.environ_base['HTTP_X_TRACELEAF_REQUEST'] = '1'
        yield client


def test_schema_sandbox_always_aborts_and_never_deletes(client, monkeypatch):
    session = MagicMock()
    mongo = MagicMock()
    mongo.start_session.return_value.__enter__.return_value = session
    db = MagicMock()
    monkeypatch.setattr(dash, 'CLIENT', mongo)
    monkeypatch.setattr(dash, 'DB', db)
    response = client.post('/api/db/validate-test', json={'document': {'trace_id': 'x'}})
    assert response.status_code == 200
    db.spans.insert_one.assert_called_once()
    assert db.spans.insert_one.call_args.kwargs['session'] is session
    session.start_transaction.assert_called_once()
    session.abort_transaction.assert_called_once()
    db.spans.delete_one.assert_not_called()


@pytest.mark.parametrize('code,expected', [(121, 422), (13, 500)])
def test_schema_sandbox_aborts_on_error(client, monkeypatch, code, expected):
    session = MagicMock()
    mongo = MagicMock()
    mongo.start_session.return_value.__enter__.return_value = session
    db = MagicMock()
    db.spans.insert_one.side_effect = OperationFailure('failure', code=code)
    monkeypatch.setattr(dash, 'CLIENT', mongo)
    monkeypatch.setattr(dash, 'DB', db)
    response = client.post('/api/db/validate-test', json={'document': {'trace_id': 'x'}})
    assert response.status_code == expected
    session.abort_transaction.assert_called_once()
    db.spans.delete_one.assert_not_called()


def test_watcher_backs_off_failed_version_then_retries(monkeypatch):
    doc = {'_id': 'session', 'updated': 1}

    class Tracked:
        def find(self, query):
            return [dict(doc)]

        def update_one(self, query, update):
            doc.update(update.get('$set', {}))
            for key in update.get('$unset', {}):
                doc.pop(key, None)

    tracked = Tracked()
    monkeypatch.setattr(dash, 'DB', {'tracked': tracked})
    monkeypatch.setattr(dash.oc_collector, '_list_sessions', lambda base: [{'id': 'session', 'time': {'updated': 2}}])
    now = [1000.0]
    monkeypatch.setattr(dash.time, 'time', lambda: now[0])
    attempts = []

    def ingest(sid):
        attempts.append(sid)
        if len(attempts) == 1:
            raise RuntimeError('failed ingest')
        return {'trace_id': 'trace'}

    monkeypatch.setattr(dash, '_ingest_session', ingest)
    dash.oc_auto_once()
    assert doc['updated'] == 1 and doc['ingest_error'] == 'failed ingest'
    dash.oc_auto_once()
    assert len(attempts) == 1
    now[0] += 60
    assert dash.oc_auto_once()['ingested'] == ['session']
    assert doc['updated'] == 2 and 'ingest_error' not in doc


def test_post_rejects_missing_traceleaf_header():
    dash.app.config['TESTING'] = True
    with dash.app.test_client() as bare_client:
        r = bare_client.post('/api/review', json={'span_id': 'sp1', 'verdict': 'confirmed'})
        assert r.status_code == 403
        assert 'X-TraceLeaf-Request' in r.get_json().get('error', '')


def test_post_rejects_non_json_content_type(client):
    r = client.post('/api/review', data='{"span_id": "sp1", "verdict": "confirmed"}',
                    headers={'Content-Type': 'text/plain'})
    assert r.status_code == 415


def test_post_rejects_non_loopback_host(client):
    r = client.get('/', headers={'Host': 'evil.com'})
    assert r.status_code == 403
    r2 = client.get('/', headers={'Host': 'testserver'})
    assert r2.status_code == 403


def test_ipv6_loopback_host_accepted(client):
    r = client.get('/', headers={'Host': '[::1]:5000'})
    assert r.status_code == 200


def test_post_rejects_sec_fetch_site_cross_site(client):
    r = client.post('/api/review', json={'span_id': 'sp1', 'verdict': 'confirmed'},
                    headers={'Sec-Fetch-Site': 'cross-site'})
    assert r.status_code == 403


def test_origin_validation_exact_and_rejections(client):
    # Origin từ bên ngoài
    r1 = client.post('/api/review', json={'span_id': 'sp1', 'verdict': 'confirmed'},
                     headers={'Origin': 'http://evil.com'})
    assert r1.status_code == 403

    # Origin null
    r2 = client.post('/api/review', json={'span_id': 'sp1', 'verdict': 'confirmed'},
                     headers={'Origin': 'null'})
    assert r2.status_code == 403

    # Origin khác cổng
    r3 = client.post('/api/review', json={'span_id': 'sp1', 'verdict': 'confirmed'},
                     headers={'Origin': 'http://localhost:9999'})
    assert r3.status_code == 403

    # Thông tin người dùng trong origin
    r4 = client.post('/api/review', json={'span_id': 'sp1', 'verdict': 'confirmed'},
                     headers={'Origin': 'http://user:pass@localhost'})
    assert r4.status_code == 403

    # Origin khớp chính xác
    r5 = client.post('/api/review', json={}, headers={'Origin': 'http://localhost'})
    # Qua bước kiểm tra bảo mật, đến endpoint và trả 400 do thiếu span_id
    assert r5.status_code == 400


def test_nosql_injection_review_rejected(client):
    r = client.post('/api/review', json={'span_id': {'$ne': 'foo'}, 'verdict': 'confirmed'})
    assert r.status_code == 400
    assert 'span_id' in r.get_json().get('error', '')


def test_nosql_injection_breaker_rejected(client):
    r = client.post('/api/breaker/reset', json={'workspace': {'$exists': True}})
    assert r.status_code == 400
    assert 'workspace' in r.get_json().get('error', '')


def test_nosql_injection_explain_rejected(client):
    r1 = client.post('/api/db/explain', json={'query_type': 'workspace', 'workspace': {'$regex': '^ws_'}})
    assert r1.status_code == 400
    assert 'workspace' in r1.get_json().get('error', '')

    r2 = client.post('/api/db/explain', json={'query_type': 'invalid_type'})
    assert r2.status_code == 400
    assert 'query_type' in r2.get_json().get('error', '')


@pytest.mark.parametrize('path,payload', [
    ('/api/review', {'span_id': '   ', 'verdict': 'confirmed'}),
    ('/api/breaker/reset', {'workspace': '   '}),
    ('/api/db/explain', {'query_type': 'workspace', 'workspace': '   '}),
])
def test_blank_ids_rejected_before_db(client, monkeypatch, path, payload):
    db = MagicMock()
    monkeypatch.setattr(dash, 'DB', db)
    assert client.post(path, json=payload).status_code == 400
    assert db.mock_calls == []


def test_oc_ingest_empty_and_invalid_session_id(client):
    r1 = client.post('/api/oc/ingest', json={'session_id': '   '})
    assert r1.status_code == 400

    r2 = client.post('/api/oc/ingest', json={'session_id': {'$ne': 'foo'}})
    assert r2.status_code == 400


@pytest.mark.parametrize('session_id', ['abc/def', 'abc\\\\def', 'abc?def', 'abc#def', 'abc\n'])
def test_oc_ingest_rejects_unsafe_path_without_server_call(client, monkeypatch, session_id):
    list_sessions = MagicMock()
    monkeypatch.setattr(dash.oc_collector, '_list_sessions', list_sessions)
    assert client.post('/api/oc/ingest', json={'session_id': session_id}).status_code == 400
    list_sessions.assert_not_called()


def test_sse_update_lookup_and_missing_full_document(monkeypatch):
    db = MagicMock()
    db.spans.watch.return_value.__enter__.return_value = iter([
        {'operationType': 'update', 'fullDocument': {'_id': 's1', 'trace_id': 't1'}},
        {'operationType': 'update', 'documentKey': {'_id': 's2'}},
    ])
    monkeypatch.setattr(dash, 'DB', db)
    stream = dash._event_stream()
    assert next(stream).startswith('event: hello')
    first = json.loads(next(stream).split('data: ', 1)[1])
    second = json.loads(next(stream).split('data: ', 1)[1])
    assert first['_id'] == 's1' and first['trace_id'] == 't1'
    assert second['_id'] == 's2' and second['trace_id'] is None
    assert db.spans.watch.call_args.kwargs['full_document'] == 'updateLookup'
    stream.close()


def test_oc_ingest_empty_sessions_list_handled(client, monkeypatch):
    monkeypatch.setattr(dash.oc_collector, '_list_sessions', lambda base: [])
    r = client.post('/api/oc/ingest', json={'session_id': 'latest'})
    assert r.status_code == 404
    assert 'no sessions' in r.get_json().get('error', '')


def test_oc_ingest_empty_trace_ids_handled(monkeypatch):
    monkeypatch.setattr(dash.oc_collector, 'collect', lambda base, sid: [])
    res = dash._ingest_session('empty_ses')
    assert res['trace_id'] == ''
    assert res['spans'] == 0


def test_json_body_must_be_dict(client):
    r = client.post('/api/review', data='[]', headers={'Content-Type': 'application/json'})
    assert r.status_code == 400
    assert 'must be an object' in r.get_json().get('error', '')


def test_verdict_dict_or_list_rejected(client):
    r1 = client.post('/api/review', json={'span_id': 'sp1', 'verdict': {'$in': ['confirmed']}})
    assert r1.status_code == 400
    r2 = client.post('/api/review', json={'span_id': 'sp1', 'verdict': ['confirmed']})
    assert r2.status_code == 400


def test_span_id_length_and_preservation(client, monkeypatch):
    # Trên 512 ký tự
    r_long = client.post('/api/review', json={'span_id': 'a' * 513, 'verdict': 'confirmed'})
    assert r_long.status_code == 400

    # Giữ nguyên chính xác, không cắt khoảng trắng
    mock_db = MagicMock()
    mock_db.spans.update_one.return_value.matched_count = 1
    monkeypatch.setattr(dash, 'DB', mock_db)
    r = client.post('/api/review', json={'span_id': ' sp_preserved ', 'verdict': 'confirmed'})
    assert r.status_code == 200
    assert mock_db.spans.update_one.call_args[0][0] == {'_id': ' sp_preserved '}


def test_note_must_be_string(client):
    r = client.post('/api/review', json={'span_id': 'sp1', 'verdict': 'confirmed', 'note': {'obj': 1}})
    assert r.status_code == 400
    assert 'note' in r.get_json().get('error', '')


def test_payload_too_large_413(client):
    large_payload = '{"span_id": "sp1", "verdict": "confirmed", "note": "' + ('x' * (1024 * 1024 + 100)) + '"}'
    r = client.post('/api/review', data=large_payload, headers={'Content-Type': 'application/json'})
    assert r.status_code == 413
    assert 'Payload too large' in r.get_json().get('error', '')


def test_invalid_host_port_403(client):
    r1 = client.get('/', headers={'Host': 'localhost:abc'})
    assert r1.status_code == 403

    r2 = client.get('/', headers={'Host': 'localhost:99999'})
    assert r2.status_code == 403


def test_invalid_origin_port_403(client):
    r1 = client.post('/api/review', json={'span_id': 'sp1', 'verdict': 'confirmed'},
                     headers={'Origin': 'http://localhost:abc'})
    assert r1.status_code == 403

    r2 = client.post('/api/review', json={'span_id': 'sp1', 'verdict': 'confirmed'},
                     headers={'Origin': 'http://localhost:99999'})
    assert r2.status_code == 403
