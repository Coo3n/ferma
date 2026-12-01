"""Matrix evidence must not certify another bundle or an incomplete run."""
from types import SimpleNamespace
import json

import pytest

from farm import compatibility_matrix as matrix
from farm.capability_history import HistoryError, HistoryStore


SC = SimpleNamespace(key='scenario', name='Scenario', recorded=False)
DEVICES = [SimpleNamespace(serial='a', name='Phone A', online=True),
           SimpleNamespace(serial='b', name='Phone B', online=False)]


def job(**changes):
    return dict(id='job-1', scenario_key='scenario', serial='a', status='passed',
                execution_bundle_revision='current', finished_at=100, error='',
                operator_actions=[], review_flags=[], degraded=False,
                start_step=0, stop_step=None, step_total=1,
                timeline=[{'i': 0, 'status': 'ok', 'degraded': False}], **changes)


def changed(**changes):
    item = job()
    item.update(changes)
    return item


def result(jobs=(), snapshots=None):
    return matrix.build_matrix(SC, 'current', DEVICES, jobs, snapshots or {})


def test_exact_bundle_and_device_identity_are_required():
    data = result([job(), changed(id='other', scenario_key='another', serial='b')])
    assert [r['state'] for r in data['rows']] == ['clean', 'untested']
    assert data['summary']['tested'] == 1
    assert data['rows'][0]['evidence'] == {'job_id': 'job-1', 'finished_at': 100, 'status': 'passed'}


def test_changed_bundle_requires_recheck_and_unknown_version_never_certifies():
    data = result([changed(execution_bundle_revision='old'),
                   changed(serial='b', execution_bundle_revision='')])
    assert [r['state'] for r in data['rows']] == ['needs_recheck', 'unknown']
    assert data['summary']['tested'] == 0


@pytest.mark.parametrize('update,state', [
    ({'status': 'failed'}, 'failed'),
    ({'status': 'cancelled'}, 'partial'),
    ({'start_step': 1}, 'partial'),
    ({'stop_step': 1}, 'partial'),
    ({'review_flags': ['blind']}, 'partial'),
    ({'operator_actions': [{'decision': 'skip'}]}, 'partial'),
    ({'timeline': []}, 'partial'),
    ({'degraded': True}, 'partial'),
])
def test_terminal_evidence_does_not_promote_partial_or_failed_to_clean(update, state):
    assert result([changed(**update)])['rows'][0]['state'] == state


def test_legacy_missing_evidence_and_unfinished_run_are_not_clean():
    old = job()
    del old['operator_actions']
    assert result([old])['rows'][0]['state'] == 'unknown'
    assert result([changed(status='running', finished_at=None)])['rows'][0]['state'] == 'untested'


def test_latest_exact_result_wins_even_if_input_order_is_old_first():
    data = result([job(), changed(id='later', status='failed', finished_at=200),
                   changed(id='different-bundle', execution_bundle_revision='old', finished_at=300)])
    assert data['rows'][0]['state'] == 'failed'
    assert data['rows'][0]['evidence']['job_id'] == 'later'


def test_profile_is_historical_and_unknown_values_stay_unknown(tmp_path):
    store = HistoryStore(tmp_path / 'history.sqlite3')
    report = {'checked_at': '2026-11-29T10:00:00Z', 'status': 'partial', 'signals': [
        {'id': 'os.release', 'status': 'measured', 'value': '14'},
        {'id': 'os.sdk', 'status': 'measured', 'value': 34},
        {'id': 'os.security_patch', 'status': 'unknown', 'value': None},
        {'id': 'build.type', 'status': 'measured', 'value': 'userdebug'},
    ], 'api_key': 'never-return-this'}
    store.append('a', report)
    store.append('a', error_code='offline')
    snapshots = matrix.read_profiles(store.path, ['a', 'b'])
    data = result([job()], snapshots)
    profile = data['rows'][0]['profile']
    assert profile['historical'] is True
    assert profile['checked_at'] == '2026-11-29T10:00:00Z'
    assert profile['values'] == {'android': '14', 'api': 34, 'security_patch': None,
                                 'build_type': 'userdebug', 'build_tags': None}
    assert profile['last_error']['code'] == 'offline'
    assert data['rows'][1]['profile']['status'] == 'missing'
    assert 'never-return-this' not in json.dumps(data)


