"""Whole-input validation and durable per-row execution boundaries, without phones."""
import importlib
import queue
from types import SimpleNamespace
import pytest
from farm import accounts, scenarios, config
from farm.devices.runner import Runner


def service(tmp_path, monkeypatch):
    module = importlib.import_module('farm.task_packages')
    store_module = importlib.import_module('farm.task_package_store')
    source = tmp_path / 'scripts'; source.mkdir()
    (source / 'sample.py').write_text('NAME="Sample"\nPARAMS={"text":{"required":True},"count":{"type":"number","min":1,"max":5,"default":1},"yes":{"type":"bool","default":False}}\ndef run(ctx):\n    ctx.log(ctx.params["text"])\n')
    sc = scenarios._load_file(source / 'sample.py')
    monkeypatch.setattr(scenarios, 'get', lambda key: sc if key == 'sample' else None)
    monkeypatch.setattr(config, 'SCENARIOS_DIR', source)
    monkeypatch.setattr(config, 'ARTIFACTS_DIR', tmp_path / 'artifacts')
    monkeypatch.setattr(accounts, '_items', [])
    rr = importlib.import_module('farm.devices.runner')
    devices = {s: SimpleNamespace(name=s, serial=s, online=True, enabled=True, rest='', busy_job='', busy_action=False) for s in ['A', 'B']}
    monkeypatch.setattr(rr.registry, 'get', devices.get)
    r = Runner()
    monkeypatch.setattr(r, '_queue_for', lambda s: r._queues.setdefault(s, queue.Queue()))
    svc = module.TaskPackages(store_module.TaskPackageStore(tmp_path / 'packages.sqlite3'), r)
    return svc, r, sc, module


def payload(text):
    return {'scenario':'sample','csv':text,'delimiter':';','mapping':{'phone':'serial','text':'param:text','count':'param:count'}}


def accept(svc, p, command='accept'):
    return svc.accept({'preview_id':p['preview_id'],'preview_revision':p['preview_revision'],'trial_row_id':p['rows'][0]['row_id'],'command_id':command})


def test_import_rejects_entire_invalid_input_and_freezes_normalized_rows(tmp_path, monkeypatch):
    svc, runner, sc, module = service(tmp_path, monkeypatch)
    p = svc.preview(payload('phone;text;count\nA;"one\nline";2\nA;two;3\nB;three;99'))
    assert not p['valid'] and p['rows'][2]['errors']
    with pytest.raises(module.PackageError): accept(svc, p)
    assert not runner.jobs
    p = svc.preview(payload('phone;text;count\nA;"one\nline";2\nA;two;3\nB;three;4'))
    assert p['valid']
    result = accept(svc, p)
    assert len(runner.jobs) == 1
    detail = svc.get(result['package_id'])
    assert [r['params_preview']['count'] for r in detail['rows']] == [2,3,4]
    assert detail['rows'][0]['params_preview']['text'] == 'one\nline'
    assert accept(svc, p) == result
    with pytest.raises(module.PackageError):
        svc.command(result['package_id'], 'start', {'manifest_revision':result['manifest_revision'],'command_id':'start'})
    sc.module.run = lambda ctx: None
    assert next(iter(runner.jobs.values()))._scenario.module.run is not sc.module.run
    with pytest.raises(module.PackageError):
        svc.preview({**payload('phone;text;count\nA;a;1'), 'mapping':{'phone':'serial','text':'material:text'}})


