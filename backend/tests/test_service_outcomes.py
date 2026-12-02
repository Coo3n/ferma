"""Synthetic, local-only checks for explicit service decision evidence."""
from datetime import datetime, timezone
from copy import deepcopy
import json
from types import SimpleNamespace

import pytest

from farm.capability_history import HistoryStore
from farm.service_outcomes import OutcomeError, OutcomeEvent, OutcomeStore, correlate


def _attempt(job_id, serial='serial-a', *, version='41', revision='a' * 64, at=1796119202,
             environment=True):
    from farm.devices.runner import Job
    from farm import device_run_evidence
    job = Job(job_id, 'demo', 'Demo', serial, 'Phone', {'token': 'SECRET_PARAMS'})
    job._scenario = SimpleNamespace(key='demo', recorded=False, execution_bundle_revision=revision)
    job.status, job.finished_at = 'passed', at
    job.timeline, job.step_total = [{'i': 0, 'status': 'ok'}], 1
    before = dict(android='15', api=35, version_name=version, version_code=version,
                  system_locale='en-US', app_locale_override='en-US', language='en-US',
                  language_source='android_app_override', observed_at=at-2, status='measured')
    job.compatibility_environment = dict(schema=1, job_id=job_id, serial=serial,
        bundle_revision=revision, apps=[dict(package='com.example.demo', before=before,
        after={**before, 'observed_at': at-1}, status='verified')])
    if not environment:
        job.compatibility_environment = None
    assert device_run_evidence.record_completed(job)
    return job


@pytest.fixture
def exact_report(monkeypatch, tmp_path):
    from farm.api import service_outcomes as api
    from farm import device_diagnostics, service_outcomes
    store = OutcomeStore(tmp_path / 'outcomes.sqlite3')
    history = HistoryStore(tmp_path / 'diagnostics.sqlite3')
    monkeypatch.setattr(api.registry, 'get', lambda _: object())
    monkeypatch.setattr(service_outcomes, 'outcome_store', lambda: store)
    monkeypatch.setattr(device_diagnostics, 'history_store', lambda: history)
    return store, history, api


def test_two_close_jobs_link_their_own_version_after_store_reopen(exact_report, monkeypatch):
    from farm import run_attempt_ledger
    store, history, api = exact_report
    _attempt('job-first', version='41')
    _attempt('job-second', version='42', revision='b' * 64, at=1796119207)
    history.append('serial-a', {'checked_at': '2026-12-01T10:00:08Z', 'status': 'complete',
        'signals': [], 'checks': [], 'summary': {'measured': 7, 'attention': 0, 'unknown': 0}})
    events = [OutcomeEvent(outcome=outcome, decided_at='2026-12-01T10:00:10Z', job_id=job)
              for outcome, job in [('allow', 'job-first'), ('deny', 'job-second')]]
    store.add('serial-a', events, now=datetime(2026, 12, 1, 13, tzinfo=timezone.utc))
    # Reopen SQLite: the binding cannot depend on the importing process's memory.
    from farm import service_outcomes
    monkeypatch.setattr(service_outcomes, 'outcome_store', lambda: OutcomeStore(store.path))
    real_read, reads = run_attempt_ledger.read, []
    monkeypatch.setattr(run_attempt_ledger, 'read', lambda: reads.append(True) or real_read())
    report = api.report('serial-a')
    facts = {fact['outcome']: fact for fact in report['facts']}
    assert len(reads) == 1
    for outcome, version, revision in [('allow', '41', 'a' * 64), ('deny', '42', 'b' * 64)]:
        fact = facts[outcome]
        assert fact['source'] == 'imported_claim'
        assert fact['run_binding']['state'] == 'matched'
        evidence = fact['run_binding']['evidence']
        assert evidence['bundle_revision'] == revision
        assert evidence['environment']['apps'][0]['version_code'] == version
        assert evidence['environment']['state'] == 'observed'
        # Temporal context remains separate from exact execution evidence.
        assert fact['diagnostic']['report_id'] == 1
    raw = json.dumps(report)
    assert all(value not in raw for value in ('job-first', 'job-second', 'serial-a', 'SECRET_PARAMS', 'token',
        OutcomeStore._key('job-first'), OutcomeStore._key('job-second')))
    assert report['hypotheses'] == []


