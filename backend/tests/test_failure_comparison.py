"""Synthetic retained runs; never executes a scenario or probes a device."""
from copy import deepcopy
import json
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from farm import config, compatibility_environment as env
from farm.api import jobs as api
from farm.devices import runner as R
from farm.recorder import steps


def write_report(root, job):
    directory = root / job.id
    directory.mkdir(exist_ok=True, parents=True)
    report = dict(job=job.id, status=job.status, serial=job.serial, finished_at=job.finished_at,
                  execution_revision=job._scenario.execution_revision,
                  execution_bundle_revision=job._scenario.execution_bundle_revision,
                  error=job.error, operator_actions=deepcopy(job.operator_actions),
                  review_flags=deepcopy(job.review_flags), steps=deepcopy(job.timeline))
    for item in report['steps']:
        item.setdefault('layer', None)
        item.setdefault('detail', '')
        item.setdefault('degraded', False)
    (directory / 'report.json').write_text(json.dumps(report))
    return report


def make_pair(root):
    """Normalized recipe and explicitly synthetic frozen scenario identity."""
    recipe = {'code_sha256': 'fixture-code', 'line_map': {'10': 0, '11': 1}, 'steps': [
        steps.normalize_step({'kind': 'launch_app', 'args': {'package': 'com.demo'}}),
        steps.normalize_step({'kind': 'click', 'selector': {'call': 'click',
                              'args': 'resourceId="com.demo:id/go"', 'fallbacks': []}})]}
    sc = SimpleNamespace(recorded=True, execution_recipe=recipe, sha256='fixture-code',
                         execution_revision='fixture-revision', execution_bundle_revision='fixture-bundle')
    jobs = []
    for jid, status, start, end in [('aaaaaa', 'passed', 10., 20.), ('bbbbbb', 'failed', 30., 40.)]:
        job = R.Job(jid, 'demo', 'Demo', 'fake', 'Fake phone', {'value': True},
                    status=status, started_at=start, finished_at=end, _scenario=deepcopy(sc),
                    account_bindings=[], step_total=2)
        job.error = 'synthetic failure' if status == 'failed' else ''
        job.timeline = [{'i': 0, 'status': 'ok', 'label': 'Open', 'layer': None, 'degraded': False},
                        {'i': 1, 'status': 'failed' if status == 'failed' else 'ok',
                         'label': 'Continue', 'layer': None if status == 'failed' else 'selector',
                         'degraded': False, 'shot': '99_failure.jpg' if status == 'failed' else 'step_02.jpg'}]
        observed = dict(android='14', api=34, version_name='1.0', version_code='1',
                        system_locale='en-US', app_locale_override='en-US', language='en-US',
                        language_source='android_app_override', observed_at=start, status='measured')
        job.compatibility_environment = dict(schema=1, job_id=jid, serial='fake',
            bundle_revision='fixture-bundle', apps=[dict(package='com.demo', before=observed,
            after=dict(observed, observed_at=end), status='verified')])
        write_report(root, job)
        jobs.append(job)
    clean, failed = jobs
    directory = root / failed.id
    (directory / 'failure_size.json').write_text('{"width":1000,"height":2000}')
    (directory / 'failure_hierarchy.xml').write_text('<hierarchy/>')
    return failed, clean


@pytest.fixture
def pair(tmp_path, monkeypatch):
    def forbidden(*args, **kwargs):
        pytest.fail('comparison attempted a device/model/execution operation')
    monkeypatch.setattr(env, 'probe_many', forbidden)
    monkeypatch.setattr(env, 'current', forbidden)
    monkeypatch.setattr(api.runner, 'submit', forbidden)
    from farm import adb, execution
    monkeypatch.setattr(adb, 'shell', forbidden)
    monkeypatch.setattr(execution, 'freeze', forbidden)
    failed, clean = make_pair(tmp_path)
    monkeypatch.setattr(config, 'ARTIFACTS_DIR', tmp_path)
    return tmp_path, failed, clean


def compare(pair, retained=None):
    from farm.failure_comparison import compare
    root, failed, clean = pair
    return compare(failed, [failed, clean] if retained is None else retained, root)


def test_exact_pair_has_current_only_target_facts(pair):
    result = compare(pair)
    assert result['state'] == 'matched'
    comp = result['comparison']
    assert comp['confidence'] == 'trusted' and comp['detail_state'] == 'available'
    assert comp['baseline']['job_id'] == pair[2].id and comp['step']['index'] == 1
    assert comp['current_target'] == {'state': 'absent', 'checks': [
        {'target_index': 0, 'matches': 0, 'visible_matches': 0, 'enabled_matches': 0}]}
    assert 'target' not in comp['baseline_step']
    assert 'resourceId' not in json.dumps(result)


