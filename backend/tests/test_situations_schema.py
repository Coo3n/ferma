"""Rules retain identity and cannot turn an observation into arbitrary code."""
from copy import deepcopy
import pytest
from farm import situations
from farm.recorder import steps


def rule(**overrides):
    value = {'id': 'r1', 'scope': 'scenario', 'scenario': 'demo',
             'trigger': 'step_missing', 'step_uid': 'a' * 32,
             'package': 'com.demo', 'name': 'Прокрутить каталог',
             'when': {'any': [{'all': [{'text': 'Каталог'}], 'none': []}]},
             'steps': [{'kind': 'swipe', 'args': {'x1': .5, 'y1': .8, 'x2': .5, 'y2': .2}}],
             'expected': {'package': 'com.demo', 'any': [{'all': [{'text': 'Показать ещё'}]}]}}
    value.update(overrides)
    return value


def test_uid_survives_normalize_and_reordering_but_duplicates_reject():
    raw = [{'kind': 'key', 'args': {'name': 'back'}, 'uid': 'a' * 32},
           {'kind': 'sleep', 'args': {'seconds': 1}, 'uid': 'b' * 32}]
    normalized = steps.normalize_steps(raw)
    assert [s['uid'] for s in reversed(normalized)] == ['b' * 32, 'a' * 32]
    assert steps.normalize_steps(normalized)[0]['uid'] == 'a' * 32
    with pytest.raises(ValueError):
        steps.normalize_steps([raw[0], raw[0]])


def test_rule_result_required_and_step_binding_is_checked():
    source = [{'kind': 'key', 'args': {'name': 'back'}, 'uid': 'a' * 32}]
    normalized = situations.normalize_rules([rule()], source, owner='demo')[0]
    assert normalized['step_uid'] == 'a' * 32
    assert normalized['expected']['package'] == 'com.demo'
    assert normalized['steps'][0]['kind'] == 'swipe'
    assert normalized['revision']
    for bad in [rule(expected={}), rule(step_uid='b' * 32), rule(package='')]:
        with pytest.raises(ValueError):
            situations.normalize_rules([bad], source, owner='demo')


@pytest.mark.parametrize('bad', [
    {'when': {'any': [{'all': [{'unknownKey': 'x'}]}]}},
    {'when': {'any': [{'all': [], 'none': [{'text': 'x'}]}]}},
    {'when': {'any': [{'all': [{'text': 'ОК'}]}]}},
    {'steps': [{'kind': 'shell', 'args': {'cmd': 'rm -rf /'}}]},
    {'max_attempts': 4},
])
def test_unsafe_ambiguous_or_unbounded_rules_rejected(bad):
    with pytest.raises(ValueError):
        situations.normalize_rules([rule(**bad)])


def test_application_rule_uses_own_bindings_and_has_no_source_step():
    raw = rule(scope='application', scenario='', step_uid='',
               steps=[{'kind': 'type', 'args': {'value': ''}, 'param': 'query'}])
    with pytest.raises(ValueError):
        situations.normalize_rules([raw])
    raw['bindings'] = {'query': {'source': 'literal', 'value': 'Лампа'}}
    actual = situations.normalize_rules([raw])[0]
    assert actual['bindings']['query']['value'] == 'Лампа'
    assert actual['step_uid'] == ''
    assert actual['scenario'] == ''


def test_predicate_normalization_does_not_mutate_callers():
    raw = rule()
    original = deepcopy(raw)
    normalized = situations.normalize_rules([raw])[0]
    normalized['when']['any'][0]['all'][0]['text'] = 'Changed'
    assert raw == original
