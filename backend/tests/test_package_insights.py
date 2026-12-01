"""Measured package outcomes survive restarts without implying external success."""
import copy
import asyncio
import csv
import importlib
import io
from types import SimpleNamespace

import pytest
from fastapi import FastAPI

from test_task_packages import service, payload, accept


def insights():
    return importlib.import_module('farm.package_insights')


def attempt(status='passed', clean=True, measurement=None):
    result = {'status': status, 'clean_trial': clean}
    if measurement is not None:
        result['measurement'] = measurement
    return result


def measured(seconds=12.5, actions=0):
    return {'version': 1, 'duration_seconds': seconds, 'operator_actions_count': actions}


def test_summary_separates_clean_retries_attention_and_unknown_coverage():
    rows = [
        {'status': 'passed', 'attempts': [attempt(measurement=measured())]},
        {'status': 'passed', 'attempts': [attempt('failed', False), attempt(measurement=measured(2, 0))]},
        {'status': 'passed', 'attempts': [attempt(clean=False, measurement=measured(5, 2))]},
        {'status': 'pending', 'attempts': []},
        {'status': 'running', 'attempts': [attempt('running', False)]},
        {'status': 'held', 'attempts': [attempt('held', False)]},
        {'status': 'unknown', 'attempts': [attempt('unknown', False)]},
        {'status': 'cancelled', 'attempts': []},
    ]
    before = copy.deepcopy(rows)
    assert insights().execution_summary(rows) == {
        'version': 1, 'total_rows': 8, 'attempted_rows': 6, 'clean_rows': 2,
        'first_pass_clean_rows': 1, 'attention_rows': 4, 'pending_rows': 1,
        'active_rows': 1, 'unknown_rows': 1, 'total_attempts': 7, 'retry_attempts': 1,
        'timing': {'known_attempts': 3, 'total_attempts': 7, 'seconds': 19.5},
        'assistance': {'known_attempts': 3, 'total_attempts': 7, 'actions': 2},
    }
    assert rows == before


@pytest.mark.parametrize('bad', [None, {}, {'version': 2}, measured(float('nan'), -1),
                               measured(float('inf'), True), measured(-1, 0.5),
                               measured(True, '0')])
def test_missing_or_malformed_measurements_are_unknown_not_zero(bad):
    result = insights().execution_summary([{'status': 'passed', 'attempts': [attempt(measurement=bad)]}])
    assert result['timing'] == {'known_attempts': 0, 'total_attempts': 1, 'seconds': None}
    assert result['assistance'] == {'known_attempts': 0, 'total_attempts': 1, 'actions': None}


@pytest.mark.parametrize('start,end,seconds', [(0, 0, 0), (100, 103.5, 3.5),
    (None, 100, None), (100, None, None), (5, 4, None), (-1, 2, None),
    (True, 2, None), (float('nan'), 2, None), (1, float('inf'), None),
    ('1', 2, None)])
def test_capture_validates_actual_timestamps_instead_of_job_duration(start, end, seconds):
    job = SimpleNamespace(started_at=start, finished_at=end, duration=999, operator_actions=[])
    assert insights().capture_measurement(job) == measured(seconds, 0)
    assert insights().capture_measurement(SimpleNamespace()) == measured(None, None)


def test_coverage_is_independent_and_invalid_version_or_overflow_is_not_zero():
    rows = [{'status': 'failed', 'attempts': [
        attempt('failed', False, measured(None, 0)),
        attempt('failed', False, measured(7, None)),
        attempt('failed', False, {'version': True, 'duration_seconds': 100, 'operator_actions_count': 9}),
    ]}]
    result = insights().execution_summary(rows)
    assert result['timing'] == {'known_attempts': 1, 'total_attempts': 3, 'seconds': 7}
    assert result['assistance'] == {'known_attempts': 1, 'total_attempts': 3, 'actions': 0}
    rows[0]['attempts'] = [attempt(measurement=measured(1e308)), attempt(measurement=measured(1e308))]
    assert insights().execution_summary(rows)['timing']['seconds'] is None