@pytest.mark.parametrize('field,value', [('params', {'value': 1}), ('params', {'other': None}),
    ('account_bindings', [{'id': 'a', 'platform': 'test', 'serial': 'fake'}]),
    ('serial', 'other'), ('speed', 2.), ('start_step', 1), ('stop_step', 1)])
def test_different_accepted_inputs_not_selected(pair, field, value):
    setattr(pair[2], field, value)
    assert compare(pair)['state'] != 'matched'


@pytest.mark.parametrize('value', [None, [], {'x': float('nan')}, {'x': 's' * 32769},
    {'x': [[[[[[[[[[[[[[[[[1]]]]]]]]]]]]]]]]]}])
def test_unknown_or_unbounded_params(pair, value):
    pair[1].params = value
    assert compare(pair)['reason'] == 'inputs_unknown'


def test_account_order_and_revision_presence_are_identity(pair):
    first = {'id': 'a', 'platform': 'demo', 'serial': 'fake'}
    second = dict(first, id='b')
    pair[1].account_bindings = [first, second]
    pair[2].account_bindings = [second, first]
    assert compare(pair)['state'] != 'matched'
    pair[2].account_bindings = [dict(first, identity_revision='1'), second]
    assert compare(pair)['state'] != 'matched'
    pair[2].account_bindings = deepcopy(pair[1].account_bindings)
    assert compare(pair)['state'] == 'matched'
    pair[1].account_bindings = None
    assert compare(pair)['reason'] == 'inputs_unknown'


@pytest.mark.parametrize('problem', ['operator', 'review', 'error', 'retried', 'skipped', 'blind',
    'degraded', 'duplicate', 'hole', 'repeat', 'future'])
def test_candidate_must_be_full_clean(pair, problem):
    clean = pair[2]
    if problem == 'operator': clean.operator_actions = [{}]
    elif problem == 'review': clean.review_flags = ['fallback']
    elif problem == 'error': clean.error = 'error'
    elif problem in ('retried', 'skipped', 'blind'): clean.timeline[0]['status'] = problem
    elif problem == 'degraded': clean.timeline[0]['degraded'] = True
    elif problem == 'duplicate': clean.timeline.append(deepcopy(clean.timeline[0]))
    elif problem == 'hole': clean.timeline.pop(0)
    elif problem == 'repeat': clean.timeline[0]['n'] = 2
    elif problem == 'future': clean.finished_at = 31.
    write_report(pair[0], clean)
    assert compare(pair)['state'] != 'matched'


@pytest.mark.parametrize('kind', ['loop', 'branch', 'call', 'finish', 'budget', 'unknown', 'shell'])
def test_unsupported_outer_flow(pair, kind):
    pair[1]._scenario.execution_recipe['steps'][0]['kind'] = kind
    assert compare(pair)['state'] == 'unsupported'


@pytest.mark.parametrize('key,value', [('optional', True), ('retries', 1)])
def test_optional_and_auto_retry_unsupported(pair, key, value):
    pair[1]._scenario.execution_recipe['steps'][1][key] = value
    assert compare(pair)['state'] == 'unsupported'


def test_account_derived_input_is_unknown(pair):
    pair[1]._scenario.execution_recipe['steps'][1].update(kind='type', args={'account': 'password'})
    assert compare(pair)['reason'] == 'inputs_unknown'


@pytest.mark.parametrize('problem', ['duplicate', 'hole', 'two_failed', 'repeat', 'assisted'])
def test_failed_prefix_unambiguous(pair, problem):
    job = pair[1]
    if problem == 'duplicate': job.timeline.append(deepcopy(job.timeline[0]))
    elif problem == 'hole': job.timeline.pop(0)
    elif problem == 'two_failed': job.timeline[0]['status'] = 'failed'
    elif problem == 'repeat': job.timeline[0]['n'] = 2
    else: job.timeline[0]['status'] = 'retried'
    assert compare(pair)['state'] != 'matched'


def partial(job):
    app = job.compatibility_environment['apps'][0]
    app['status'] = 'unknown'
    for phase in ('before', 'after'):
        app[phase].update(status='partial', language=None, language_source=None, app_locale_override='')


@pytest.mark.parametrize('dimension,value', [('android', '15'), ('api', 35), ('version_name', '2'),
    ('version_code', '2'), ('system_locale', 'ru-RU'), ('app_locale_override', 'ru-RU')])
def test_known_mismatch_even_amid_unknown_language(pair, dimension, value):
    partial(pair[1]); partial(pair[2])
    for phase in ('before', 'after'):
        pair[2].compatibility_environment['apps'][0][phase][dimension] = value
    assert compare(pair)['reason'] == 'known_environment_mismatch'


