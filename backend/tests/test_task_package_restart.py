"""Durable exact package snapshots and manual continuation, without device I/O."""
from pathlib import Path
import queue
from types import SimpleNamespace

import pytest
from farm import accounts, scenarios
from farm.devices.runner import Runner
from farm.task_package_store import TaskPackageStore, encoded
from test_task_packages import service, payload, accept
from test_task_package_waves import finish


def reopen(tmp_path, module, monkeypatch):
    runner = Runner()
    monkeypatch.setattr(runner, '_queue_for', lambda serial: runner._queues.setdefault(serial, queue.Queue()))
    return module.TaskPackages(TaskPackageStore(tmp_path / 'packages.sqlite3'), runner), runner


def ready(svc, runner):
    preview = svc.preview(payload('phone;text;count\nA;one;1\nB;two;2'))
    accepted = accept(svc, preview)
    finish(svc, runner, accepted['jobs'][0])
    return accepted


def test_fresh_service_runs_only_untouched_rows_from_exact_archive(tmp_path, monkeypatch):
    svc, runner, sc, module = service(tmp_path, monkeypatch)
    source = Path(sc.path)
    marker = tmp_path / 'imports'
    source.write_text(source.read_text() + f'\nfrom pathlib import Path\nPath({str(marker)!r}).write_text("imported")\n' +
                      'def run(ctx):\n    import helper\n    ctx.log(helper.VALUE + Path(__file__).with_name("resource.txt").read_text())\n    ctx.run("child")\n')
    source.with_name('helper.py').write_text('VALUE="accepted helper "\n')
    source.with_name('resource.txt').write_text('accepted resource')
    source.with_name('child.py').write_text('def run(ctx):\n    ctx.log("accepted child")\n')
    sc = scenarios._load_file(source)
    monkeypatch.setattr(scenarios, 'get', lambda key: sc)
    accepted = ready(svc, runner)
    pid = accepted['package_id']
    original_revision = runner.get(accepted['jobs'][0]['id'])._scenario.execution_bundle_revision
    marker.unlink()
    for path in source.parent.iterdir():
        if path.is_file(): path.unlink()  # No live source survives the restart.
    recovered, fresh_runner = reopen(tmp_path, module, monkeypatch)
    detail = recovered.get(pid)
    assert detail['snapshot_state'] == 'restorable' and detail['snapshot_available']
    assert detail['can_start'] and not recovered.bundles and not fresh_runner.jobs
    recovered.list()
    assert not marker.exists()  # Reading history must not import accepted code.
    request = {'manifest_revision':accepted['manifest_revision'], 'command_id':'rest'}
    result = recovered.command(pid, 'start', request)
    assert len(result['jobs']) == 1 and result['jobs'][0]['task_row_id'] == '2'
    job = fresh_runner.get(result['jobs'][0]['id'])
    assert job._scenario.execution_bundle_revision == original_revision
    logs = []
    ctx = SimpleNamespace(log=logs.append)
    ctx.run = lambda key: job._scenario.execution_scenarios.get(key).module.run(ctx)
    job._scenario.module.run(ctx)
    assert logs == ['accepted helper accepted resource', 'accepted child']
    assert marker.exists()
    again, again_runner = reopen(tmp_path, module, monkeypatch)
    marker.unlink()
    assert again.command(pid, 'start', request) == result
    assert not again_runner.jobs and not again.bundles and not marker.exists()
    assert [r['status'] for r in again.get(pid)['rows']] == ['passed', 'unknown']


