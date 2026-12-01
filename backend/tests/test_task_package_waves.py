"""Manual rollout gates using real package persistence and runner queues; no devices."""
import pytest
from test_task_packages import service, payload


def wave_package(svc):
    p = svc.preview(payload('phone;text;count\n' + '\n'.join(f'A;row-{i};1' for i in range(9))))
    return svc.accept({'preview_id':p['preview_id'], 'preview_revision':p['preview_revision'],
                       'trial_row_id':'1', 'command_id':'accept', 'rollout_mode':'waves'})


def finish(svc, runner, data, *, status='passed', entered=True, flags=None, operator=False):
    job = runner.get(data['id'])
    svc.before_job(job)
    if entered: svc.before_scenario(job)
    job.status=status; job.finished_at=1
    job.review_flags=flags or []
    if operator: job.operator_actions=[{'decision':'retry'}]
    svc.job_done(job)


def test_manual_waves_claim_only_five_then_rest_and_recover_same_command(tmp_path, monkeypatch):
    svc, runner, _, module = service(tmp_path, monkeypatch)
    accepted=wave_package(svc); pid=accepted['package_id']; revision=accepted['manifest_revision']
    finish(svc,runner,accepted['jobs'][0])
    assert len(runner.jobs)==1  # Nothing advances automatically.
    request={'manifest_revision':revision,'wave_index':1,'command_id':'wave-one'}
    wave=svc.command(pid,'start',request)
    assert [j['task_row_id'] for j in wave['jobs']]==['2','3','4','5','6']
    assert svc.command(pid,'start',request)==wave and len(runner.jobs)==6
    with pytest.raises(module.PackageError):
        svc.command(pid,'start',{**request,'command_id':'too-early','wave_index':2})
    for job in wave['jobs']: finish(svc,runner,job)
    assert svc.get(pid)['next_wave_count']==3 and len(runner.jobs)==6
    with pytest.raises(module.PackageError):
        svc.command(pid,'start',{**request,'command_id':'stale-wave'})
    rest=svc.command(pid,'start',{**request,'command_id':'rest','wave_index':2})
    assert [j['task_row_id'] for j in rest['jobs']]==['7','8','9']
    assert len(runner.jobs)==9
    assert svc.command(pid,'start',request)==wave and len(runner.jobs)==9
    for job in rest['jobs']: finish(svc,runner,job)
    assert svc.get(pid)['snapshot_state']=='completed'


@pytest.mark.parametrize('issue',['failed','held','unknown','degraded','operator','incomplete'])
def test_every_previous_wave_row_needs_clean_evidence(tmp_path, monkeypatch, issue):
    svc,runner,_,module=service(tmp_path,monkeypatch)
    accepted=wave_package(svc);pid=accepted['package_id'];revision=accepted['manifest_revision']
    finish(svc,runner,accepted['jobs'][0])
    wave=svc.command(pid,'start',{'manifest_revision':revision,'wave_index':1,'command_id':'wave'})
    for job in wave['jobs'][:-1]: finish(svc,runner,job)
    last=wave['jobs'][-1]
    if issue in ('held','unknown'):
        svc.store.update_attempt(last['id'],lambda a:a.update(status=issue,clean_trial=False))
    elif issue=='incomplete':
        job=runner.get(last['id']);job.step_total=1
        finish(svc,runner,last)
    else:
        finish(svc,runner,last,status='failed' if issue=='failed' else 'passed',
               flags=['fallback'] if issue=='degraded' else [],operator=issue=='operator')
    assert not svc.get(pid)['can_start']
    with pytest.raises(module.PackageError):
        svc.command(pid,'start',{'manifest_revision':revision,'wave_index':2,'command_id':'rest'})
    assert len(runner.jobs)==6


def test_safe_retry_keeps_wave_and_params_then_allows_rest(tmp_path,monkeypatch):
    svc,runner,_,_=service(tmp_path,monkeypatch)
    accepted=wave_package(svc);pid=accepted['package_id'];revision=accepted['manifest_revision']
    finish(svc,runner,accepted['jobs'][0])
    wave=svc.command(pid,'start',{'manifest_revision':revision,'wave_index':1,'command_id':'wave'})
    for job in wave['jobs'][:-1]: finish(svc,runner,job)
    finish(svc,runner,wave['jobs'][-1],status='failed',entered=False)
    retry=svc.command(pid,'retry-failed',{'manifest_revision':revision,'command_id':'retry'})
    assert len(retry['jobs'])==1 and retry['jobs'][0]['params']['text']=='row-5'
    finish(svc,runner,retry['jobs'][0])
    assert svc.get(pid)['next_wave_index']==2
    rest=svc.command(pid,'start',{'manifest_revision':revision,'wave_index':2,'command_id':'rest'})
    assert [j['task_row_id'] for j in rest['jobs']]==['7','8','9']


@pytest.mark.parametrize('stop',['cancel','restart'])
def test_wave_cannot_continue_after_cancellation_or_restart(tmp_path,monkeypatch,stop):
    svc,runner,_,module=service(tmp_path,monkeypatch)
    accepted=wave_package(svc);pid=accepted['package_id'];revision=accepted['manifest_revision']
    finish(svc,runner,accepted['jobs'][0])
    request={'manifest_revision':revision,'wave_index':1,'command_id':'wave'}
    wave=svc.command(pid,'start',request)
    if stop=='cancel':
        svc.command(pid,'cancel',{'manifest_revision':revision,'command_id':'cancel'})
        assert svc.get(pid)['cancelled']
    else:
        from farm.task_package_store import TaskPackageStore
        from farm.devices.runner import Runner
        svc=module.TaskPackages(TaskPackageStore(tmp_path/'packages.sqlite3'),Runner())
        assert svc.get(pid)['rows'][1]['status']=='unknown'
    detail=svc.get(pid)
    assert detail['rollout_mode']=='waves' and not detail['can_start']
    assert svc.command(pid,'start',request)==wave  # Recover receipt, never resume execution.
    with pytest.raises(module.PackageError):
        svc.command(pid,'start',{'manifest_revision':revision,'wave_index':2,'command_id':'rest'})
    assert len(runner.jobs)==6


def test_wave_size_and_mode_are_validated_before_claim(tmp_path,monkeypatch):
    svc,runner,_,module=service(tmp_path,monkeypatch)
    p=svc.preview(payload('phone;text;count\nA;one;1\nA;two;1\nA;three;1\nA;four;1'))
    request={'preview_id':p['preview_id'],'preview_revision':p['preview_revision'],'trial_row_id':'1',
             'rollout_mode':'waves','wave_size':2,'command_id':'accept'}
    for invalid in (0,201,True,'5',1.5):
        with pytest.raises(module.PackageError): svc.accept({**request,'wave_size':invalid})
    with pytest.raises(module.PackageError): svc.accept({**request,'rollout_mode':'auto'})
    assert not runner.jobs
    accepted=svc.accept(request);finish(svc,runner,accepted['jobs'][0])
    wave=svc.command(accepted['package_id'],'start',{'manifest_revision':accepted['manifest_revision'],'command_id':'wave','wave_index':1})
    assert [j['task_row_id'] for j in wave['jobs']]==['2','3']