def test_nonterminal_callback_does_not_finalize_or_capture_measurements(tmp_path, monkeypatch):
    svc, runner, _, _ = service(tmp_path, monkeypatch)
    accepted = accept(svc, svc.preview(payload('phone;text;count\nA;one;1')))
    job = runner.get(accepted['jobs'][0]['id'])
    svc.before_job(job)
    job.status = 'running'; job.started_at = 100
    before = svc.store.get(accepted['package_id'])
    svc.job_done(job)
    assert svc.store.get(accepted['package_id']) == before


def test_terminal_measurements_are_immutable_durable_and_do_not_change_launch_gates(tmp_path, monkeypatch):
    svc, runner, _, module = service(tmp_path, monkeypatch)
    accepted = accept(svc, svc.preview(payload('phone;text;count\nA;private-text;1\nB;two;2')))
    pid = accepted['package_id']
    job = runner.get(accepted['jobs'][0]['id'])
    assert svc.get(pid)['execution_summary']['timing']['seconds'] is None
    svc.before_job(job); svc.before_scenario(job)
    job.status = 'passed'; job.started_at = 100; job.finished_at = 112.5
    svc.job_done(job)
    detail = svc.get(pid)
    assert detail['can_start'] is True
    assert detail['rows'][0]['attempts'][0]['measurement'] == measured()
    assert detail['execution_summary']['first_pass_clean_rows'] == 1
    job.finished_at = 1000; job.operator_actions.append({'secret': 'never exported'})
    svc.job_done(job)
    assert svc.get(pid)['execution_summary'] == detail['execution_summary']
    from farm.devices.runner import Runner
    from farm.task_package_store import TaskPackageStore
    fresh_runner = Runner()
    recovered = module.TaskPackages(TaskPackageStore(tmp_path / 'packages.sqlite3'), fresh_runner)
    assert recovered.get(pid)['execution_summary'] == detail['execution_summary']
    assert recovered.get(pid)['can_start'] is True
    assert fresh_runner.jobs == {}


def test_assisted_execution_has_measured_actions_but_is_not_clean(tmp_path, monkeypatch):
    svc, runner, _, _ = service(tmp_path, monkeypatch)
    accepted = accept(svc, svc.preview(payload('phone;text;count\nA;one;1\nB;two;2')))
    job = runner.get(accepted['jobs'][0]['id'])
    svc.before_job(job); svc.before_scenario(job)
    job.status = 'passed'; job.started_at = 10; job.finished_at = 15
    job.operator_actions = [{'decision': 'retry', 'text': 'secret'}]
    svc.job_done(job)
    detail = svc.get(accepted['package_id'])
    assert not detail['can_start']
    assert detail['execution_summary']['clean_rows'] == 0
    assert detail['execution_summary']['attention_rows'] == 1
    assert detail['execution_summary']['assistance']['actions'] == 1


def test_live_hold_resume_and_cancel_project_into_summary_and_csv_without_writes(tmp_path, monkeypatch):
    svc, runner, _, module = service(tmp_path, monkeypatch)
    accepted = accept(svc, svc.preview(payload('phone;text;count\nA;one;1\nB;two;2')))
    pid = accepted['package_id']
    job = runner.get(accepted['jobs'][0]['id'])
    svc.before_job(job); svc.before_scenario(job)
    durable = svc.store.get(pid)
    job.status = 'held'
    detail = svc.get(pid)
    assert detail['rows'][0]['status'] == detail['trial_status'] == 'held'
    assert detail['execution_summary']['attention_rows'] == 1
    assert detail['execution_summary']['active_rows'] == 0
    assert not detail['can_start'] and not detail['can_retry']
    records = list(csv.DictReader(io.StringIO(insights().results_csv(detail).lstrip('\ufeff'))))
    assert records[0]['status'] == 'held' and records[0]['execution_seconds'] == ''
    assert svc.store.get(pid) == durable
    job.status = 'running'
    resumed = svc.get(pid)
    assert resumed['rows'][0]['status'] == 'running'
    assert resumed['execution_summary']['attention_rows'] == 0
    assert resumed['execution_summary']['active_rows'] == 1
    assert svc.store.get(pid) == durable
    runner.cancel(job.id)
    cancelling = svc.get(pid)
    assert cancelling['rows'][0]['status'] == 'cancelling'
    assert cancelling['execution_summary']['active_rows'] == 1
    assert svc.store.get(pid) == durable
    job.status = 'cancelled'; job.started_at = 100; job.finished_at = 110
    svc.job_done(job)
    done = svc.get(pid)
    assert done['rows'][0]['status'] == 'cancelled'
    assert done['execution_summary']['attention_rows'] == 1
    assert done['execution_summary']['timing']['seconds'] == 10
    assert not done['can_start'] and not done['can_retry']


