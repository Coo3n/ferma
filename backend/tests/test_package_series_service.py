"""Actual package/runner/store integration with synthetic completions, no ADB."""
import copy
import asyncio
import importlib
import json
import queue
import sqlite3

import pytest

from farm.devices.runner import Runner
from farm.task_package_store import TaskPackageStore
from test_task_packages import service, payload
from test_task_package_waves import finish


POLICY = {'version': 1, 'same_failure_limit': 3}
PROOF = {'signature': 'b'*24, 'step_index': 0, 'error_kind': 'selector_not_found'}


def accepted_series(svc, runner, count=10):
    preview = svc.preview(payload('phone;text;count\n' + '\n'.join(f'A;row-{i};1' for i in range(count))))
    accepted = svc.accept({'preview_id': preview['preview_id'], 'preview_revision': preview['preview_revision'],
                           'trial_row_id': '1', 'command_id': 'accept', 'failure_pause': POLICY})
    finish(svc, runner, accepted['jobs'][0])
    batch = svc.command(accepted['package_id'], 'start', {'manifest_revision': accepted['manifest_revision'], 'command_id': 'start'})
    return accepted, batch


def paused(tmp_path, monkeypatch):
    svc, runner, sc, module = service(tmp_path, monkeypatch)
    monkeypatch.setattr(module, 'confirmed_failure', lambda *_: dict(PROOF), raising=False)
    accepted, batch = accepted_series(svc, runner)
    for data in batch['jobs'][:3]:
        finish(svc, runner, data, status='failed')
    detail = svc.get(accepted['package_id'])
    group = next(group for group in detail['series'] if group['parked_count'])
    request = {'manifest_revision': detail['manifest_revision'], 'scope': group['scope'],
               'expected_generation': group['generation'], 'command_id': 'continue'}
    return svc, runner, sc, module, accepted, batch, request


def test_actual_package_policy_pause_and_same_id_continue(tmp_path, monkeypatch):
    svc, runner, _, _, accepted, batch, request = paused(tmp_path, monkeypatch)
    pid = accepted['package_id']
    detail = svc.get(pid)
    assert detail['failure_pause'] == POLICY
    assert len([r for r in detail['rows'] if r['status'] == 'parked']) == 6
    ids = [row['id'] for row in batch['jobs'][3:]]
    assert all(runner.get(jid).status == 'parked' for jid in ids)
    assert svc.before_job(runner.get(ids[0])) == 'parked'
    result = svc.series_continue(pid, request)
    assert result['job_ids'] == ids and result['generation'] == 1
    assert len(runner.jobs) == 10
    assert svc.series_continue(pid, request) == result
    assert svc.series_command(pid, 'continue') == {'status': 'accepted', 'response': result}
    assert svc.series_command(pid, 'accept') == {'status': 'not_found'}
    assert all(runner.get(jid).status == 'queued' for jid in ids)
    assert len(svc.store.get(pid)[3]) == 10


def test_restart_hydrates_reservations_without_import_and_restore_after_barrier(tmp_path, monkeypatch):
    svc, _, _, module, accepted, batch, request = paused(tmp_path, monkeypatch)
    pid = accepted['package_id']
    fresh_runner = Runner()
    monkeypatch.setattr(fresh_runner, '_queue_for', lambda serial: fresh_runner._queues.setdefault(serial, queue.Queue()))
    fresh = module.TaskPackages(TaskPackageStore(tmp_path/'packages.sqlite3'), fresh_runner)
    assert len(fresh_runner.jobs) == 6 and not fresh_runner._queues and not fresh.bundles
    monkeypatch.setattr(fresh.bundle_store, 'restore', lambda *_: pytest.fail('GET/Continue imported code'))
    assert fresh.get(pid)['series'] and not fresh.bundles
    result = fresh.series_continue(pid, request)
    assert result['job_ids'] == [j['id'] for j in batch['jobs'][3:]] and not fresh.bundles
    calls = []
    original = svc.bundle_store.restore
    def restore(*args):
        item = next(a for a in fresh.store.get(pid)[3] if a['job_id'] == result['job_ids'][0])
        calls.append((item['phase'], item['status']))
        return original(*args)
    monkeypatch.setattr(fresh.bundle_store, 'restore', restore)
    assert fresh.before_job(fresh_runner.get(result['job_ids'][0])) == 'start'
    assert calls == [('preparing', 'running')]
    assert fresh_runner.get(result['job_ids'][0])._scenario is not None