def test_exact_job_on_another_device_does_not_bind_or_leak(exact_report):
    store, _, api = exact_report
    _attempt('other-job', serial='PRIVATE_OTHER_PHONE')
    store.add('serial-a', [OutcomeEvent(outcome='deny', decided_at='2026-12-01T10:00:10Z', job_id='other-job')])
    fact = api.report('serial-a')['facts'][0]
    assert fact['run_binding'] == {'state': 'device_mismatch', 'evidence': None}
    assert 'PRIVATE_OTHER_PHONE' not in json.dumps(fact)


def _import_job(store, job_id='wanted'):
    store.add('serial-a', [OutcomeEvent(outcome='deny', decided_at='2026-12-01T10:00:10Z', job_id=job_id)])


def test_evicted_job_never_binds_to_latest_or_temporal_snapshot(exact_report, monkeypatch):
    from farm import run_attempt_ledger
    store, history, api = exact_report
    monkeypatch.setattr(run_attempt_ledger, 'MAX_RECORDS', 1)
    _attempt('wanted')
    _attempt('newer', version='42', at=1796119207)
    _import_job(store)
    history.append('serial-a', {'checked_at': '2026-12-01T10:00:08Z', 'status': 'complete',
        'signals': [], 'checks': [], 'summary': {'measured': 7, 'attention': 0, 'unknown': 0}})
    result = api.report('serial-a')
    assert result['facts'][0]['run_binding'] == {'state': 'not_retained', 'evidence': None}
    assert result['facts'][0]['diagnostic'] is not None  # Explicitly separate temporal context.
    assert result['attempt_history']['truncated'] is True
    assert result['coverage']['exact_runs'] == 0


@pytest.mark.parametrize('storage', ['missing', 'unavailable'])
def test_missing_or_corrupt_history_never_uses_latest_projection(exact_report, storage):
    from farm import run_attempt_ledger
    store, _, api = exact_report
    _attempt('wanted'); _import_job(store)
    if storage == 'missing': run_attempt_ledger._path().unlink()
    else: run_attempt_ledger._path().write_text('{corrupt')
    result = api.report('serial-a')
    expected = 'not_retained' if storage == 'missing' else 'unavailable'
    assert result['facts'][0]['run_binding'] == {'state': expected, 'evidence': None}
    assert result['attempt_history']['storage_status'] == storage


@pytest.mark.parametrize('change', ['status', 'bundle'])
def test_conflicting_delivery_cannot_look_like_exact_clean_run(exact_report, change):
    from farm import device_run_evidence
    store, _, api = exact_report
    job = _attempt('wanted'); _import_job(store)
    if change == 'status':
        job.status = 'failed'
    else:
        job._scenario.execution_bundle_revision = 'b' * 64
        job.compatibility_environment['bundle_revision'] = 'b' * 64
    device_run_evidence.record_completed(job)
    assert api.report('serial-a')['facts'][0]['run_binding'] == {'state': 'conflicting', 'evidence': None}


def test_ambiguous_candidates_do_not_pick_first_or_matching_serial(exact_report, monkeypatch):
    from farm import run_attempt_ledger
    store, _, api = exact_report
    _attempt('wanted'); _import_job(store)
    history = run_attempt_ledger.read()
    other = deepcopy(history['attempts'][0]); other['serial'] = 'other'
    other['execution_bundle_revision'] = 'b' * 64
    history['attempts'].append(other)
    monkeypatch.setattr(run_attempt_ledger, 'read', lambda: history)
    assert api.report('serial-a')['facts'][0]['run_binding'] == {'state': 'ambiguous', 'evidence': None}


