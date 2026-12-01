"""Saved-tree diagnostics: no device, model or scenario execution."""
import json
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from farm import config, execution, scenarios
from farm.api import jobs as api
from farm.devices import runner as R
from farm.recorder import save, steps


@pytest.fixture
def saved(monkeypatch, tmp_path):
    root = tmp_path / 'artifacts'
    directory = root / 'abcdef123456'
    directory.mkdir(parents=True)
    monkeypatch.setattr(config, 'ARTIFACTS_DIR', root)
    source = tmp_path / 'scenarios'
    source.mkdir()
    monkeypatch.setattr(config, 'SCENARIOS_DIR', source)
    item = steps.normalize_step({'kind': 'click', 'selector': {
        'call': 'click', 'args': 'resourceId="com.demo:id/go"', 'fallbacks': []}})
    path = save.save('demo', {'name': 'Demo', 'description': '', 'watch_popups': False}, {}, [item])
    recipe = save.load_recipe('demo')
    assert recipe['steps'][0]['selector']['args'] == 'resourceId="com.demo:id/go"'
    sc = execution.freeze(scenarios._load_file(path))
    job = R.Job('abcdef123456', 'demo', 'Demo', 'fake', 'Fake phone', {}, _scenario=sc)
    job.status = 'failed'
    job.timeline = [{'i': 0, 'label': 'Continue', 'status': 'failed'}]
    monkeypatch.setattr(api.runner, 'get', lambda jid: job if jid == job.id else None)
    monkeypatch.setattr(R, '_app_version', lambda _: None)
    R._finish_timeline(job, directory)
    (directory / 'failure_size.json').write_text('{"width":1000,"height":2000}')
    return directory, job, sc.execution_recipe


def call(job_id='abcdef123456'):
    endpoint = getattr(api, 'failure_analysis', None)
    assert callable(endpoint), 'saved failure analysis endpoint is missing'
    return endpoint(job_id)


def xml(count):
    return '<hierarchy>' + ''.join(
        f'<node bounds="[100,{i*200}][400,{i*200+100}]" '
        'resource-id="com.demo:id/go" text="Continue" '
        'visible-to-user="true" enabled="true"/>' for i in range(count)) + '</hierarchy>'


@pytest.mark.parametrize('count,state', [(1, 'unique'), (0, 'absent'), (2, 'ambiguous')])
def test_saved_selector_diagnostics(saved, count, state):
    directory, _, _ = saved
    (directory / 'failure_hierarchy.xml').write_text(xml(count))
    result = call()
    assert result['basis'] == 'saved_snapshot' and result['state'] == state
    assert result['checks'][0]['matches'] == count
    assert result['checks'][0]['visible_matches'] == count


def test_equivalent_recorded_targets_are_analyzed_once_in_original_order(saved):
    directory, job, _ = saved
    item = steps.normalize_step({'kind': 'click', 'selector': {
        'call': 'click', 'args': 'text="Continue"', 'fallbacks': [
            'text="Continue", packageName="com.demo"',
            'packageName="com.demo", text="Continue"']}, 'texts': ['Continue']})
    path = save.save('demo', {'name': 'Demo', 'description': '', 'watch_popups': False}, {}, [item], overwrite=True)
    assert save.load_recipe('demo')['steps'][0]['texts'] == ['Continue']
    job._scenario = execution.freeze(scenarios._load_file(path))
    R._finish_timeline(job, directory)
    (directory / 'failure_hierarchy.xml').write_text(xml(1))
    result = call()
    assert [check['label'] for check in result['checks']] == [
        'text="Continue"', 'text="Continue", packageName="com.demo"']
    assert [check['matches'] for check in result['checks']] == [1, 0]


def test_compound_expected_result_keeps_app_condition(saved):
    directory, _, recipe = saved
    recipe['steps'] = [{'kind': 'wait', 'args': {'timeout': 20, 'on_fail': 'fail'},
                        'any': ['text="Continue", packageName="com.demo"']}]
    (directory / 'failure_hierarchy.xml').write_text(xml(1).replace(
        'text="Continue"', 'text="Continue" package="other.app"'))
    assert call()['state'] == 'absent'


