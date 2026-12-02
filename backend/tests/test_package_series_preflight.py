"""Data-only checks of accepted account requirements, with no scenario restore."""
from copy import deepcopy
from types import SimpleNamespace

import pytest

from farm import package_series_preflight as preflight


@pytest.fixture
def state(monkeypatch):
    device = SimpleNamespace(online=True, enabled=True, rest='', start_block_reason='')
    calls = []
    monkeypatch.setattr(preflight.registry, 'get', lambda serial: device)
    monkeypatch.setattr(preflight.accounts, 'validate_binding', lambda serial, bindings, platforms: calls.append((serial, deepcopy(bindings), platforms)))
    monkeypatch.setattr(preflight.accounts, 'bound_account', lambda *args: {'id': 'account-1'})
    monkeypatch.setattr(preflight.accounts, 'get', lambda account_id: {'id': account_id, 'status': 'ready'})
    contract = {'version': 1, 'account_platforms': ['vk'], 'needs_accounts': ['vk']}
    row = {'serial': 'phone', 'account_id': 'account-1', 'account_bindings': [{'id': 'account-1', 'platform': 'vk'}]}
    return device, calls, contract, row


def test_capture_preserves_unknown_and_copies_accepted_requirements(monkeypatch):
    sc = SimpleNamespace(needs_accounts=['vk'])
    monkeypatch.setattr(preflight, '_account_platforms', lambda scenario: None)
    saved = preflight.contract_for(sc)
    sc.needs_accounts.append('telegram')
    assert saved == {'version': 1, 'account_platforms': None, 'needs_accounts': ['vk']}
    monkeypatch.setattr(preflight, '_account_platforms', lambda scenario: [])
    assert preflight.contract_for(SimpleNamespace()) == {'version': 1, 'account_platforms': [], 'needs_accounts': []}


def test_capture_reads_frozen_static_requirements_without_executing_python(tmp_path):
    source = tmp_path / 'accepted.py'
    source.write_text('raise AssertionError("must not import")\ndef run(ctx):\n    ctx.account("vk")\n')
    sc = SimpleNamespace(key='accepted', needs_accounts=['vk'],
                         execution_scenarios=SimpleNamespace(paths={'accepted': source}))
    saved = preflight.contract_for(sc)
    source.write_text('def run(ctx):\n    ctx.account("telegram")\n')
    assert saved == {'version': 1, 'account_platforms': ['vk'], 'needs_accounts': ['vk']}


def test_saved_contract_requires_no_current_scenario_or_device_io(state, monkeypatch):
    from farm import scenarios, adb
    from farm.package_bundles import BundleStore
    def forbidden(*args, **kwargs):
        raise AssertionError('preflight must not import or probe')
    monkeypatch.setattr(scenarios, 'get', forbidden)
    monkeypatch.setattr(scenarios, '_load_file', forbidden)
    monkeypatch.setattr(BundleStore, 'restore', forbidden)
    monkeypatch.setattr(adb, 'shell', forbidden)
    monkeypatch.setattr(preflight, '_account_platforms', forbidden)
    _, calls, contract, row = state
    before = deepcopy((contract, row))
    assert preflight.check_row(contract, row) == ([], [])
    assert (contract, row) == before
    assert calls == [('phone', row['account_bindings'], ['vk'])]


@pytest.mark.parametrize('attrs,message', [
    ({'online': False}, 'не подключён'),
    ({'enabled': False}, 'отключён'),
    ({'rest': 'hot'}, 'отдыхает'),
    ({'start_block_reason': 'Нет свежего измерения питания'}, 'Нет свежего измерения питания'),
])
def test_current_device_blocks_are_preserved(state, attrs, message):
    device, _, contract, row = state
    for key, value in attrs.items():
        setattr(device, key, value)
    errors, _ = preflight.check_row(contract, row)
    assert errors[0]['column'] == 'serial' and message in errors[0]['message']


def test_unknown_platforms_do_not_become_empty_known_requirements(state):
    _, calls, contract, row = state
    contract['account_platforms'] = None
    errors, _ = preflight.check_row(contract, row)
    assert calls[-1][2] is None
    assert 'Нельзя подтвердить один аккаунт' in errors[0]['message']
    row.update(account_id='', account_bindings=[])
    errors, _ = preflight.check_row(contract, row)
    assert errors == [{'column': 'account_id', 'message': 'Нет привязанного аккаунта vk.'}]


@pytest.mark.parametrize('bindings,selected,message', [
    ([], 'account-1', 'не привязан'),
    ([{'id': 'account-1', 'platform': 'telegram'}], 'account-1', 'другой платформы'),
    ([{'id': 'account-1', 'platform': 'vk'}, {'id': 'account-2', 'platform': 'vk'}], 'account-1', 'неоднозначен'),
])
def test_explicit_selected_account_is_not_silently_substituted(state, bindings, selected, message):
    _, _, contract, row = state
    row.update(account_id=selected, account_bindings=bindings)
    errors, _ = preflight.check_row(contract, row)
    assert any(message in item['message'] for item in errors)


def test_live_binding_changes_block_but_login_is_only_warning(state, monkeypatch):
    _, _, contract, row = state
    monkeypatch.setattr(preflight.accounts, 'bound_account', lambda *args: {'id': 'changed'})
    errors, _ = preflight.check_row(contract, row)
    assert errors[-1]['message'] == 'Сценарий выберет другой аккаунт.'
    monkeypatch.setattr(preflight.accounts, 'bound_account', lambda *args: {'id': 'account-1'})
    monkeypatch.setattr(preflight.accounts, 'get', lambda account_id: {'status': 'login'})
    errors, warnings = preflight.check_row(contract, row)
    assert not errors and warnings == ['Аккаунту нужен вход. Привязка не подтверждает сессию в приложении.']
    def invalid(*args):
        raise ValueError('Привязка изменилась.')
    monkeypatch.setattr(preflight.accounts, 'validate_binding', invalid)
    assert preflight.check_row(contract, row)[0] == [{'column': 'account_id', 'message': 'Привязка изменилась.'}]


@pytest.mark.parametrize('contract', [None, {}, {'version': True, 'account_platforms': [], 'needs_accounts': []}, {'version': 1, 'account_platforms': 'vk', 'needs_accounts': []}])
def test_missing_or_corrupt_contract_does_not_grant_readiness(state, contract):
    errors, warnings = preflight.check_row(contract, state[3])
    assert errors and errors[0]['column'] == 'scenario' and not warnings