def test_known_job_without_saved_bundle_is_explicitly_unversioned(exact_report):
    store, _, api = exact_report
    _attempt('wanted', revision=''); _import_job(store)
    assert api.report('serial-a')['facts'][0]['run_binding'] == {'state': 'unversioned', 'evidence': None}


def test_exact_job_without_environment_does_not_borrow_other_observations(exact_report):
    store, _, api = exact_report
    _attempt('wanted', environment=False); _attempt('other', version='42', at=1796119207)
    _import_job(store)
    binding = api.report('serial-a')['facts'][0]['run_binding']
    assert binding['state'] == 'matched'
    assert binding['evidence']['environment'] == {'state': 'unknown', 'apps': []}


def test_decision_without_job_does_not_read_attempt_history(exact_report, monkeypatch):
    from farm import run_attempt_ledger
    store, _, api = exact_report
    store.add('serial-a', [OutcomeEvent(outcome='deny', decided_at='2026-12-01T10:00:10Z')])
    monkeypatch.setattr(run_attempt_ledger, 'read', lambda: pytest.fail('unnecessary ledger read'))
    result = api.report('serial-a')
    assert result['facts'][0]['run_binding']['state'] == 'not_provided'
    assert result['attempt_history']['storage_status'] == 'not_requested'


def test_duplicate_import_does_not_duplicate_binding_and_default_list_stays_private(exact_report):
    store, _, api = exact_report
    _attempt('wanted'); _import_job(store); _import_job(store)
    assert len(api.report('serial-a')['facts']) == 1
    assert '_job_key' not in store.list('serial-a')[0]


def test_snapshot_from_other_bundle_is_not_presented_as_observed_environment(exact_report):
    from farm import run_attempt_ledger
    store, _, api = exact_report
    _attempt('wanted'); _import_job(store)
    path = run_attempt_ledger._path()
    data = json.loads(path.read_text())
    data['attempts'][0]['record']['compatibility_environment']['bundle_revision'] = 'b' * 64
    path.write_text(json.dumps(data))
    fact = api.report('serial-a')['facts'][0]
    assert fact['run_binding'] == {'state': 'unavailable', 'evidence': None}


def test_unrelated_unindexable_job_id_does_not_break_valid_binding(exact_report):
    from farm import run_attempt_ledger
    store, _, api = exact_report
    _attempt('wanted'); _import_job(store)
    # Legacy ledger accepts arbitrary strings; OutcomeEvent only accepts ASCII IDs.
    record = json.loads(run_attempt_ledger._path().read_text())['attempts'][0]['record']
    record['job_id'] = 'bad\ud800'
    record['compatibility_environment']['job_id'] = record['job_id']
    run_attempt_ledger.record_completed(record)
    assert run_attempt_ledger.read()['storage_status'] == 'available'
    assert api.report('serial-a')['facts'][0]['run_binding']['state'] == 'matched'


def test_import_matches_only_prior_fresh_diagnostic_snapshot(tmp_path):
    diagnostics = HistoryStore(tmp_path / 'diagnostics.sqlite3')
    diagnostics.append('serial-a', {
        'checked_at': '2026-12-01T10:00:00+00:00', 'status': 'partial',
        'signals': [], 'checks': [],
        'summary': {'measured': 5, 'attention': 1, 'unknown': 2},
    })
    diagnostics.append('serial-a', {
        'checked_at': '2026-12-01T12:00:00+00:00', 'status': 'complete',
        'signals': [], 'checks': [],
        'summary': {'measured': 7, 'attention': 0, 'unknown': 0},
    })
    store = OutcomeStore(tmp_path / 'outcomes.sqlite3')
    now = datetime(2026, 12, 1, 13, tzinfo=timezone.utc)
    store.add('serial-a', [OutcomeEvent(outcome='challenge', decided_at='2026-12-01T10:15:00Z', job_id='job-1')], now=now)

    report = correlate(store.list('serial-a'), diagnostics.list('serial-a'), now=now)

    assert report['facts'][0]['diagnostic']['report_id'] == 1
    assert report['facts'][0]['diagnostic']['age_seconds'] == 900
    assert report['facts'][0]['diagnostic']['summary']['attention'] == 1
    assert report['facts'][0]['outcome'] == 'challenge'
    assert report['hypotheses'] == []
    assert report['coverage']['matched'] == 1