def test_profile_read_is_read_only_and_corruption_is_not_empty(tmp_path):
    missing = tmp_path / 'absent.sqlite3'
    assert matrix.read_profiles(missing, ['a']) == {}
    assert not missing.exists()
    broken = tmp_path / 'broken.sqlite3'
    broken.write_text('not sqlite')
    with pytest.raises(HistoryError):
        matrix.read_profiles(broken, ['a'])


def test_api_reads_exact_bundle_and_saved_profiles_without_device_io(tmp_path, monkeypatch):
    import hashlib
    from fastapi import HTTPException
    from farm import adb, execution, scenarios
    from farm.api import compatibility_matrix as api
    from farm.devices.registry import Device
    from farm.devices.runner import Job, Runner

    def no_device_io(*args, **kwargs):
        pytest.fail('matrix must not contact devices')

    monkeypatch.setattr(adb, 'shell', no_device_io)
    source = tmp_path / 'scenarios' / 'scenario.py'
    source.parent.mkdir()
    source.write_text('def run(ctx):\n    pass\n')
    sc = scenarios.Scenario(key='scenario', name='Test', description='', params={},
                            path=str(source), mtime=0,
                            sha256=hashlib.sha256(source.read_bytes()).hexdigest())
    revision = execution.bundle_info(sc)['revision']
    monkeypatch.setattr(api.scenarios, 'get', lambda key: sc if key == 'scenario' else None)
    monkeypatch.setattr(api.registry, 'all', lambda: [Device(serial='a')])
    local_runner = Runner()
    local_runner.jobs['j'] = Job(id='j', scenario_key='scenario', scenario_name='Test',
                                serial='a', device_name='Phone', params={'secret': 'never-return-this'},
                                status='passed', finished_at=100,
                                _scenario=SimpleNamespace(execution_bundle_revision=revision))
    monkeypatch.setattr(api, 'runner', local_runner)
    store = HistoryStore(tmp_path / 'history.sqlite3')
    monkeypatch.setattr(api, 'history_store', lambda: store)
    response = api.scenario_compatibility('scenario')
    assert response['rows'][0]['state'] == 'clean'
    assert not store.path.exists()
    assert 'never-return-this' not in json.dumps(response)
    with pytest.raises(HTTPException) as missing:
        api.scenario_compatibility('missing')
    assert missing.value.status_code == 404

    # For an ordinary Python scenario the bundle covers neighbour dependencies.
    (source.parent / 'helper.py').write_text('VERSION = 2\n')
    assert api.scenario_compatibility('scenario')['rows'][0]['state'] == 'needs_recheck'
    store.path.write_text('broken sqlite')
    with pytest.raises(HTTPException) as broken:
        api.scenario_compatibility('scenario')
    assert broken.value.status_code == 503


def version_snapshot(version='1', code='10', observed_at=90):
    return dict(android='14', api=34, version_name=version, version_code=code,
                system_locale='ru-RU', app_locale_override=None, language=None,
                language_source=None, status='partial', observed_at=observed_at)


def version_job(**changes):
    item = changed(**changes)
    item['compatibility_environment'] = {
        'schema': 1, 'job_id': item['id'], 'serial': item['serial'],
        'bundle_revision': item['execution_bundle_revision'], 'apps': [{
            'package': 'com.example.app', 'before': version_snapshot(observed_at=80),
            'after': version_snapshot(), 'status': 'unknown'}]}
    return item