@pytest.mark.parametrize('mode', ['unknown_language', 'absent', 'missing_package'])
def test_unknown_environment_still_yields_reference(pair, mode):
    if mode == 'unknown_language': partial(pair[1]); partial(pair[2])
    elif mode == 'absent': pair[1].compatibility_environment = pair[2].compatibility_environment = None
    else: pair[1].compatibility_environment['apps'] = []
    comp = compare(pair)['comparison']
    assert comp['confidence'] == 'reference' and comp['unknown_environment']


def test_environment_changed_internally_is_excluded(pair):
    partial(pair[2])
    pair[2].compatibility_environment['apps'][0]['after']['version_name'] = '2'
    assert compare(pair)['reason'] == 'known_environment_mismatch'


def test_malformed_bound_environment_is_not_missing(pair):
    pair[1].compatibility_environment['job_id'] = 'cccccc'
    assert compare(pair)['reason'] == 'environment_invalid'


def test_trusted_older_wins_over_newer_partial(pair):
    root, failed, clean = pair
    newer = R.Job('cccccc', clean.scenario_key, '', clean.serial, '', deepcopy(clean.params),
                  status='passed', started_at=21., finished_at=29., _scenario=clean._scenario,
                  account_bindings=[], step_total=2, timeline=deepcopy(clean.timeline))
    write_report(root, newer)
    assert compare(pair, [newer, clean])['comparison']['baseline']['job_id'] == clean.id


@pytest.mark.parametrize('field,value', [('job', 'cccccc'), ('status', 'passed'), ('serial', 'other'),
    ('finished_at', 39.), ('execution_revision', 'other'), ('execution_bundle_revision', 'other'),
    ('operator_actions', [{}]), ('review_flags', ['fallback'])])
def test_current_report_must_match_retained_snapshot(pair, field, value):
    report = write_report(pair[0], pair[1]); report[field] = value
    (pair[0] / pair[1].id / 'report.json').write_text(json.dumps(report))
    assert compare(pair)['reason'] == 'report_invalid'


@pytest.mark.parametrize('missing', ['scenario', 'revision', 'bundle', 'map', 'report'])
def test_no_reconstruction_from_current_recipe_or_legacy_report(pair, missing):
    job = pair[1]
    if missing == 'scenario': job._scenario = None
    elif missing == 'revision': job._scenario.execution_revision = ''
    elif missing == 'bundle': job._scenario.execution_bundle_revision = ''
    elif missing == 'map': job._scenario.execution_recipe.pop('line_map')
    else: (pair[0] / job.id / 'report.json').unlink()
    assert compare(pair)['state'] == 'unknown'


@pytest.mark.parametrize('problem', ['private_screen', 'account_screen_check', 'operation_uncertain', 'operation_unavailable'])
def test_private_or_uncertain_evidence_not_projected(pair, problem):
    if problem == 'private_screen': pair[1].timeline[1][problem] = True
    else: pair[1].failure_kind = problem
    result = compare(pair)
    assert result['reason'] == 'private_evidence' and result['comparison'] is None


def test_only_exact_existing_step_shots_used(pair):
    root, failed, clean = pair
    (root / failed.id / '99_failure.jpg').write_bytes(b'fake jpg')
    (root / clean.id / 'step_02.jpg').write_bytes(b'fake jpg')
    comp = compare(pair)['comparison']
    assert comp['current']['shot'] == '99_failure.jpg'
    assert comp['baseline_step']['shot'] == 'step_02.jpg'
    (root / clean.id / 'step_02.jpg').unlink()
    (root / clean.id / 'step_01.jpg').write_bytes(b'fake jpg')
    assert compare(pair)['comparison']['baseline_step']['shot'] is None


def test_same_layer_without_other_evidence_is_limited(pair):
    (pair[0] / pair[1].id / 'failure_hierarchy.xml').unlink()
    pair[1].timeline[1]['layer'] = 'selector'
    write_report(pair[0], pair[1])
    assert compare(pair)['comparison']['detail_state'] == 'limited'


def test_no_secret_values_in_dto(pair):
    for job in pair[1:]: job.params = {'password': 'DO-NOT-EXPOSE-THIS'}
    assert 'DO-NOT-EXPOSE-THIS' not in json.dumps(compare(pair))


def test_api_validates_id_and_requires_retained_job(pair, monkeypatch):
    endpoint = getattr(api, 'failure_comparison', None)
    assert callable(endpoint)
    monkeypatch.setattr(api.runner, 'get', lambda _: None)
    for jid, code in [('../x', 400), ('cccccc', 404)]:
        with pytest.raises(HTTPException) as exc: endpoint(jid)
        assert exc.value.status_code == code