def test_future_or_stale_snapshot_is_not_matched(tmp_path):
    diagnostics = HistoryStore(tmp_path / 'diagnostics.sqlite3')
    diagnostics.append('serial-a', {
        'checked_at': '2026-11-29T10:00:00+00:00', 'status': 'partial',
        'signals': [], 'checks': [], 'summary': {'measured': 2, 'attention': 1, 'unknown': 1},
    })
    store = OutcomeStore(tmp_path / 'outcomes.sqlite3')
    now = datetime(2026, 12, 1, 13, tzinfo=timezone.utc)
    store.add('serial-a', [OutcomeEvent(outcome='deny', decided_at='2026-12-01T11:00:00Z')], now=now)
    report = correlate(store.list('serial-a'), diagnostics.list('serial-a'), now=now)
    assert report['facts'][0]['diagnostic'] is None
    assert report['facts'][0]['match_status'] == 'no_fresh_prior_snapshot'
    assert report['coverage']['matched'] == 0


def test_import_deduplicates_and_rejects_unexpected_sensitive_fields(tmp_path):
    store = OutcomeStore(tmp_path / 'outcomes.sqlite3')
    now = datetime(2026, 12, 1, 13, tzinfo=timezone.utc)
    event = OutcomeEvent(outcome='allow', decided_at='2026-12-01T11:00:00Z', job_id='job-1')
    first = store.add('serial-a', [event], now=now)
    second = store.add('serial-a', [event], now=now)
    assert first['inserted'] == 1 and second['inserted'] == 0
    assert len(store.list('serial-a')) == 1
    assert 'serial-a' not in (tmp_path / 'outcomes.sqlite3').read_bytes().decode('latin1')
    assert 'job-1' not in (tmp_path / 'outcomes.sqlite3').read_bytes().decode('latin1')
    with pytest.raises(ValueError):
        OutcomeEvent.model_validate({'outcome': 'allow', 'decided_at': '2026-12-01T11:00:00Z', 'token': 'secret'})
    with pytest.raises(ValueError):
        OutcomeEvent(outcome='deny', decided_at='2026-12-01T11:00:00')
    with pytest.raises(OutcomeError):
        store.add('serial-a', [OutcomeEvent(outcome='deny', decided_at='2026-12-01T13:06:00Z')], now=now)


def test_api_accepts_known_device_and_returns_fact_only_report(monkeypatch, tmp_path):
    from fastapi import HTTPException
    from farm.api import router
    from farm.api import service_outcomes as endpoint
    from farm import device_diagnostics, service_outcomes

    assert str(router.url_path_for('import_decisions', serial='known')) == '/api/devices/known/diagnostics/service-outcomes'
    monkeypatch.setattr(endpoint.registry, 'get', lambda serial: object() if serial == 'known' else None)
    monkeypatch.setattr(service_outcomes, 'outcome_store', lambda: OutcomeStore(tmp_path / 'outcomes.sqlite3'))
    monkeypatch.setattr(device_diagnostics, 'history_store', lambda: HistoryStore(tmp_path / 'diagnostics.sqlite3'))
    with pytest.raises(HTTPException) as error:
        endpoint.import_decisions('unknown', service_outcomes.OutcomeBatch(events=[
            OutcomeEvent(outcome='allow', decided_at='2026-12-01T11:00:00Z')]))
    assert error.value.status_code == 404
    result = endpoint.import_decisions('known', service_outcomes.OutcomeBatch(events=[
        OutcomeEvent(outcome='allow', decided_at='2026-12-01T11:00:00Z')]))
    assert result['inserted'] == 1
    report = endpoint.report('known')
    assert report['facts'][0]['outcome'] == 'allow'
    assert report['hypotheses'] == []