def test_queue_identity_idempotency_retry_barrier_and_restart(tmp_path, monkeypatch):
    svc, runner, sc, module = service(tmp_path, monkeypatch)
    p = svc.preview(payload('phone;text;count\nA;one;1\nA;two;2\nB;three;3'))
    accepted = accept(svc, p)
    pid = accepted['package_id']; revision = accepted['manifest_revision']
    trial = runner.get(accepted['jobs'][0]['id'])
    svc.before_job(trial); svc.before_scenario(trial)
    trial.status = 'passed'; trial.finished_at=1; svc.job_done(trial)
    command = {'manifest_revision':revision,'command_id':'start'}
    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(2) as pool:
        responses = list(pool.map(lambda _:svc.command(pid,'start',command), range(2)))
    assert responses[0] == responses[1] and len(runner.jobs) == 3
    assert [runner.get(j).params['text'] for j in list(runner.order)] == ['one','two','three']
    two, three = [runner.get(j['id']) for j in responses[0]['jobs']]
    svc.before_job(two); two.status='failed'; two.error='device unavailable'; svc.job_done(two)
    svc.before_job(three); svc.before_scenario(three); three.status='failed'; three.error='external action uncertain'; svc.job_done(three)
    assert [r['retry_eligible'] for r in svc.get(pid)['rows']] == [False,True,False]
    retried = svc.command(pid,'retry-failed',{'manifest_revision':revision,'command_id':'retry'})
    assert len(retried['jobs']) == 1 and runner.get(retried['jobs'][0]['id']).params['text'] == 'two'
    assert len(runner.jobs) == 4
    from farm.task_package_store import TaskPackageStore
    recovered = module.TaskPackages(TaskPackageStore(tmp_path/'packages.sqlite3'), Runner())
    detail = recovered.get(pid)
    assert detail['snapshot_state'] == 'restorable' and detail['rows'][1]['status'] == 'unknown'
    assert detail['rows'][2]['status'] == 'failed' and not detail['rows'][2]['retry_eligible']
    with pytest.raises(module.PackageError):
        recovered.command(pid,'retry-failed',{'manifest_revision':revision,'command_id':'again'})


def test_real_worker_barrier_binding_cancel_and_trial_evidence(tmp_path, monkeypatch):
    svc, runner, sc, module = service(tmp_path, monkeypatch)
    rr=importlib.import_module('farm.devices.runner')
    monkeypatch.setattr(rr.registry,'acquire',lambda *_: True)
    monkeypatch.setattr(rr.registry,'release',lambda *_: None)
    monkeypatch.setattr(rr.control,'clear_logcat',lambda *_: None)
    for name in ('_collect_failure_artifacts','_mark_failed_step','_record_failure'):
        monkeypatch.setattr(rr,name,lambda *a,**kw: None)
    runner.WORKER_IDLE=0.001
    p=svc.preview(payload('phone;text;count\nA;one;1\nA;two;2\nB;three;3'))
    result=accept(svc,p); pid=result['package_id']
    runner._worker('A',runner._queues['A'])
    detail=svc.get(pid)
    assert detail['can_start'] and detail['rows'][0]['status']=='passed'
    assert any('one' in line for line in runner.get(result['jobs'][0]['id']).lines)
    rest=svc.command(pid,'start',{'manifest_revision':result['manifest_revision'],'command_id':'rest'})
    # A newly attached account must not replace the accepted empty binding.
    monkeypatch.setattr(accounts,'_items',[{'id':'changed','serial':'B','platform':'vk','status':'active'}])
    runner._worker('A',runner._queues['A']); runner._worker('B',runner._queues['B'])
    detail=svc.get(pid)
    assert [r['status'] for r in detail['rows']]==['passed','passed','failed']
    assert detail['rows'][2]['retry_eligible']
    assert not detail['rows'][2]['attempts'][0]['scenario_entered']
    assert not any('three' in line for line in runner.get(rest['jobs'][1]['id']).lines)
    monkeypatch.setattr(accounts,'_items',[])
    retried=svc.command(pid,'retry-failed',{'manifest_revision':result['manifest_revision'],'command_id':'retry'})
    assert runner.cancel(retried['jobs'][0]['id'])
    runner._worker('B',runner._queues['B'])
    assert svc.get(pid)['rows'][2]['status']=='cancelled'