def test_live_held_becomes_unknown_after_restart_without_fabricated_measurement(tmp_path, monkeypatch):
    svc, runner, _, module = service(tmp_path, monkeypatch)
    accepted = accept(svc, svc.preview(payload('phone;text;count\nA;one;1\nB;two;2')))
    pid = accepted['package_id']
    job = runner.get(accepted['jobs'][0]['id'])
    svc.before_job(job); svc.before_scenario(job)
    job.status = 'held'
    assert svc.get(pid)['rows'][0]['status'] == 'held'
    from farm.devices.runner import Runner
    from farm.task_package_store import TaskPackageStore
    fresh_runner = Runner()
    recovered = module.TaskPackages(TaskPackageStore(tmp_path / 'packages.sqlite3'), fresh_runner)
    detail = recovered.get(pid)
    assert detail['rows'][0]['status'] == 'unknown'
    assert detail['execution_summary']['unknown_rows'] == 1
    assert detail['execution_summary']['attention_rows'] == 1
    assert detail['execution_summary']['timing']['seconds'] is None
    assert not detail['can_start'] and not detail['can_retry'] and not fresh_runner.jobs


@pytest.mark.parametrize('attribute,value', [('id', 'other-job'), ('task_package_id', 'other-package'),
    ('task_row_id', '2'), ('task_attempt', 99)])
def test_unrelated_or_stale_live_job_cannot_project_over_latest_attempt(attribute, value, tmp_path, monkeypatch):
    svc, runner, _, _ = service(tmp_path, monkeypatch)
    accepted = accept(svc, svc.preview(payload('phone;text;count\nA;one;1\nB;two;2')))
    job = runner.get(accepted['jobs'][0]['id'])
    svc.before_job(job); svc.before_scenario(job)
    job.status = 'held'
    setattr(job, attribute, value)
    detail = svc.get(accepted['package_id'])
    assert detail['rows'][0]['status'] == 'running'
    assert detail['execution_summary']['attention_rows'] == 0
    assert detail['execution_summary']['active_rows'] == 1


@pytest.mark.parametrize('terminal_status', ['passed', 'failed', 'cancelled', 'unknown'])
def test_live_hold_cannot_override_finalized_attempt(terminal_status, tmp_path, monkeypatch):
    svc, runner, _, _ = service(tmp_path, monkeypatch)
    accepted = accept(svc, svc.preview(payload('phone;text;count\nA;one;1\nB;two;2')))
    job = runner.get(accepted['jobs'][0]['id'])
    svc.before_job(job); svc.before_scenario(job)
    job.status = terminal_status; job.started_at = 100; job.finished_at = 110
    svc.job_done(job)
    before = svc.get(accepted['package_id'])
    job.status = 'held'
    after = svc.get(accepted['package_id'])
    # A live attempt blocks manual reconciliation even when its persisted
    # outcome is unknown. This capability may change; terminal evidence may not.
    if terminal_status == 'unknown':
        assert before['rows'][0]['can_reconcile'] is True
        assert after['rows'][0]['can_reconcile'] is False
        before['rows'][0]['can_reconcile'] = False
    assert after == before


