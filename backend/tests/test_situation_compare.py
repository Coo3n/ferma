"""Read-only comparison with the same selectors and application checks as runtime."""
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from farm import control
from farm.api import situations
from farm.control import facts
from farm.devices import registry


@pytest.fixture
def screen(monkeypatch):
    rule = {'id': 'known', 'revision': 'v1', 'package': 'com.demo', 'app_version': '1:2',
            'when': {'any': [
                {'all': [{'text': 'Missing'}], 'none': [{'text': 'Catalog'}]},
                {'all': [{'textStartsWith': 'Cat'}, {'text': 'Catalog', 'instance': 1}],
                 'none': [{'text': 'secret'}]},
            ]}}
    calls = []
    node = ('<node text="Catalog" package="com.demo" class="android.widget.TextView" '
            'enabled="true" bounds="[10,40][150,100]"/>')
    xml = '<hierarchy>' + node * 2 + node.replace('text="Catalog"', 'text="secret" password="true"') + '</hierarchy>'
    monkeypatch.setattr(situations.situations, 'list_rules', lambda **kw: {'rules': [rule]})
    monkeypatch.setattr(registry, 'get', lambda s: SimpleNamespace(online=s == 'phone'))
    monkeypatch.setattr(control, 'current_app', lambda serial: 'com.demo')
    monkeypatch.setattr(control, 'size', lambda serial: (400, 800))
    monkeypatch.setattr(control, 'dump_hierarchy', lambda serial: calls.append(serial) or xml)
    monkeypatch.setattr(facts, 'app_version', lambda *args: {'name': '1', 'code': 2})
    return calls


def test_compare_uses_one_fresh_tree_no_phone_contents(screen):
    result = situations.compare('known', 'phone', 'v1')
    assert result['recognized'] and result['version_ok']
    assert result['groups'] == [{'all': [False], 'none': [True]},
                                {'all': [True, True], 'none': [False]}]
    assert 'Catalog' not in str(result) and 'secret' not in str(result)
    assert screen == ['phone']


def test_compare_rejects_outdated_or_disconnected_before_inspection(screen):
    for serial, revision in [('phone', 'v0'), ('offline', 'v1')]:
        with pytest.raises(HTTPException) as exc:
            situations.compare('known', serial, revision)
        assert exc.value.status_code == 409
    assert not screen


def test_compare_distinguishes_wrong_app_and_version_from_selectors(screen, monkeypatch):
    monkeypatch.setattr(facts, 'app_version', lambda *args: {'name': '2', 'code': 1})
    result = situations.compare('known', 'phone', 'v1')
    assert result['recognized'] and not result['version_ok']
    monkeypatch.setattr(control, 'current_app', lambda s: 'com.other')
    result = situations.compare('known', 'phone', 'v1')
    assert not result['recognized'] and not result['application_ok']
    assert result['version_ok'] is None


def test_compare_does_not_explain_changing_app_as_no_match(screen, monkeypatch):
    sequence = iter(('com.demo', 'com.other'))
    monkeypatch.setattr(control, 'current_app', lambda s: next(sequence))
    with pytest.raises(HTTPException) as exc:
        situations.compare('known', 'phone', 'v1')
    assert exc.value.status_code == 409