def test_missing_bundle_preserves_parked_and_known_rejection(tmp_path, monkeypatch):
    svc, _, _, module, accepted, _, request = paused(tmp_path, monkeypatch)
    pid = accepted['package_id']
    svc.bundles.clear()
    svc.bundle_store.remove(pid)
    from farm.package_series import SeriesRejected
    with pytest.raises(SeriesRejected) as exc:
        svc.series_continue(pid, request)
    assert exc.value.command_consumed is False
    assert svc.store.series.receipt(pid, 'continue') is None
    assert len(svc.store.series.inventory()) == 6
    group = next(g for g in svc.get(pid)['series'] if g['parked_count'])
    assert not group['can_continue'] and group['blocked_reason']


def test_restore_exception_is_unknown_without_replaying_or_current_lookup(tmp_path, monkeypatch):
    _, _, _, module, accepted, _, request = paused(tmp_path, monkeypatch)
    runner = Runner()
    monkeypatch.setattr(runner, '_queue_for', lambda serial: runner._queues.setdefault(serial, queue.Queue()))
    svc = module.TaskPackages(TaskPackageStore(tmp_path/'packages.sqlite3'), runner)
    ids = svc.series_continue(accepted['package_id'], request)['job_ids']
    def failed(*_):
        raise RuntimeError('top-level module failed after an unknown effect')
    monkeypatch.setattr(svc.bundle_store, 'restore', failed)
    assert svc.before_job(runner.get(ids[0])) == 'closed'
    saved = next(a for a in svc.store.get(accepted['package_id'])[3] if a['job_id'] == ids[0])
    assert saved['status'] == 'unknown' and runner.get(ids[0]).status == 'unknown'
    assert runner.get(ids[0])._scenario is None


def test_terminal_write_failure_latches_only_own_scope(tmp_path, monkeypatch):
    svc, runner, _, module = service(tmp_path, monkeypatch)
    accepted, batch = accepted_series(svc, runner)
    first, following = [runner.get(j['id']) for j in batch['jobs'][:2]]
    svc.before_job(first); svc.before_scenario(first)
    first.status = 'failed'; first.finished_at = 1
    def fail(*_args, **_kwargs):
        raise sqlite3.OperationalError('simulated unavailable store')
    monkeypatch.setattr(svc.store.series, 'finish_attempt', fail)
    with pytest.raises(sqlite3.OperationalError):
        svc.job_done(first)
    assert svc.before_job(following) == 'parked'
    group = next(g for g in svc.get(accepted['package_id'])['series'] if g['scope']['batch'] == first.batch)
    assert not group['can_continue'] and group['reason'] == 'storage_error'


def test_cancel_after_restart_needs_no_live_worker(tmp_path, monkeypatch):
    _, _, _, module, accepted, _, _ = paused(tmp_path, monkeypatch)
    runner = Runner()
    svc = module.TaskPackages(TaskPackageStore(tmp_path/'packages.sqlite3'), runner)
    assert len(runner.jobs) == 6
    svc.command(accepted['package_id'], 'cancel', {'manifest_revision': accepted['manifest_revision'], 'command_id': 'cancel'})
    assert not svc.store.series.inventory()
    assert all(job.status == 'cancelled' for job in runner.jobs.values())
    assert not runner._queues