def test_restart_does_not_weaken_wave_gate_or_replay_unknown(tmp_path, monkeypatch):
    svc, runner, _, module = service(tmp_path, monkeypatch)
    p = svc.preview(payload('phone;text;count\nA;one;1\nA;two;1\nB;three;1'))
    accepted = svc.accept({'preview_id':p['preview_id'], 'preview_revision':p['preview_revision'],
                           'trial_row_id':'1', 'command_id':'accept', 'rollout_mode':'waves', 'wave_size':1})
    finish(svc, runner, accepted['jobs'][0])
    pid = accepted['package_id']
    recovered, fresh_runner = reopen(tmp_path, module, monkeypatch)
    wave = recovered.command(pid, 'start', {'manifest_revision':accepted['manifest_revision'], 'command_id':'wave', 'wave_index':1})
    assert [j['task_row_id'] for j in wave['jobs']] == ['2']
    restarted, empty_runner = reopen(tmp_path, module, monkeypatch)
    detail = restarted.get(pid)
    assert detail['snapshot_available'] and not detail['can_start'] and not detail['can_retry']
    assert detail['rows'][1]['status'] == 'unknown'
    with pytest.raises(module.PackageError):
        restarted.command(pid, 'start', {'manifest_revision':accepted['manifest_revision'], 'command_id':'next', 'wave_index':2})
    assert not empty_runner.jobs and not restarted.bundles


def test_restart_rechecks_binding_before_new_claim(tmp_path, monkeypatch):
    svc, runner, _, module = service(tmp_path, monkeypatch)
    accepted = ready(svc, runner)
    recovered, fresh_runner = reopen(tmp_path, module, monkeypatch)
    assert recovered.get(accepted['package_id'])['can_start']
    monkeypatch.setattr(accounts, '_items', [{'id':'new', 'serial':'B', 'platform':'vk', 'status':'active'}])
    with pytest.raises(module.PackageError):
        recovered.command(accepted['package_id'], 'start', {'manifest_revision':accepted['manifest_revision'], 'command_id':'rest'})
    assert not fresh_runner.jobs and recovered.get(accepted['package_id'])['rows'][1]['status'] == 'pending'


def test_restart_rechecks_attached_file_before_new_claim(tmp_path, monkeypatch):
    svc, runner, _, module = service(tmp_path, monkeypatch)
    upload = svc.assets.begin('media.txt'); upload.write(b'accepted'); meta = upload.finish()
    p = svc.preview({'scenario':'sample', 'csv':'phone;file\nA;media.txt\nB;media.txt', 'delimiter':';',
                     'mapping':{'phone':'serial', 'file':'file:text'}, 'assets':{'media.txt':meta['id']}})
    accepted = accept(svc, p)
    # Device staging is outside this dispatch-boundary test.
    monkeypatch.setattr(svc.assets, 'stage', lambda *args: {'status':'verified'})
    finish(svc, runner, accepted['jobs'][0])
    recovered, fresh_runner = reopen(tmp_path, module, monkeypatch)
    assert recovered.get(accepted['package_id'])['can_start']
    asset = recovered.assets.root / meta['id']; asset.chmod(0o600); asset.write_bytes(b'changed!')
    with pytest.raises(module.PackageError):
        recovered.command(accepted['package_id'], 'start', {'manifest_revision':accepted['manifest_revision'], 'command_id':'rest'})
    assert not fresh_runner.jobs and recovered.get(accepted['package_id'])['rows'][1]['status'] == 'pending'


def test_legacy_manifest_stays_readable_without_live_source_fallback(tmp_path, monkeypatch):
    svc, runner, _, module = service(tmp_path, monkeypatch)
    accepted = ready(svc, runner); pid = accepted['package_id']
    manifest, _, _, _ = svc.store.get(pid)
    manifest.pop('execution_snapshot', None); manifest['schema'] = 1
    revision = module.digest(manifest)
    with svc.store.connect() as db:
        db.execute('UPDATE packages SET manifest=?,revision=? WHERE id=?', (encoded(manifest), revision, pid))
    recovered, fresh_runner = reopen(tmp_path, module, monkeypatch)
    detail = recovered.get(pid)
    assert detail['snapshot_state'] == 'unavailable' and not detail['can_start']
    assert detail['snapshot_error'] and len(detail['rows']) == 2
    with pytest.raises(module.PackageError):
        recovered.command(pid, 'start', {'manifest_revision':revision, 'command_id':'rest'})
    assert not fresh_runner.jobs and not recovered.bundles