def test_api_returns_real_fixture_dto(pair, monkeypatch):
    root, failed, clean = pair
    monkeypatch.setattr(api.runner, 'get', lambda jid: failed if jid == failed.id else None)
    monkeypatch.setattr(api.runner, 'jobs', {j.id: j for j in (clean, failed)})
    monkeypatch.setattr(api.runner, 'order', [clean.id, failed.id])
    assert api.failure_comparison(failed.id)['state'] == 'matched'


def test_oversized_environment_cannot_be_reclassified_as_absent(pair):
    pair[1].compatibility_environment = {'bad': 'x' * (513 * 1024)}
    assert compare(pair)['reason'] == 'environment_invalid'


def test_retention_and_report_reads_are_bounded(pair):
    from farm.failure_comparison import compare as run
    root, failed, clean = pair
    candidates = []
    for i in range(510):
        candidate = SimpleNamespace(**{key: deepcopy(value) for key, value in vars(clean).items()
                                      if key not in ('_state_lock', '_cancel', '_decided')})
        candidate.id = f'{100000 + i:06x}'
        candidate.compatibility_environment['job_id'] = candidate.id
        candidates.append(candidate)
    result = run(failed, candidates, root)
    assert result['scope']['jobs_scanned'] == 500
    assert result['scope']['reports_read'] <= 25
    assert result['scope']['truncated'] is True
    assert result['reason'] == 'search_window_exhausted'


def test_report_only_history_never_becomes_a_candidate(pair):
    assert compare(pair, [])['reason'] == 'no_clean_history'


def test_oversized_and_deep_report_stay_unknown(pair):
    path = pair[0] / pair[1].id / 'report.json'
    path.write_text(' ' * (513 * 1024) + '{}')
    assert compare(pair)['reason'] == 'report_invalid'
    path.write_text('{"nested":' + '[' * 50 + '0' + ']' * 50 + '}')
    assert compare(pair)['reason'] == 'report_invalid'


def test_replay_must_return_same_index(pair, monkeypatch):
    from farm import failure_replay
    monkeypatch.setattr(failure_replay, 'analyze', lambda *args: {
        'state': 'unique', 'step': {'index': 0}, 'checks': []})
    assert compare(pair)['comparison']['current_target'] is None


def test_ambiguous_and_unknown_visibility_facts(pair):
    path = pair[0] / pair[1].id / 'failure_hierarchy.xml'
    path.write_text('<hierarchy>' + '<node resource-id="com.demo:id/go" bounds="[1,1][20,20]"/>' * 2 + '</hierarchy>')
    target = compare(pair)['comparison']['current_target']
    assert target['state'] == 'ambiguous'
    assert target['checks'][0]['visible_matches'] is None
    assert target['checks'][0]['enabled_matches'] is None


def test_symlink_shot_is_not_projected(pair):
    root, failed, clean = pair
    (root / failed.id / '99_failure.jpg').write_bytes(b'fake jpg')
    (root / clean.id / 'step_02.jpg').symlink_to(root / failed.id / '99_failure.jpg')
    assert compare(pair)['comparison']['baseline_step']['shot'] is None


def test_valid_richer_evidence_can_follow_limited_candidate(pair):
    root, failed, clean = pair
    (root / failed.id / 'failure_hierarchy.xml').unlink()
    clean.timeline[1]['layer'] = None
    write_report(root, clean)
    older = SimpleNamespace(**{key: deepcopy(value) for key, value in vars(clean).items()
                              if key not in ('_state_lock', '_cancel', '_decided')})
    older.id = 'cccccc'; older.finished_at = 19.
    older.compatibility_environment['job_id'] = older.id
    write_report(root, older)
    (root / failed.id / '99_failure.jpg').write_bytes(b'jpg')
    (root / older.id / 'step_02.jpg').write_bytes(b'jpg')
    comp = compare(pair, [clean, older])['comparison']
    assert comp['baseline']['job_id'] == older.id and comp['detail_state'] == 'available'


def test_other_identity_is_filtered_before_expensive_snapshot(pair, monkeypatch):
    from farm import failure_comparison as module
    pair[2].scenario_key = 'another_scenario'
    original = module.snapshot
    calls = []
    def counted(job):
        calls.append(job.id)
        return original(job)
    monkeypatch.setattr(module, 'snapshot', counted)
    assert compare(pair)['state'] != 'matched'
    assert calls == [pair[1].id]


def test_silent_wait_skip_cannot_prove_clean_execution(pair):
    pair[1]._scenario.execution_recipe['steps'][0] = steps.normalize_step({
        'kind': 'wait', 'args': {'on_fail': 'skip'}, 'any': ['text="Ready"']})
    assert compare(pair)['state'] == 'unsupported'
