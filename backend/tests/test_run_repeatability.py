"""Summaries are scoped to the displayed attempt, never a neighbouring success."""
import importlib
import json
import pytest


REVISION = 'a' * 64


def helper():
    assert importlib.util.find_spec('farm.run_repeatability') is not None, 'repeatability helper is missing'
    return importlib.import_module('farm.run_repeatability')


def attempt(job_id='anchor', finished_at=100, **changes):
    return {**dict(job_id=job_id, finished_at=finished_at, scenario_key='demo',
                   execution_bundle_revision=REVISION, serial='phone', outcome='clean',
                   environment_key='env-one', grouping_key='group-one'), **changes}


def snapshot(attempts=(), **changes):
    return {**dict(attempts=list(attempts), storage_status='available',
                   retention={'truncated': False, 'history_reset': False}), **changes}


def row(job_id='anchor', **changes):
    return {**dict(serial='phone', state='clean', evidence={'job_id': job_id, 'finished_at': 100, 'status': 'passed'}), **changes}


def summarize(data, selected=None):
    return helper().attach([selected or row()], 'demo', REVISION, data)[0]['repeatability']


def test_counts_use_exact_anchor_group_and_never_expose_raw_records():
    rows = [attempt(), attempt('failed', 90, outcome='failed'),
            attempt('intervention', 80, outcome='intervened'),
            attempt('cancel', 70, outcome='cancelled'), attempt('unknown', 60, outcome='unknown'),
            attempt('new-env', 200, environment_key='env-two', grouping_key='group-two'),
            attempt('foreign-device', 300, serial='secret-other-phone'),
            attempt('other-scenario', 300, scenario_key='other'),
            attempt('old-bundle', 300, execution_bundle_revision='b' * 64)]
    rows[0]['params'] = {'password': 'SECRET'}
    result = summarize(snapshot(rows))
    assert result['state'] == 'available'
    assert result['counts'] == {'clean': 1, 'failed': 1, 'intervened': 1, 'cancelled': 1, 'unknown': 1}
    assert result['total'] == 5
    assert (result['first_at'], result['last_at']) == (60, 100)
    assert result['mixed'] is True
    raw = json.dumps(result)
    assert all(value not in raw for value in ('SECRET', 'params', 'secret-other-phone', 'foreign-device', 'group-one'))


@pytest.mark.parametrize('storage,state', [('missing', 'not_recorded'), ('unavailable', 'unavailable')])
def test_absent_history_is_not_zero_failures(storage, state):
    result = summarize(snapshot([attempt()], storage_status=storage))
    assert result['state'] == state
    assert result['counts'] is None
    assert result['total'] is None
    assert result['mixed'] is None


@pytest.mark.parametrize('selected', [row('absent'), row(evidence=None)])
def test_missing_anchor_does_not_borrow_other_attempt(selected):
    result = summarize(snapshot([attempt()]), selected)
    assert result['state'] == 'not_recorded'
    assert result['counts'] is None


@pytest.mark.parametrize('changes', [
    {'grouping_key': None}, {'environment_key': None}, {'outcome': 'unknown'},
    {'conflicting_delivery': True},
])
def test_unknown_anchor_never_borrows_a_known_environment(changes):
    result = summarize(snapshot([attempt(**changes), attempt('older', 90)]))
    assert result['state'] == 'uncomparable'
    assert result['counts'] is None


def test_current_bundle_and_serial_are_required_for_anchor_itself():
    result = summarize(snapshot([attempt(execution_bundle_revision='b' * 64), attempt('other', 90)]))
    assert result['state'] == 'not_recorded'
    result = summarize(snapshot([attempt(serial='other-phone'), attempt('other', 90)]))
    assert result['state'] == 'not_recorded'