def test_export_whitelists_columns_and_guards_spreadsheet_formulas():
    dangerous = ['=1+1', ' +SUM(1)', '\t-1', '\r@SUM(1)', '\x00=1', '\n=1']
    detail = {'package_id': 'pkg', 'manifest_revision': 'rev', 'params': 'secret-global',
              'rows': [{'row_id': str(n), 'line': n + 2, 'serial': value, 'status': 'passed',
                        'account_id': 'secret-account', 'params_preview': {'text': 'secret-param'},
                        'error': 'secret-error', 'attempts': [dict(attempt(measurement=measured(0, 0)),
                            job_id='job', lines=['secret-log'], file_delivery=['secret-file'])]}
                       for n, value in enumerate(dangerous)]}
    raw = insights().results_csv(detail)
    assert raw.startswith('\ufeff')
    records = list(csv.DictReader(io.StringIO(raw.lstrip('\ufeff'))))
    assert list(records[0]) == ['package_id', 'manifest_revision', 'row', 'line', 'serial',
        'status', 'attempts', 'clean', 'first_pass_clean', 'latest_job_id', 'measured_attempts',
        'execution_seconds', 'known_assistance_attempts', 'operator_actions',
        'execution_evidence', 'review_state', 'reviewed_at', 'files_expected', 'files_verified',
        'files_failed', 'files_unknown', 'file_delivery_state']
    assert all(row['serial'].startswith("'") for row in records)
    assert all(row['clean'] == row['first_pass_clean'] == 'true' for row in records)
    assert records[0]['execution_seconds'] == '0'
    assert records[0]['operator_actions'] == '0'
    assert 'secret-' not in raw
    detail['rows'][0]['attempts'] = [attempt()]
    legacy = list(csv.DictReader(io.StringIO(insights().results_csv(detail).lstrip('\ufeff'))))[0]
    assert legacy['execution_seconds'] == legacy['operator_actions'] == ''


def test_csv_route_is_read_only_attachment_and_unknown_package_returns_404(tmp_path, monkeypatch):
    svc, runner, _, _ = service(tmp_path, monkeypatch)
    accepted = accept(svc, svc.preview(payload('phone;text;count\nA;secret-param;1\nB;two;2')))
    api = importlib.import_module('farm.api.task_packages')
    monkeypatch.setattr(api, 'get_service', lambda: svc)
    app = FastAPI(); app.include_router(api.router)
    def get(path):
        async def invoke():
            messages = []
            async def receive(): return {'type': 'http.request', 'body': b'', 'more_body': False}
            async def send(message): messages.append(message)
            await app({'type': 'http', 'asgi': {'version': '3.0'}, 'http_version': '1.1',
                       'method': 'GET', 'scheme': 'http', 'path': path, 'raw_path': path.encode(),
                       'query_string': b'', 'root_path': '', 'headers': [],
                       'client': ('test', 1), 'server': ('test', 80)}, receive, send)
            body = b''.join(m.get('body', b'') for m in messages)
            return SimpleNamespace(status_code=messages[0]['status'], content=body,
                text=body.decode(), headers={k.decode(): v.decode() for k, v in messages[0]['headers']})
        return asyncio.run(invoke())
    pid = accepted['package_id']
    before = svc.store.get(pid)
    response = get(f'/api/task-packages/{pid}/results.csv')
    assert response.status_code == 200
    assert response.content.startswith(b'\xef\xbb\xbf')
    assert response.headers['content-type'].startswith('text/csv')
    assert response.headers['content-disposition'] == f'attachment; filename="package-{pid}-results.csv"'
    assert 'secret-param' not in response.text
    assert svc.store.get(pid) == before
    assert svc.store.command_count(pid) == 1 and len(runner.jobs) == 1
    assert get('/api/task-packages/missing/results.csv').status_code == 404
