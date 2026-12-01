"""A human-checked interrupted row is excluded, never replayed or counted clean."""
import pytest
from test_task_packages import service, payload
from test_task_package_restart import reopen
from test_task_package_waves import finish


def interrupted(tmp_path, monkeypatch):
    svc, runner, _, module = service(tmp_path, monkeypatch)
    preview = svc.preview(payload('phone;text;count\nA;one;1\nA;two;1\nB;three;1'))
    accepted = svc.accept({'preview_id':preview['preview_id'], 'preview_revision':preview['preview_revision'],
        'trial_row_id':'1','command_id':'accept','rollout_mode':'waves','wave_size':1})
    svc, runner = reopen(tmp_path, module, monkeypatch)
    request = {'manifest_revision':accepted['manifest_revision'], 'command_id':'review',
        'row_id':'1','job_id':accepted['jobs'][0]['id'],'confirmed_complete':True,
        'evidence':'Проверил публикацию в аккаунте: запись 123 существует.'}
    return svc, runner, module, accepted['package_id'], request


def test_review_survives_restart_and_only_remaining_rows_run(tmp_path, monkeypatch):
    svc, runner, module, pid, request = interrupted(tmp_path, monkeypatch)
    assert not svc.get(pid)['can_start']
    receipt = svc.reconcile(pid, request)
    assert receipt['jobs'] == [] and not runner.jobs
    svc, runner = reopen(tmp_path, module, monkeypatch)
    assert svc.reconcile(pid, request) == receipt
    detail = svc.get(pid)
    row = detail['rows'][0]
    assert row['status'] == 'unknown' and not row['retry_eligible']
    assert row['resolution']['evidence'] == request['evidence']
    assert row['attempts'][0]['clean_trial'] is False
    assert detail['execution_summary']['clean_rows'] == 0
    assert detail['continuation_basis'] == 'operator_review' and detail['can_start']
    wave = svc.command(pid, 'start', {'manifest_revision':request['manifest_revision'], 'command_id':'start', 'wave_index':1})
    assert [job['task_row_id'] for job in wave['jobs']] == ['2']
    finish(svc, runner, wave['jobs'][0])
    rest = svc.command(pid, 'start', {'manifest_revision':request['manifest_revision'], 'command_id':'rest', 'wave_index':2})
    assert [job['task_row_id'] for job in rest['jobs']] == ['3']
    finish(svc, runner, rest['jobs'][0])
    assert svc.get(pid)['snapshot_state'] == 'completed'
    assert len(svc.get(pid)['rows'][0]['attempts']) == 1
    with pytest.raises(module.PackageError):
        svc.command(pid, 'retry-failed', {'manifest_revision':request['manifest_revision'], 'command_id':'retry','row_ids':['1']})


@pytest.mark.parametrize('change', [dict(confirmed_complete=False),dict(evidence=''),dict(evidence='x'*2001),dict(job_id='stale'),dict(row_id='2'),dict(manifest_revision='stale')])
def test_review_requires_exact_attempt_and_explicit_evidence(tmp_path, monkeypatch, change):
    svc, runner, module, pid, request = interrupted(tmp_path, monkeypatch)
    with pytest.raises(module.PackageError): svc.reconcile(pid, request | change)
    assert not svc.get(pid)['can_start'] and not runner.jobs


def test_review_is_atomic_and_cannot_overwrite_or_resolve_live_attempt(tmp_path, monkeypatch):
    svc, runner, module, pid, request = interrupted(tmp_path, monkeypatch)
    svc.store.update_attempt(request['job_id'], lambda a:a.update(status='running'))
    with pytest.raises(module.PackageError): svc.reconcile(pid, request)
    svc.store.update_attempt(request['job_id'], lambda a:a.update(status='unknown'))
    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(2) as pool:
        receipts = list(pool.map(lambda _:svc.reconcile(pid, request), range(2)))
    assert receipts[0] == receipts[1]
    with pytest.raises(module.PackageError): svc.reconcile(pid, request | {'command_id':'replacement'})
    with pytest.raises(module.PackageError): svc.reconcile(pid, request | {'evidence':'Другое подтверждение'})
    assert svc.store.command_count(pid) == 2 and not runner.jobs


def test_failed_durable_review_does_not_open_continuation(tmp_path, monkeypatch):
    svc, runner, _, pid, request = interrupted(tmp_path, monkeypatch)
    def fail(*args, **kwargs): raise OSError('disk full')
    monkeypatch.setattr(svc.store, 'reconcile', fail)
    with pytest.raises(OSError): svc.reconcile(pid, request)
    assert not svc.get(pid)['can_start'] and not runner.jobs


def test_store_transaction_rejects_competing_review_without_overwriting(tmp_path, monkeypatch):
    svc, _, module, pid, request = interrupted(tmp_path, monkeypatch)
    from farm.task_package_store import TaskPackageStore
    other = TaskPackageStore(tmp_path / 'packages.sqlite3')
    from concurrent.futures import ThreadPoolExecutor
    def record(index):
        store = svc.store if index == 0 else other
        try:
            return store.reconcile(pid, request['manifest_revision'], '1', request['job_id'],
                {'kind':'operator_confirmed_complete','evidence':str(index)}, f'compete{index}',str(index),{'winner':index})
        except ValueError:
            return None
    with ThreadPoolExecutor(2) as pool:
        results = list(pool.map(record, (0, 1)))
    assert sum(result is not None for result in results) == 1
    winner = next(result['winner'] for result in results if result is not None)
    assert svc.get(pid)['rows'][0]['resolution']['evidence'] == str(winner)
    assert svc.store.command_count(pid) == 2


def test_live_unknown_projection_cannot_be_reviewed(tmp_path, monkeypatch):
    svc, runner, _, module = service(tmp_path, monkeypatch)
    from test_task_packages import accept
    accepted = accept(svc, svc.preview(payload('phone;text;count\nA;one;1\nB;two;1')))
    pid=accepted['package_id']; job=accepted['jobs'][0]['id']
    svc.store.update_attempt(job, lambda a:a.update(status='unknown'))
    assert not svc.get(pid)['rows'][0]['can_reconcile']
    with pytest.raises(module.PackageError):
        svc.reconcile(pid, {'manifest_revision':accepted['manifest_revision'],'command_id':'review',
            'row_id':'1','job_id':job,'confirmed_complete':True,'evidence':'Результат проверен вручную'})
    assert not svc.get(pid)['can_start']


def test_concurrent_service_receipt_wins_over_stale_precheck(tmp_path, monkeypatch):
    svc, runner, module, pid, request = interrupted(tmp_path, monkeypatch)
    from farm.task_package_store import TaskPackageStore
    other = module.TaskPackages(TaskPackageStore(tmp_path / 'packages.sqlite3'), runner)
    original = other.store.get
    recorded = []
    def race(package_id):
        if not recorded:
            recorded.append(svc.reconcile(pid, request))
        return original(package_id)
    monkeypatch.setattr(other.store, 'get', race)
    assert other.reconcile(pid, request) == recorded[0]
    assert svc.store.command_count(pid) == 2