def test_root_call_step_never_borrows_a_child_target(saved):
    directory, job, recipe = saved
    recipe['steps'] = [{'kind': 'call', 'args': {'scenario': 'child'}}]
    def forbidden_lookup(*_):
        raise AssertionError('child execution must not be loaded by diagnostics')
    job._scenario.execution_scenarios = SimpleNamespace(get=forbidden_lookup)
    (directory / 'failure_hierarchy.xml').write_text(xml(1))
    result = call()
    assert result['state'] == 'unknown' and result['checks'] == []
    assert 'блок' in result['message']


def test_wrong_execution_revision_is_not_replayed(saved):
    directory, _, _ = saved
    (directory / 'failure_hierarchy.xml').write_text(xml(1))
    report = json.loads((directory / 'report.json').read_text())
    report['execution_revision'] = 'other'
    (directory / 'report.json').write_text(json.dumps(report))
    with pytest.raises(HTTPException) as exc:
        call()
    assert exc.value.status_code == 409


@pytest.mark.parametrize('bad', ['../../other', 'abcdef/../other', 'not-a-job'])
def test_unsafe_job_id_is_rejected_before_lookup(saved, bad):
    with pytest.raises(HTTPException) as exc:
        call(bad)
    assert exc.value.status_code == 400


def test_artifact_symlink_cannot_escape_job_directory(saved, tmp_path):
    directory, _, _ = saved
    outside = tmp_path / 'outside.xml'
    outside.write_text(xml(1))
    (directory / 'failure_hierarchy.xml').symlink_to(outside)
    with pytest.raises(HTTPException) as exc:
        call()
    assert exc.value.status_code == 400


@pytest.mark.parametrize('problem', ['missing_size', 'bad_size', 'doctype', 'oversized',
                                      'excess_nodes', 'deep_xml', 'large_json', 'wrong_root', 'unsupported'])
def test_incomplete_or_unsafe_observation_stays_unknown(saved, problem):
    directory, _, recipe = saved
    raw = xml(1)
    if problem == 'missing_size':
        (directory / 'failure_size.json').unlink()
    elif problem == 'bad_size':
        (directory / 'failure_size.json').write_text('{"width":0,"height":2000}')
    elif problem == 'doctype':
        raw = '<!DOCTYPE x [<!ENTITY e "expanded">]>' + raw
    elif problem == 'oversized':
        raw = ' ' * (3 * 1024 * 1024)
    elif problem == 'excess_nodes':
        raw = '<hierarchy>' + '<node/>' * 5001 + '</hierarchy>'
    elif problem == 'deep_xml':
        raw = '<node>' * 102 + '</node>' * 102
    elif problem == 'large_json':
        (directory / 'report.json').write_text(' ' * (600 * 1024) + '{}')
    elif problem == 'wrong_root':
        raw = '<not-a-ui-dump/>'
    else:
        recipe['steps'] = [{'kind': 'shell', 'args': {'cmd': 'must never execute'}}]
    (directory / 'failure_hierarchy.xml').write_text(raw)
    result = call()
    assert result['state'] == 'unknown' and result['checks'] == []


def test_unique_node_does_not_claim_visibility_when_dump_has_no_flag(saved):
    directory, _, _ = saved
    (directory / 'failure_hierarchy.xml').write_text(xml(1).replace('visible-to-user="true"', ''))
    result = call()
    assert result['state'] == 'unique'
    assert result['checks'][0]['visible_matches'] is None


def test_literal_selector_preserves_whitespace(saved):
    directory, _, recipe = saved
    recipe['steps'] = [steps.normalize_step({'kind': 'click', 'selector': {
        'call': 'click', 'args': 'text="Continue"', 'fallbacks': []}})]
    (directory / 'failure_hierarchy.xml').write_text(xml(1).replace('text="Continue"', 'text=" Continue "'))
    result = call()
    assert result['state'] == 'absent' and result['checks'][0]['matches'] == 0


def test_matching_node_with_zero_or_unknown_bounds_is_not_dropped(saved):
    directory, _, _ = saved
    (directory / 'failure_hierarchy.xml').write_text(xml(1).replace('[100,0][400,100]', '[0,0][0,0]'))
    result = call()
    assert result['state'] == 'unique' and result['checks'][0]['matches'] == 1
    assert result['checks'][0]['in_bounds_matches'] is None