def test_secret_bool_account_mismatch_and_command_conflicts(tmp_path, monkeypatch):
    svc,runner,sc,module=service(tmp_path,monkeypatch)
    monkeypatch.setattr(accounts,'_items',[{'id':'first','serial':'A','platform':'vk','status':'active'},
                                         {'id':'second','serial':'A','platform':'vk','status':'active'}])
    data={'scenario':'sample','csv':'phone;text;account;yes\nA;x;second;maybe','delimiter':';',
          'mapping':{'phone':'serial','text':'param:text','account':'account_id','yes':'param:yes'}}
    p=svc.preview(data)
    assert not p['valid'] and {e['column'] for e in p['rows'][0]['errors']}=={'param:yes','account_id'}
    with pytest.raises(module.PackageError): accept(svc,p)
    assert not runner.jobs
    monkeypatch.setattr(accounts,'_items',[])
    sc.params['access_token']={'default':'private-secret'}
    p=svc.preview(payload('phone;text;count\nA;x;1'))
    assert not p['valid'] and 'private-secret' not in str(p)
    del sc.params['access_token']
    p=svc.preview(payload('phone;text;count\nA;x;1'))
    first=accept(svc,p)
    with pytest.raises(module.PackageError):
        svc.accept({'preview_id':p['preview_id'],'preview_revision':p['preview_revision'],'trial_row_id':'2','command_id':'accept'})
    job=runner.get(first['jobs'][0]['id']); svc.before_job(job); svc.before_scenario(job)
    job.status='passed'; job.finished_at=1; job.operator_actions=[{'decision':'retry'}]; svc.job_done(job)
    assert not svc.get(first['package_id'])['can_start']


def test_durable_claim_and_execution_write_failure_never_run_or_duplicate(tmp_path, monkeypatch):
    svc,runner,sc,module=service(tmp_path,monkeypatch)
    p=svc.preview(payload('phone;text;count\nA;one;1\nB;two;2'))
    original=svc.store.claim
    def disk_full(*a,**kw): raise OSError('disk full')
    monkeypatch.setattr(svc.store,'claim',disk_full)
    with pytest.raises(OSError): accept(svc,p)
    assert not runner.jobs and not svc.list()
    monkeypatch.setattr(svc.store,'claim',original)
    result=accept(svc,p); job=runner.get(result['jobs'][0]['id'])
    svc.before_job(job)
    update=svc.store.update_attempt
    monkeypatch.setattr(svc.store,'update_attempt',disk_full)
    with pytest.raises(OSError): svc.before_scenario(job)
    monkeypatch.setattr(svc.store,'update_attempt',update)
    assert not svc.get(result['package_id'])['rows'][0]['attempts'][0]['scenario_entered']
    assert not svc.get(result['package_id'])['can_start']


def test_api_round_trip_stale_preview_and_input_bounds(tmp_path, monkeypatch):
    svc,runner,sc,module=service(tmp_path,monkeypatch)
    from fastapi import FastAPI
    api=importlib.import_module('farm.api.task_packages')
    monkeypatch.setattr(api,'get_service',lambda:svc)
    app=FastAPI(); app.include_router(api.router)
    import asyncio
    import json
    class ASGIClient:
        def __enter__(self): return self
        def __exit__(self,*args): pass
        def get(self,path): return self.request('GET',path)
        def post(self,path,json): return self.request('POST',path,json)
        def request(self,method,path,data=None):
            async def invoke():
                messages=[]
                async def receive(): return {'type':'http.request','body':json.dumps(data).encode() if data is not None else b'', 'more_body':False}
                async def send(message): messages.append(message)
                await app({'type':'http','asgi':{'version':'3.0'},'http_version':'1.1','method':method,
                           'scheme':'http','path':path,'raw_path':path.encode(),'query_string':b'',
                           'root_path':'','headers':[(b'content-type',b'application/json')],
                           'client':('test',1),'server':('test',80)},receive,send)
                body=b''.join(m.get('body',b'') for m in messages)
                return SimpleNamespace(status_code=messages[0]['status'],json=lambda:json.loads(body))
            return asyncio.run(invoke())
    with ASGIClient() as client:
        p=client.post('/api/task-packages/preview',json=payload('phone;text;count\nA;one;1')).json()
        request={'preview_id':p['preview_id'],'preview_revision':p['preview_revision'],'trial_row_id':'1','command_id':'api-accept'}
        response=client.post('/api/task-packages',json=request)
        assert response.status_code==200
        result=response.json(); pid=result['package_id']
        assert client.post('/api/task-packages',json=request).json()==result
        assert client.get('/api/task-packages').json()[0]['package_id']==pid
        assert client.get('/api/task-packages/'+pid).json()['rows'][0]['job_id']==result['jobs'][0]['id']
        assert client.post('/api/task-packages',json={**request,'command_id':'other','preview_revision':'stale'}).status_code==409
        assert client.post('/api/task-packages/preview',json=payload('phone;text;count\nA;'+('x'*16385)+';1')).status_code==400
        assert client.post('/api/task-packages/preview',json=payload('phone;text;count\n'+('A;x;1\n'*201))).status_code==400
        assert client.post('/api/task-packages/'+pid+'/cancel',json={'manifest_revision':result['manifest_revision'],'command_id':'cancel'}).status_code==200
        detail=client.get('/api/task-packages/'+pid).json()
        assert detail['cancelled'] and detail['rows'][0]['status']=='cancelled'