def test_only_latest_twenty_same_group_attempts_are_counted():
    result = summarize(snapshot([attempt(str(i), i, outcome='failed' if i == 1 else 'clean')
                                 for i in range(1, 26)],
                                retention={'truncated': True, 'history_reset': True}), row('25'))
    assert result['total'] == 20
    assert result['counts']['failed'] == 0
    assert result['counts']['clean'] == 20
    assert result['mixed'] is False
    assert result['limited'] is True
    assert (result['first_at'], result['last_at']) == (6, 25)
    assert result['retention'] == {'truncated': True, 'history_reset': True}


def test_cancelled_and_intervened_are_not_clean_or_failed():
    result = summarize(snapshot([attempt(outcome='intervened'), attempt('cancel', 90, outcome='cancelled')]))
    assert result['total'] == 2
    assert result['counts'] == {'clean': 0, 'failed': 0, 'intervened': 1, 'cancelled': 1, 'unknown': 0}
    assert result['mixed'] is False


def test_duplicate_snapshot_delivery_never_inflates_counts():
    data = attempt()
    result = summarize(snapshot([data, dict(data)]))
    assert result['total'] == 1
    assert result['counts']['clean'] == 1


def test_api_reads_ledger_once_for_current_bundle_and_existing_devices_only(tmp_path, monkeypatch):
    import hashlib
    from farm import adb, execution, scenarios, device_run_evidence, run_attempt_ledger
    from farm.api import compatibility_matrix as api
    from farm.capability_history import HistoryStore
    from farm.devices.registry import Device
    from farm.devices.runner import Job, Runner

    source = tmp_path / 'scenarios' / 'demo.py'
    source.parent.mkdir()
    source.write_text('def run(ctx):\n    pass\n')
    sc = scenarios.Scenario(key='demo', name='Demo', description='', params={}, path=str(source),
                           mtime=0, sha256=hashlib.sha256(source.read_bytes()).hexdigest())
    frozen = execution.freeze(sc)
    revision = frozen.execution_bundle_revision
    local_runner = Runner()
    monkeypatch.setattr(api.scenarios, 'get', lambda key: sc)
    monkeypatch.setattr(api.registry, 'all', lambda: [Device(serial='phone')])
    monkeypatch.setattr(api, 'runner', local_runner)
    monkeypatch.setattr(api, 'history_store', lambda: HistoryStore(tmp_path / 'profiles.sqlite3'))
    monkeypatch.setattr(adb, 'shell', lambda *args, **kwargs: pytest.fail('GET must not call ADB'))

    def finish(job_id, stamp, status='passed', serial='phone'):
        job = Job(job_id, 'demo', 'Demo', serial, serial, {'password': 'SECRET'})
        job._scenario, job.status, job.finished_at = frozen, status, stamp
        job.timeline, job.step_total = [{'i': 0, 'status': 'ok'}], 1
        before = dict(android='15', api=35, version_name='1', version_code='1', system_locale='en-US',
                      app_locale_override='en-US', language='en-US', language_source='android_app_override',
                      observed_at=10, status='measured')
        job.compatibility_environment = dict(schema=1, job_id=job_id, serial=serial, bundle_revision=revision,
            apps=[dict(package='com.example.demo', before=before, after={**before, 'observed_at': 20}, status='verified')])
        assert device_run_evidence.record_completed(job)
        return job

    finish('failed', 100, 'failed')
    current = finish('anchor', 200)
    assert device_run_evidence.record_completed(current)
    finish('hidden', 300, serial='unregistered-secret-phone')
    calls = []
    original = run_attempt_ledger.read
    def traced(*args, **kwargs):
        calls.append((args, kwargs))
        return original(*args, **kwargs)
    monkeypatch.setattr(run_attempt_ledger, 'read', traced)
    response = api.scenario_compatibility('demo')
    assert len(calls) == 1
    assert calls[0] == ((), {'scenario_key': 'demo', 'bundle_revision': revision})
    repeated = response['rows'][0]['repeatability']
    assert repeated['total'] == 2 and repeated['mixed'] is True
    assert len(response['rows']) == 1
    assert 'SECRET' not in json.dumps(response)
    assert 'unregistered-secret-phone' not in json.dumps(response)
    assert not (tmp_path / 'profiles.sqlite3').exists()
