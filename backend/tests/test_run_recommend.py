"""Read-only suggestion for an ordinary fleet run."""

from farm.run_recommend import recommend
from farm.api import scenarios as scenarios_api, queue_forecast as queue_api
from fastapi import HTTPException
import pytest


def test_recommend_prefers_ready_idle_and_explains_unknown_time():
    check = {'devices': {
        'busy': {'status': 'busy'}, 'idle-b': {'status': 'ready'},
        'blocked': {'status': 'no_account'}, 'idle-a': {'status': 'ready'},
        'login': {'status': 'login'},
    }}
    queue = {'devices': [
        {'serial': 'busy', 'state': 'busy', 'eta': {'seconds': 45}, 'blocked': False},
        {'serial': 'idle-b', 'state': 'idle', 'eta': None, 'blocked': False},
        {'serial': 'blocked', 'state': 'idle', 'eta': None, 'blocked': False},
        {'serial': 'idle-a', 'state': 'idle', 'eta': None, 'blocked': False},
        {'serial': 'login', 'state': 'idle', 'eta': None, 'blocked': False},
    ]}
    result = recommend(['busy', 'idle-b', 'blocked', 'idle-a', 'login'], check, queue, 3)
    assert result['serials'] == ['idle-b', 'idle-a', 'busy']
    assert [row['status'] for row in result['devices']] == ['ready', 'ready', 'busy']
    assert result['devices'][0]['queue_seconds'] is None
    assert result['devices'][2]['queue_seconds'] == 45
    assert result['new_run_eta'] is None


def test_recommend_never_returns_blocked_or_inconsistent_queue():
    check = {'devices': {name: {'status': status} for name, status in [
        ('held', 'busy'), ('offline', 'offline'), ('rest', 'resting'),
        ('disabled', 'disabled'), ('banned', 'banned'), ('login', 'login')
    ]}}
    queue = {'devices': [{'serial': 'held', 'state': 'held', 'blocked': True}]}
    result = recommend(list(check['devices']), check, queue, 2)
    assert result['serials'] == ['login']
    assert result['devices'][0]['warning']
    assert 'Подходят 1 из 2' in result['message']


def test_recommend_has_stable_order_without_history():
    check = {'devices': {'z': {'status': 'ready'}, 'a': {'status': 'ready'}}}
    assert recommend(['z', 'a', 'z'], check, {'devices': []}, 2)['serials'] == ['z', 'a']


def test_recommend_endpoint_reuses_preflight_and_forecast_without_submit(monkeypatch):
    calls = []
    def preflight(scenario, serials):
        calls.append((scenario, serials))
        return {'devices': {serial: {'status': 'ready'} for serial in serials}}
    monkeypatch.setattr(scenarios_api, 'run_preflight', preflight)
    monkeypatch.setattr(queue_api, 'queue_forecast', lambda: {'devices': []})
    monkeypatch.setattr(scenarios_api.runner, 'submit', lambda *args, **kwargs: pytest.fail('must not submit'))
    result = scenarios_api.run_recommend('demo', ['z', 'a'], 1)
    assert result['serials'] == ['z']
    assert calls == [('demo', ['z', 'a'])]
    with pytest.raises(HTTPException) as error:
        scenarios_api.run_recommend('demo', ['z'], 0)
    assert error.value.status_code == 400