@pytest.mark.parametrize('name,spec', [('api_key',{}),('authorization',{}),('session',{}),('otp',{}),('anything',{'private':True}),('anything',{'persist':False}),('anything',{'help':'Введите пароль'})])
def test_secret_schema_never_enters_preview(name,spec,tmp_path,monkeypatch):
    svc,runner,sc,module=service(tmp_path,monkeypatch)
    sc.params[name]={**spec,'default':'do-not-store'}
    p=svc.preview(payload('phone;text;count\nA;public post;1'))
    assert not p['valid'] and 'do-not-store' not in str(p)


def test_trial_requires_complete_declared_timeline(tmp_path,monkeypatch):
    svc,runner,sc,module=service(tmp_path,monkeypatch)
    p=svc.preview(payload('phone;text;count\nA;one;1\nB;two;2'))
    result=accept(svc,p); job=runner.get(result['jobs'][0]['id'])
    svc.before_job(job); svc.before_scenario(job)
    job.status='passed'; job.finished_at=1; job.step_total=2
    job.timeline=[{'i':0,'status':'ok'}]
    svc.job_done(job)
    assert not svc.get(result['package_id'])['can_start']


@pytest.mark.parametrize('body,selected,valid', [
    ('ctx.account("vk")','TG-ID',False),
    ('ctx.account("vk")','VK-ID',True),
    ('ctx.account()','TG-ID',False),
    ('ctx.account(ctx.params["text"])','VK-ID',False),
    ('ctx.account("vk"); ctx.account("tg")','VK-ID',False),
    ('ctx.log("no account used")','VK-ID',False),
])
def test_explicit_account_matches_provable_consumption(tmp_path,monkeypatch,body,selected,valid):
    svc,runner,sc,module=service(tmp_path,monkeypatch)
    from pathlib import Path
    source=Path(sc.path)
    source.write_text('NAME="Sample"\nPARAMS={"text":{"required":True}}\ndef run(ctx):\n    '+body+'\n')
    updated=scenarios._load_file(source)
    monkeypatch.setattr(scenarios,'get',lambda key:updated)
    monkeypatch.setattr(accounts,'_items',[{'id':'VK-ID','serial':'A','platform':'vk','status':'active'},
                                         {'id':'TG-ID','serial':'A','platform':'tg','status':'active'}])
    data={'scenario':'sample','csv':f'phone;text;account\nA;vk;{selected}','delimiter':';',
          'mapping':{'phone':'serial','text':'param:text','account':'account_id'}}
    preview=svc.preview(data)
    assert preview['valid'] is valid
    if valid:
        result=accept(svc,preview)
        job=runner.get(result['jobs'][0]['id'])
        assert job.account_platforms==['vk']
        assert svc.get(result['package_id'])['rows'][0]['account_id']=='VK-ID'
    else:
        assert any(e['column']=='account_id' for e in preview['rows'][0]['errors'])
        with pytest.raises(module.PackageError): accept(svc,preview)
        assert not runner.jobs
    # Omitting an explicit ID preserves normal account binding guards.
    blank=svc.preview({**data,'csv':'phone;text;account\nA;vk;'})
    assert blank['valid']