def test_missing_or_corrupt_archive_never_imports_on_read_or_dispatch(tmp_path, monkeypatch):
    svc, runner, _, module = service(tmp_path, monkeypatch)
    accepted = ready(svc, runner); pid = accepted['package_id']
    root = tmp_path / 'task-bundles' / pid
    assert root.is_dir()
    target = next(root.rglob('sample.py')); target.chmod(0o600)
    marker = tmp_path / 'evil'
    target.write_text(f'from pathlib import Path\nPath({str(marker)!r}).touch()\ndef run(ctx): pass\n')
    recovered, fresh_runner = reopen(tmp_path, module, monkeypatch)
    detail = recovered.get(pid)
    assert detail['snapshot_state'] == 'unavailable' and detail['snapshot_error']
    with pytest.raises(module.PackageError):
        recovered.command(pid, 'start', {'manifest_revision':accepted['manifest_revision'], 'command_id':'rest'})
    assert not marker.exists() and not fresh_runner.jobs and not recovered.bundles


def test_snapshot_is_saved_before_claim_and_unclaimed_failure_is_removed(tmp_path, monkeypatch):
    svc, runner, _, _ = service(tmp_path, monkeypatch)
    p = svc.preview(payload('phone;text;count\nA;one;1\nB;two;2'))
    def fail_claim(manifest, *args, **kwargs):
        assert manifest['schema'] == 2 and manifest['execution_snapshot']['root_key'] == 'sample'
        assert (tmp_path / 'task-bundles' / manifest['package_id']).is_dir()
        raise OSError('disk full')
    monkeypatch.setattr(svc.store, 'claim', fail_claim)
    with pytest.raises(OSError, match='disk full'): accept(svc, p)
    assert not runner.jobs and not svc.list() and not svc.bundles
    assert not list((tmp_path / 'task-bundles').iterdir())


def test_snapshot_survives_exception_after_durable_claim(tmp_path, monkeypatch):
    svc, runner, _, module = service(tmp_path, monkeypatch)
    p = svc.preview(payload('phone;text;count\nA;one;1\nB;two;2'))
    claim = svc.store.claim
    def fail_after_claim(*args, **kwargs):
        claim(*args, **kwargs)
        raise OSError('after claim')
    monkeypatch.setattr(svc.store, 'claim', fail_after_claim)
    with pytest.raises(OSError, match='after claim'): accept(svc, p)
    pid = svc.store.ids()[0]
    assert (tmp_path / 'task-bundles' / pid).is_dir()
    recovered, fresh_runner = reopen(tmp_path, module, monkeypatch)
    assert recovered.get(pid)['rows'][0]['status'] == 'unknown'
    assert recovered.get(pid)['snapshot_state'] == 'restorable' and not fresh_runner.jobs


def test_terminal_cleanup_keeps_durable_history_and_command_receipt(tmp_path, monkeypatch):
    svc, runner, _, module = service(tmp_path, monkeypatch)
    accepted = ready(svc, runner); pid = accepted['package_id']
    recovered, fresh_runner = reopen(tmp_path, module, monkeypatch)
    request = {'manifest_revision':accepted['manifest_revision'], 'command_id':'rest'}
    result = recovered.command(pid, 'start', request)
    finish(recovered, fresh_runner, result['jobs'][0])
    assert recovered.get(pid)['snapshot_state'] == 'completed'
    assert not (tmp_path / 'task-bundles' / pid).exists()
    again, empty_runner = reopen(tmp_path, module, monkeypatch)
    assert len(again.get(pid)['rows']) == 2 and again.command(pid, 'start', request) == result
    assert not empty_runner.jobs


