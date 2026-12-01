from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace
import pytest
from fastapi import HTTPException
from farm import config, ai_draft_commands as commands
from farm.api import ai

@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    monkeypatch.setattr(config, 'DATA_DIR', tmp_path)


def test_claim_race_conflict_and_restart(monkeypatch):
    with ThreadPoolExecutor(max_workers=4) as pool:
        claims = list(pool.map(lambda _: commands.claim('same', {'task':'private text'}), range(4)))
    assert sum(owner for _, owner in claims) == 1
    assert commands.get('same')['state'] == 'inflight'
    with pytest.raises(ValueError):
        commands.claim('same', {'task':'different'})
    monkeypatch.setattr(commands, 'PROCESS_ID', 'restarted')
    assert commands.get('same')['state'] == 'unknown'
    assert commands.claim('same', {'task':'private text'})[1] is False
    assert b'private text' not in commands._path().read_bytes()
    assert commands._path().stat().st_mode & 0o777 == 0o600


def test_completed_ttl_and_cap(monkeypatch):
    commands.claim('one', {'task':'a'})
    commands.complete('one', {'status':'questions','questions':['Which app?']})
    assert commands.get('one')['result']['status'] == 'questions'
    monkeypatch.setattr(commands, 'RESULT_TTL', -1)
    assert commands.get('one')['state'] == 'expired'
    assert commands.claim('one', {'task':'a'})[1] is False
    monkeypatch.setattr(commands, 'MAX_COMMANDS', 1)
    with pytest.raises(ValueError, match='заполнен'):
        commands.claim('two', {'task':'b'})


def test_route_replay_get_and_frozen_cfg(monkeypatch):
    cfg = SimpleNamespace(url='http://invalid.local', vision='no', enabled=True)
    calls=[]
    def draft(task, answers, cfg=None):
        calls.append(cfg)
        return {'status':'questions','questions':['Какое приложение?']}
    monkeypatch.setattr(ai.settings, 'get', lambda: cfg)
    monkeypatch.setattr(ai.review, 'draft_text', draft)
    body={'task':'Открыть приложение', 'command_id':'operation1'}
    first=ai.draft(body)
    assert ai.draft(body) == first
    assert ai.draft_status('operation1')['result']['questions'] == first['questions']
    assert calls == [cfg]
    with pytest.raises(HTTPException) as e:
        ai.draft({**body,'task':'Иная задача'})
    assert e.value.status_code == 409
    assert len(calls) == 1


def test_failed_dispatch_never_repeated(monkeypatch):
    monkeypatch.setattr(ai.settings, 'get', lambda: SimpleNamespace(url='http://invalid.local', vision='no', enabled=True))
    calls=[]
    def fail(*a, **k):
        calls.append(1)
        raise ai.review.ModelReplyError('provider unavailable')
    monkeypatch.setattr(ai.review, 'draft_text', fail)
    body={'task':'Открыть приложение','request_id':'legacy-id'}
    with pytest.raises(HTTPException): ai.draft(body)
    assert ai.draft_status('legacy-id')['state'] == 'unknown'
    ai.draft(body)
    assert len(calls) == 1


def test_provider_change_get_is_read_only(monkeypatch):
    cfg = SimpleNamespace(url='http://invalid.local', model='original', key='never-store-this-key', vision='no', enabled=True)
    monkeypatch.setattr(ai.settings, 'get', lambda: cfg)
    calls=[]
    monkeypatch.setattr(ai.review, 'draft_text', lambda *a, **k: calls.append(1) or {'status':'questions','questions':['Which app?']})
    body={'task':'Открыть приложение','command_id':'connection'}
    ai.draft(body)
    cfg.model='other'
    rec=ai.draft_status('connection')
    assert rec['state'] == 'completed' and rec['connection_current'] is False
    assert ai.draft(body)['connection_current'] is False
    assert calls == [1]
    assert b'never-store-this-key' not in commands._path().read_bytes()
    assert b'invalid.local' not in commands._path().read_bytes()


def test_result_size_and_receipt_failure_never_redispatch(monkeypatch):
    monkeypatch.setattr(ai.settings, 'get', lambda: SimpleNamespace(url='http://invalid.local', vision='no', enabled=True))
    calls=[]
    monkeypatch.setattr(ai.review, 'draft_text', lambda *a, **k: calls.append(1) or {'status':'questions','questions':['x' * 100]})
    monkeypatch.setattr(commands, 'MAX_RESULT_BYTES', 50)
    with pytest.raises(HTTPException) as error:
        ai.draft({'task':'Открыть приложение','command_id':'oversize'})
    assert error.value.status_code == 503
    ai.draft({'task':'Открыть приложение','command_id':'oversize'})
    assert len(calls) == 1
    assert ai.draft_status('oversize')['state'] == 'unknown'