def test_policy_is_explicit_and_validated_before_accept(tmp_path, monkeypatch):
    svc, runner, _, module = service(tmp_path, monkeypatch)
    preview = svc.preview(payload('phone;text;count\nA;one;1'))
    request = {'preview_id': preview['preview_id'], 'preview_revision': preview['preview_revision'],
               'trial_row_id': '1', 'command_id': 'bad', 'failure_pause': {'version': True, 'same_failure_limit': 3}}
    with pytest.raises(module.PackageError):
        svc.accept(request)
    assert not runner.jobs and svc.store.package_count() == 0


def test_continue_checks_durable_bundle_even_with_live_frozen(tmp_path, monkeypatch):
    svc, _, _, _, accepted, _, request = paused(tmp_path, monkeypatch)
    pid = accepted['package_id']
    assert pid in svc.bundles
    svc.bundle_store.remove(pid)
    from farm.package_series import SeriesRejected
    with pytest.raises(SeriesRejected):
        svc.series_continue(pid, request)
    assert not svc.store.series.receipt(pid, 'continue')


def test_partial_publication_keeps_all_reserved_and_receipt_recovery(tmp_path, monkeypatch):
    svc, runner, _, _, accepted, _, request = paused(tmp_path, monkeypatch)
    pid = accepted['package_id']
    original = runner._queues['A'].put
    calls = []
    def broken(job_id):
        calls.append(job_id)
        if len(calls) == 2:
            raise OSError('synthetic queue delivery failure')
        original(job_id)
    monkeypatch.setattr(runner._queues['A'], 'put', broken)
    with pytest.raises(OSError):
        svc.series_continue(pid, request)
    receipt = svc.series_command(pid, 'continue')
    assert receipt['status'] == 'accepted'
    assert len(svc.store.series.inventory()) == 6
    assert all(runner.get(jid).status == 'parked' for jid in receipt['response']['job_ids'])
    assert svc.series_continue(pid, request) == receipt['response']
    assert len(calls) == 2  # Accepted retry is receipt-only, even after failed publication.


def test_cancel_one_parked_job_commits_before_memory_mutation(tmp_path, monkeypatch):
    svc, runner, _, _, _, batch, _ = paused(tmp_path, monkeypatch)
    job = runner.get(batch['jobs'][3]['id'])
    original = svc.store.series.finish_attempt
    def failed(*_, **__):
        raise sqlite3.OperationalError('unavailable')
    monkeypatch.setattr(svc.store.series, 'finish_attempt', failed)
    with pytest.raises(sqlite3.OperationalError):
        runner.cancel(job.id)
    assert job.status == 'parked' and not job._cancel.is_set()
    monkeypatch.setattr(svc.store.series, 'finish_attempt', original)
    runner.cancel(job.id)
    assert job.status == 'cancelled'
    assert all(entry['attempt']['job_id'] != job.id for entry in svc.store.series.inventory())


def asgi(app, method, path, body=None):
    messages = []
    async def run():
        async def receive():
            return {'type': 'http.request', 'body': json.dumps(body).encode() if body is not None else b'', 'more_body': False}
        async def send(message):
            messages.append(message)
        await app({'type':'http','http_version':'1.1','method':method,'scheme':'http',
                   'path':path,'raw_path':path.encode(),'query_string':b'', 'headers':[(b'content-type',b'application/json')],
                   'client':('127.0.0.1',1),'server':('test',80)}, receive, send)
    asyncio.run(run())
    status = next(m['status'] for m in messages if m['type'] == 'http.response.start')
    raw = b''.join(m.get('body', b'') for m in messages if m['type'] == 'http.response.body')
    return status, json.loads(raw)