def test_safe_preexecution_retry_restores_exact_package_and_preserves_attempts(tmp_path, monkeypatch):
    svc, runner, _, module = service(tmp_path, monkeypatch)
    preview = svc.preview(payload('phone;text;count\nA;one;1\nB;two;2'))
    accepted = accept(svc, preview); pid = accepted['package_id']
    finish(svc, runner, accepted['jobs'][0], status='failed', entered=False)
    recovered, fresh_runner = reopen(tmp_path, module, monkeypatch)
    assert recovered.get(pid)['can_retry'] and not recovered.get(pid)['can_start']
    result = recovered.command(pid, 'retry-failed', {'manifest_revision':accepted['manifest_revision'], 'command_id':'retry'})
    assert [(j['task_row_id'],j['task_attempt']) for j in result['jobs']] == [('1',2)]
    finish(recovered, fresh_runner, result['jobs'][0])
    detail = recovered.get(pid)
    assert detail['can_start'] and len(detail['rows'][0]['attempts']) == 2
    assert detail['rows'][0]['attempts'][0]['status'] == 'failed'


@pytest.mark.parametrize('status', ['queued','running','held','cancelling'])
def test_restart_marks_every_inflight_state_unknown_without_trial_retry(tmp_path, monkeypatch, status):
    svc, runner, _, module = service(tmp_path, monkeypatch)
    preview = svc.preview(payload('phone;text;count\nA;one;1\nB;two;2'))
    accepted = accept(svc, preview); pid = accepted['package_id']
    svc.store.update_attempt(accepted['jobs'][0]['id'], lambda a: a.update(status=status))
    recovered, fresh_runner = reopen(tmp_path, module, monkeypatch)
    detail = recovered.get(pid)
    assert detail['snapshot_state'] == 'restorable'
    assert detail['rows'][0]['status'] == 'unknown'
    assert not detail['can_start'] and not detail['can_retry'] and not fresh_runner.jobs


def test_history_read_does_not_remove_terminal_archive(tmp_path, monkeypatch):
    svc, runner, _, module = service(tmp_path, monkeypatch)
    preview = svc.preview(payload('phone;text;count\nA;one;1'))
    accepted = accept(svc, preview); pid = accepted['package_id']
    svc.store.update_attempt(accepted['jobs'][0]['id'], lambda a: a.update(status='passed', phase='terminal', clean_trial=True))
    recovered, fresh_runner = reopen(tmp_path, module, monkeypatch)
    archive = tmp_path / 'task-bundles' / pid
    assert recovered.get(pid)['snapshot_state'] == 'completed'
    recovered.list()
    assert archive.is_dir() and not recovered.bundles and not fresh_runner.jobs


def test_failed_save_never_claims_or_queues_package(tmp_path, monkeypatch):
    svc, runner, _, module = service(tmp_path, monkeypatch)
    preview = svc.preview(payload('phone;text;count\nA;one;1'))
    def fail_save(*args): raise OSError('disk full')
    monkeypatch.setattr(svc.bundle_store, 'save', fail_save)
    with pytest.raises(module.PackageError, match='не принят'): accept(svc, preview)
    assert not svc.store.ids() and not runner.jobs and not svc.bundles


def test_descriptor_must_match_manifest_identity_before_restoring(tmp_path, monkeypatch):
    svc, runner, _, module = service(tmp_path, monkeypatch)
    accepted = ready(svc, runner); pid = accepted['package_id']
    manifest, _, _, _ = svc.store.get(pid)
    manifest['execution_bundle_revision'] = '0' * 64
    revision = module.digest(manifest)
    with svc.store.connect() as db:
        db.execute('UPDATE packages SET manifest=?,revision=? WHERE id=?', (encoded(manifest), revision, pid))
    recovered, fresh_runner = reopen(tmp_path, module, monkeypatch)
    assert recovered.get(pid)['snapshot_state'] == 'unavailable'
    with pytest.raises(module.PackageError):
        recovered.command(pid, 'start', {'manifest_revision':revision, 'command_id':'rest'})
    assert not fresh_runner.jobs and not recovered.bundles


