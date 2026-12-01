"""Execute generated recipes against a small screen model, without a device."""
from types import SimpleNamespace

import pytest
from farm import config, scenarios, show_once as flow
from farm.recorder import codegen, save


@pytest.fixture
def recording(tmp_path, monkeypatch):
    monkeypatch.setattr(config, 'SCENARIOS_DIR', tmp_path / 'scenarios')
    monkeypatch.setattr(config, 'DATA_DIR', tmp_path / 'data')
    (tmp_path / 'scenarios').mkdir()
    scenarios._cache.clear()
    return flow.create({'source_serial': 'source', 'recipe': {
        'meta': {'name': 'Demo', 'human': False, 'watch_popups': False},
        'steps': [{'kind': 'launch_app', 'args': {'package': 'com.example.app'}},
                  {'kind': 'key', 'args': {'name': 'enter'}}]}})


def prepared(recording, **expected):
    draft = flow.update(recording['id'], {'revision': recording['revision'],
        'target_serial': 'target', 'expected': {'text': 'Saved', 'package': 'com.example.app', **expected}})
    return flow.prepare(draft['id'])


class Screen:
    """Deterministic device boundary; normal codegen and flow stay real."""
    def __init__(self, old=False, changes=True, launch=True):
        self.package = 'com.android.launcher'
        self.old, self.changes, self.launch = old, changes, launch
        self.text = 'Saved'
        self.actions = 0
        self.observed_packages = []

    def launch_app(self, package):
        if self.launch:
            self.package = package
            self.text = 'Saved' if self.old else ''

    def key(self, name):
        self.actions += 1
        if self.changes:
            self.text = 'Saved'

    def _matches(self, features):
        return any(all({'packageName': self.package, 'text': self.text}.get(k) == v
                       for k, v in feature.items()) for feature in features)

    def wait_for(self, features, timeout=20, on_fail='fail'):
        if not self._matches(features):
            raise RuntimeError('missing result or target app')

    def wait_for_gone(self, features, timeout=20, on_fail='fail'):
        self.observed_packages.append(self.package)
        if self._matches(features):
            raise RuntimeError('preexisting result')


def replay(draft, screen):
    recipe = save.load_recipe(draft['scenario_key'])
    namespace = {}
    exec(codegen.render(recipe['meta'], recipe['params'], recipe['steps']), namespace)
    namespace['run'](screen)


def test_appearance_rejects_old_result_before_action(recording):
    draft = prepared(recording, mode='appears', before_step=1)
    screen = Screen(old=True, changes=False)
    with pytest.raises(RuntimeError, match='preexisting'):
        replay(draft, screen)
    assert screen.actions == 0


def test_appearance_baseline_runs_in_app_after_navigation(recording):
    draft = prepared(recording, mode='appears', before_step=1)
    screen = Screen()
    replay(draft, screen)
    assert screen.observed_packages == ['com.example.app']
    assert screen.actions == 1


def test_appearance_wrong_app_is_not_absence(recording):
    draft = prepared(recording, mode='appears', before_step=1)
    screen = Screen(launch=False)
    with pytest.raises(RuntimeError, match='target app'):
        replay(draft, screen)
    assert screen.actions == 0
    assert screen.observed_packages == []


def test_appearance_still_requires_final_result(recording):
    draft = prepared(recording, mode='appears', before_step=1)
    with pytest.raises(RuntimeError, match='missing result'):
        replay(draft, Screen(changes=False))


def test_presence_preserves_navigation_and_old_text(recording):
    draft = prepared(recording)
    screen = Screen(old=True, changes=False)
    replay(draft, screen)
    assert screen.actions == 1
    assert screen.observed_packages == []


@pytest.mark.parametrize('expected', [
    {'mode': 'unknown'}, {'mode': 'appears'}, {'mode': 'appears', 'before_step': True},
    {'mode': 'appears', 'before_step': -1}, {'mode': 'appears', 'before_step': 2},
    {'mode': 'appears', 'before_step': 0},
])
def test_invalid_result_contract_is_rejected_before_save(recording, expected):
    with pytest.raises(flow.FlowError):
        prepared(recording, **expected)
    assert not flow.load(recording['id'])['scenario_key']


def test_presence_evidence_cannot_claim_new_appearance(recording):
    draft = prepared(recording)
    draft['job_id'] = 'job'
    total = len(save.load_recipe(draft['scenario_key'])['steps'])
    ev = {'id': 'job', 'scenario_key': draft['scenario_key'], 'serial': 'target',
          'status': 'passed', 'finished_at': 1, 'error': '',
          'execution_bundle_revision': draft['bundle_revision'], 'operator_actions': [],
          'review_flags': [], 'degraded': False, 'start_step': 0, 'stop_step': None,
          'step_total': total, 'timeline': [{'i': i, 'status': 'ok'} for i in range(total)]}
    runner = SimpleNamespace(get=lambda _: SimpleNamespace(status='passed'), job_dict=lambda *a, **k: ev)
    proof = flow.status(draft, runner)
    assert proof['verified']
    assert proof['result_check'] == 'present'
    assert 'наличие' in proof['message'].lower()


@pytest.mark.parametrize('prefix', [
    [{'kind': 'key', 'args': {'name': 'home'}}],
    [{'kind': 'ensure_app', 'args': {'package': 'com.example.app'}}],
    [{'kind': 'launch_app', 'args': {'package': 'com.other.app'}}],
])
def test_appearance_requires_opening_target_app_before_boundary(recording, prefix):
    recording['recipe']['steps'][:1] = prefix
    flow._write(recording)
    with pytest.raises(flow.FlowError, match='открытия приложения'):
        prepared(recording, mode='appears', before_step=1)


def test_appearance_does_not_insert_into_control_flow(recording):
    recording['recipe']['steps'].insert(1, {'kind': 'loop', 'args': {'span': 1, 'times': 2}})
    flow._write(recording)
    with pytest.raises(flow.FlowError, match='линейной'):
        prepared(recording, mode='appears', before_step=2)
    # Ordinary presence checks still accept that existing workflow.
    draft = prepared(flow.load(recording['id']), mode='present')
    assert save.load_recipe(draft['scenario_key'])['steps'][1]['args']['span'] == 1


def test_contract_edit_invalidates_old_job_and_changes_exact_bundle(recording):
    first = prepared(recording)
    first['job_id'] = 'old-proof'
    flow._write(first)
    updated = flow.update(first['id'], {'revision': first['revision'], 'expected': {
        'text': 'Saved', 'package': 'com.example.app', 'mode': 'appears', 'before_step': 1}})
    assert updated['job_id'] == ''
    second = flow.prepare(first['id'])
    assert second['bundle_revision'] != first['bundle_revision']
    assert second['result_contract'] == {'mode': 'appears', 'before_step': 1}
    assert not flow.status(second, SimpleNamespace(get=lambda _: None))['verified']
