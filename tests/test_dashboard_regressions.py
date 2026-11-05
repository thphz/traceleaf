from unittest.mock import MagicMock

import pytest

pytest.importorskip('flask')
from pymongo.errors import OperationFailure
from src import dashboard as dash


@pytest.fixture
def client():
    dash.app.config['TESTING'] = True
    with dash.app.test_client() as client:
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