def test_failed_save_and_cleanup_return_clear_failure_without_claim(tmp_path, monkeypatch):
    svc, runner, _, module = service(tmp_path, monkeypatch)
    preview = svc.preview(payload('phone;text;count\nA;one;1'))
    def fail(*args): raise OSError('private filesystem details')
    monkeypatch.setattr(svc.bundle_store, 'save', fail)
    monkeypatch.setattr(svc.bundle_store, 'remove', fail)
    with pytest.raises(module.PackageError, match='не принят') as error:
        accept(svc, preview)
    assert error.value.status == 503 and 'private' not in str(error.value)
    assert not svc.store.ids() and not runner.jobs and not svc.bundles


def test_completed_wave_restart_serializes_duplicate_and_stale_next_commands(tmp_path, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from test_task_package_waves import wave_package

    svc, runner, _, module = service(tmp_path, monkeypatch)
    accepted = wave_package(svc)
    pid = accepted['package_id']
    revision = accepted['manifest_revision']
    finish(svc, runner, accepted['jobs'][0])
    request = {'manifest_revision':revision, 'command_id':'wave-one', 'wave_index':1}
    wave = svc.command(pid, 'start', request)
    for job in wave['jobs']:
        finish(svc, runner, job)

    recovered, fresh_runner = reopen(tmp_path, module, monkeypatch)
    detail = recovered.get(pid)
    assert detail['can_start'] and detail['next_wave_index'] == 2
    assert detail['next_wave_row_ids'] == ['7', '8', '9']
    assert recovered.command(pid, 'start', request) == wave
    assert not fresh_runner.jobs and not recovered.bundles
    with pytest.raises(module.PackageError):
        recovered.command(pid, 'start', {**request, 'command_id':'stale-wave-one'})

    next_request = {**request, 'command_id':'wave-two', 'wave_index':2}
    with ThreadPoolExecutor(2) as pool:
        responses = list(pool.map(lambda _: recovered.command(pid, 'start', next_request), range(2)))
    assert responses[0] == responses[1]
    assert [job['task_row_id'] for job in responses[0]['jobs']] == ['7', '8', '9']
    assert len(fresh_runner.jobs) == 3
    with pytest.raises(module.PackageError):
        recovered.command(pid, 'start', {**next_request, 'command_id':'duplicate-wave-two'})

    interrupted, empty_runner = reopen(tmp_path, module, monkeypatch)
    assert interrupted.command(pid, 'start', next_request) == responses[0]
    detail = interrupted.get(pid)
    assert [row['status'] for row in detail['rows']] == ['passed'] * 6 + ['unknown'] * 3
    assert not detail['can_start'] and not detail['can_retry']
    assert not empty_runner.jobs and not interrupted.bundles


def test_lost_accept_response_recovers_receipt_after_restart_without_preview_or_replay(tmp_path, monkeypatch):
    svc, runner, _, module = service(tmp_path, monkeypatch)
    preview = svc.preview(payload('phone;text;count\nA;one;1\nB;two;2'))
    request = {'preview_id':preview['preview_id'], 'preview_revision':preview['preview_revision'],
               'trial_row_id':'1', 'command_id':'lost-accept', 'rollout_mode':'waves'}
    claim = svc.store.claim

    def lose_response(*args, **kwargs):
        claim(*args, **kwargs)
        raise OSError('response lost after durable claim')

    monkeypatch.setattr(svc.store, 'claim', lose_response)
    with pytest.raises(OSError, match='response lost'):
        svc.accept(request)
    assert not runner.jobs
    pid = svc.store.ids()[0]

    recovered, fresh_runner = reopen(tmp_path, module, monkeypatch)
    assert not recovered.previews
    response = recovered.accept(request)
    assert response['package_id'] == pid and len(response['jobs']) == 1
    assert recovered.accept(request) == response
    assert recovered.store.package_count() == 1 and recovered.store.command_count(pid) == 1
    detail = recovered.get(pid)
    assert [row['status'] for row in detail['rows']] == ['unknown', 'pending']
    assert not detail['can_start'] and not detail['can_retry']
    assert not fresh_runner.jobs and not recovered.bundles
    with pytest.raises(module.PackageError):
        recovered.accept({**request, 'trial_row_id':'2'})