def test_api_known_rejection_vs_unknown_storage_and_read_only_receipt(tmp_path, monkeypatch):
    from fastapi import FastAPI
    api = importlib.import_module('farm.api.task_packages')
    svc, _, _, _, accepted, _, request = paused(tmp_path, monkeypatch)
    monkeypatch.setattr(api, 'get_service', lambda: svc)
    app = FastAPI(); app.include_router(api.router)
    base = '/api/task-packages/' + accepted['package_id']
    status, rejected = asgi(app, 'POST', base+'/series-continue', dict(request, expected_generation=0))
    assert status == 409 and rejected['command_consumed'] is False
    original = svc.store.series.continue_scope
    def failed(*_, **__):
        raise sqlite3.OperationalError('simulated unavailable commit')
    monkeypatch.setattr(svc.store.series, 'continue_scope', failed)
    status, unknown = asgi(app, 'POST', base+'/series-continue', request)
    assert status == 503 and unknown.get('command_consumed') is not False
    monkeypatch.setattr(svc.store.series, 'continue_scope', original)
    status, result = asgi(app, 'POST', base+'/series-continue', request)
    assert status == 200 and result['generation'] == 1 and len(result['job_ids']) == 6
    assert set(result) == {'package_id','manifest_revision','scope','generation','job_ids'}
    assert asgi(app, 'GET', base+'/series-commands/continue') == (200, {'status':'accepted','response':result})
    assert asgi(app, 'GET', base+'/series-commands/accept') == (200, {'status':'not_found'})


def test_terminal_storage_read_failure_also_latches_scope(tmp_path, monkeypatch):
    svc, runner, _, _ = service(tmp_path, monkeypatch)
    _, batch = accepted_series(svc, runner)
    first, following = [runner.get(j['id']) for j in batch['jobs'][:2]]
    svc.before_job(first); svc.before_scenario(first)
    first.status = 'failed'; first.finished_at = 1
    original = svc.store.get
    def failed(*_):
        raise sqlite3.OperationalError('read unavailable before terminal transaction')
    monkeypatch.setattr(svc.store, 'get', failed)
    with pytest.raises(sqlite3.OperationalError):
        svc.job_done(first)
    monkeypatch.setattr(svc.store, 'get', original)
    assert following.status == 'parked'
    assert svc.before_job(following) == 'parked'


def test_opt_in_new_wave_after_restart_is_data_only_until_attempt_barrier(tmp_path, monkeypatch):
    svc, runner, _, module = service(tmp_path, monkeypatch)
    preview = svc.preview(payload('phone;text;count\nA;trial;1\nA;next;1'))
    accepted = svc.accept({'preview_id':preview['preview_id'], 'preview_revision':preview['preview_revision'],
                           'trial_row_id':'1', 'command_id':'accept', 'failure_pause':POLICY})
    finish(svc, runner, accepted['jobs'][0])
    fresh_runner = Runner()
    monkeypatch.setattr(fresh_runner, '_queue_for', lambda serial: fresh_runner._queues.setdefault(serial, queue.Queue()))
    fresh = module.TaskPackages(TaskPackageStore(tmp_path/'packages.sqlite3'), fresh_runner)
    monkeypatch.setattr(fresh.bundle_store, 'restore', lambda *_: pytest.fail('new wave imported before claim/barrier'))
    result = fresh.command(accepted['package_id'], 'start', {'manifest_revision':accepted['manifest_revision'], 'command_id':'start'})
    assert len(result['jobs']) == 1 and not fresh.bundles
    assert fresh_runner.get(result['jobs'][0]['id'])._scenario is None
    assert fresh.store.get(accepted['package_id'])[3][-1]['phase'] == 'queued'


def test_committed_cancel_before_ram_projection_does_not_leave_queued_reservations(tmp_path, monkeypatch):
    svc, runner, _, module = service(tmp_path, monkeypatch)
    accepted, batch = accepted_series(svc, runner, count=4)
    pid = accepted['package_id']
    manifest, revision, _, _ = svc.store.get(pid)
    svc.store.claim(manifest, revision, [], 'cancel', 'cancel', {'package_id':pid}, cancel=True)
    assert all(runner.get(j['id']).status == 'queued' for j in batch['jobs'])
    rr = importlib.import_module('farm.devices.runner')
    monkeypatch.setattr(rr, '_execute', lambda *_: pytest.fail('cancelled job executed'))
    runner.WORKER_IDLE = 0.001
    runner._worker('A', runner._queues['A'])
    assert all(runner.get(j['id']).status == 'cancelled' for j in batch['jobs'])
    assert runner._queues['A'].empty()