def test_terminal_release_keeps_history_and_quotas_fail_before_jobs(tmp_path,monkeypatch):
    svc,runner,sc,module=service(tmp_path,monkeypatch)
    monkeypatch.setattr(module,'MAX_LIVE_BUNDLES',1)
    monkeypatch.setattr(module,'MAX_PACKAGES',1)
    p=svc.preview(payload('phone;text;count\nA;one;1'))
    result=accept(svc,p); job=runner.get(result['jobs'][0]['id'])
    with pytest.raises(module.PackageError): accept(svc,p,'quota-blocked')
    assert len(runner.jobs)==1
    svc.before_job(job); svc.before_scenario(job); job.status='passed'; job.finished_at=1; svc.job_done(job)
    detail=svc.get(result['package_id'])
    assert detail['rows'][0]['status']=='passed' and not detail['snapshot_available']
    assert job._scenario is None and job.to_dict()['execution_bundle_revision']
    with pytest.raises(module.PackageError): accept(svc,p,'history-full')
    assert len(runner.jobs)==1 and len(svc.list())==1


def test_preexecution_failure_retains_bundle_until_attempt_limit(tmp_path,monkeypatch):
    svc,runner,sc,module=service(tmp_path,monkeypatch)
    monkeypatch.setattr(module,'MAX_ROW_ATTEMPTS',2)
    p=svc.preview(payload('phone;text;count\nA;one;1'))
    result=accept(svc,p); pid=result['package_id']; revision=result['manifest_revision']
    job=runner.get(result['jobs'][0]['id']); svc.before_job(job); job.status='failed'; svc.job_done(job)
    detail=svc.get(pid)
    assert detail['snapshot_available'] and detail['rows'][0]['retry_eligible'] and job._scenario is not None
    retry=svc.command(pid,'retry-failed',{'manifest_revision':revision,'command_id':'retry'})
    job=runner.get(retry['jobs'][0]['id']); svc.before_job(job); job.status='failed'; svc.job_done(job)
    detail=svc.get(pid)
    assert not detail['snapshot_available'] and not detail['rows'][0]['retry_eligible']
    assert detail['rows'][0]['retry_limit_reached'] and len(detail['rows'][0]['attempts'])==2
    with pytest.raises(module.PackageError): svc.command(pid,'retry-failed',{'manifest_revision':revision,'command_id':'too-many'})
    assert len(runner.jobs)==2


def test_command_quota_reserves_cancellation_without_dropping_history(tmp_path,monkeypatch):
    svc,runner,sc,module=service(tmp_path,monkeypatch)
    monkeypatch.setattr(module,'MAX_PACKAGE_COMMANDS',2)
    p=svc.preview(payload('phone;text;count\nA;one;1'))
    result=accept(svc,p); pid=result['package_id']; revision=result['manifest_revision']
    job=runner.get(result['jobs'][0]['id']); svc.before_job(job); job.status='failed'; svc.job_done(job)
    with pytest.raises(module.PackageError):
        svc.command(pid,'retry-failed',{'manifest_revision':revision,'command_id':'over-quota'})
    assert len(runner.jobs)==1 and svc.get(pid)['snapshot_available']
    request={'manifest_revision':revision,'command_id':'cancel'}
    cancelled=svc.command(pid,'cancel',request)
    assert svc.command(pid,'cancel',request)==cancelled
    detail=svc.get(pid)
    assert detail['cancelled'] and detail['snapshot_state']=='completed'
    assert detail['rows'][0]['status']=='failed' and len(detail['rows'][0]['attempts'])==1
    with pytest.raises(module.PackageError): svc.command(pid,'cancel',{**request,'command_id':'extra-cancel'})