@pytest.mark.parametrize('snapshot,state', [
    (version_snapshot(observed_at=490), 'same'),
    (version_snapshot('2', '20', 490), 'changed'),
    (version_snapshot(None, None, 490), 'unknown'),
    (version_snapshot('2', '20', 90), 'unknown'),
    (version_snapshot('2', '20', 501), 'unknown'),
    (version_snapshot('2', '20', 150), 'stale'),
    (None, 'unknown'),
])
def test_app_version_review_uses_known_versions_and_fresh_post_run_evidence(monkeypatch, snapshot, state):
    # All fixtures lack language: that cannot hide a measured version change.
    monkeypatch.setattr(matrix.environment.time, 'time', lambda: 500)
    monkeypatch.setattr(matrix.environment, 'current', lambda serial: {'com.example.app': snapshot} if snapshot else {})
    row = result([version_job()])['rows'][0]
    assert row['app_version_review']['state'] == state
    assert row['state'] == 'clean'  # The historical run result stays intact.
    assert row['app_version_review']['apps'][0]['package'] == 'com.example.app'


def test_app_version_review_does_not_borrow_older_or_other_bundle_success(monkeypatch):
    monkeypatch.setattr(matrix.environment.time, 'time', lambda: 500)
    monkeypatch.setattr(matrix.environment, 'current', lambda serial: {'com.example.app': version_snapshot('2', '20', 490)})
    old = version_job()
    for newest in (changed(id='latest', finished_at=200),
                   version_job(id='latest', finished_at=200, status='failed')):
        row = result([old, newest])['rows'][0]
        assert row['app_version_review'] == {'state': 'unknown', 'apps': []}
    assert result([version_job(execution_bundle_revision='old')])['rows'][0]['app_version_review']['state'] == 'unknown'


@pytest.mark.parametrize('change', ['unstable', 'unbound', 'future_after', 'wrong_package'])
def test_app_version_review_rejects_unproven_baselines(monkeypatch, change):
    monkeypatch.setattr(matrix.environment.time, 'time', lambda: 500)
    monkeypatch.setattr(matrix.environment, 'current', lambda serial: {'com.example.app': version_snapshot('2', '20', 490)})
    item = version_job()
    saved = item['compatibility_environment']
    app = saved['apps'][0]
    if change == 'unstable':
        app['after']['version_code'] = '11'
    elif change == 'unbound':
        saved['job_id'] = 'other'
    elif change == 'future_after':
        app['after']['observed_at'] = 101
    else:
        app['package'] = 'com.other.app'
    assert result([item])['rows'][0]['app_version_review']['state'] == 'unknown'


def test_fresh_success_on_updated_version_clears_old_version_warning(monkeypatch):
    monkeypatch.setattr(matrix.environment.time, 'time', lambda: 500)
    monkeypatch.setattr(matrix.environment, 'current', lambda serial: {'com.example.app': version_snapshot('2', '20', 490)})
    old = version_job()
    initial = result([old])
    assert initial['summary']['app_updates'] == 1
    fresh = version_job(id='fresh', finished_at=400)
    fresh['compatibility_environment']['apps'][0].update(
        before=version_snapshot('2', '20', 380), after=version_snapshot('2', '20', 390))
    data = result([old, fresh])
    assert data['rows'][0]['evidence']['job_id'] == 'fresh'
    assert data['rows'][0]['app_version_review']['state'] == 'same'
    assert data['summary']['app_updates'] == 0


@pytest.mark.parametrize('version,code', [('1', '20'), ('2', '10')])
def test_either_measured_version_field_can_identify_a_change(monkeypatch, version, code):
    monkeypatch.setattr(matrix.environment.time, 'time', lambda: 500)
    monkeypatch.setattr(matrix.environment, 'current', lambda serial: {'com.example.app': version_snapshot(version, code, 490)})
    assert result([version_job()])['rows'][0]['app_version_review']['state'] == 'changed'
