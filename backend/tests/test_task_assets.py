"""Immutable upload and verified staging boundaries; never invokes real ADB."""
import hashlib
import importlib
import threading
import pytest
from test_task_packages import service, accept


def upload(store, name='clip.mp4', data=b'hello'):
    item = store.begin(name)
    try:
        item.write(data)
        return item.finish()
    finally:
        item.close()


def test_upload_is_bounded_immutable_and_detects_modified_or_symlink_bytes(tmp_path):
    from farm.task_assets import AssetStore, AssetError
    store = AssetStore(tmp_path / 'assets', max_file=8, max_total=16, max_count=2)
    meta = upload(store)
    assert meta['sha256'] == '2cf24dba5fb0a30e26e83b2ac5b9e29e1b161e5c1fa7425e73043362938b9824'
    assert store.list() == [meta]
    with store.verified(meta) as path:
        assert path.read_bytes() == b'hello'
    with pytest.raises(AssetError): upload(store, '../escape')
    with pytest.raises(AssetError): upload(store, 'big.mp4', b'123456789')
    assert len(store.list()) == 1
    (store.root / meta['id']).chmod(0o600)
    (store.root / meta['id']).write_bytes(b'wrong')
    with pytest.raises(AssetError):
        with store.verified(meta): pass
    (store.root / meta['id']).unlink()
    (store.root / meta['id']).symlink_to(tmp_path / 'outside')
    with pytest.raises(AssetError):
        with store.verified(meta): pass


def asset_preview(svc, meta):
    return svc.preview({'scenario':'sample','csv':'phone;file\nA;clip.mp4\nB;clip.mp4','delimiter':';',
                        'mapping':{'phone':'serial','file':'file:text'},'assets':{'clip.mp4':meta['id']}})


def test_files_freeze_exact_rows_and_delivery_failure_stays_before_scenario(tmp_path, monkeypatch):
    from farm.task_assets import AssetError
    svc, runner, sc, module = service(tmp_path, monkeypatch)
    meta = upload(svc.assets)
    p = asset_preview(svc, meta)
    assert p['valid'] and p['rows'][0]['files'][0]['sha256'] == meta['sha256']
    assert p['rows'][0]['params_preview']['text'].startswith('/sdcard/Download/FarmTasks/')
    assert p['rows'][0]['params_preview']['text'] != p['rows'][1]['params_preview']['text']
    result = accept(svc, p)
    job = runner.get(result['jobs'][0]['id'])
    svc.before_job(job)
    def fail(*args): raise AssetError('Не удалось передать файл.')
    monkeypatch.setattr(svc.assets, 'stage', fail)
    with pytest.raises(module.PackageError): svc.before_scenario(job)
    job.status='failed'; svc.job_done(job)
    row = svc.get(result['package_id'])['rows'][0]
    assert row['retry_eligible'] and row['attempts'][0]['scenario_entered'] is False
    assert row['attempts'][0]['file_delivery'][0]['status'] == 'failed'
    assert accept(svc,p) == result


def test_missing_file_and_conflicting_param_mapping_rejected(tmp_path, monkeypatch):
    svc, runner, sc, module = service(tmp_path, monkeypatch)
    p = svc.preview({'scenario':'sample','csv':'phone;file\nA;missing.mp4','delimiter':';',
                     'mapping':{'phone':'serial','file':'file:text'}})
    assert not p['valid'] and p['rows'][0]['errors'][0]['column'] == 'file:text'
    with pytest.raises(module.PackageError):
        svc.preview({'scenario':'sample','csv':'phone;file;txt\nA;clip.mp4;x','delimiter':';',
                     'mapping':{'phone':'serial','file':'file:text','txt':'param:text'}})


def fake_phone(tmp_path, monkeypatch):
    """Execute generated filesystem commands in a private fake phone directory."""
    import shutil
    import subprocess
    from farm import adb
    root = tmp_path / 'phone'; root.mkdir()
    pushes = []
    def shell(serial, command, timeout=None):
        assert serial in ('A','B')
        if command.startswith('am broadcast '): return 'Broadcast completed: result=0'
        script = command.replace('/sdcard', str(root)).replace('sha256sum ', 'shasum -a 256 ')
        result = subprocess.run(['/bin/sh', '-c', script], capture_output=True, text=True, timeout=timeout)
        if result.returncode: raise adb.AdbError('private fake filesystem operation failed')
        return result.stdout
    def raw(args, serial=None, timeout=None):
        assert args[0] == 'push' and serial in ('A','B')
        pushes.append((serial, args[1], args[2]))
        shutil.copyfile(args[1], args[2].replace('/sdcard', str(root)))
        return '1 file pushed'
    monkeypatch.setattr(adb, 'shell', shell)
    monkeypatch.setattr(adb, 'raw', raw)
    return root, pushes


def test_verified_transfer_reuses_exact_bytes_and_never_overwrites(tmp_path, monkeypatch):
    from farm.task_assets import AssetStore, AssetError, remote_path
    store = AssetStore(tmp_path / 'assets')
    meta = upload(store)
    frozen = dict(meta, parameter='video', remote_path=remote_path('a'*32, '1', meta))
    phone, pushes = fake_phone(tmp_path, monkeypatch)
    event = threading.Event()
    first = store.stage('A', frozen, event)
    target = phone / frozen['remote_path'].removeprefix('/sdcard/')
    assert target.read_bytes() == b'hello'
    assert first['status'] == 'verified' and first['media_scan'] == 'requested' and not first['reused']
    second = store.stage('A', frozen, event)
    assert second['reused'] and len(pushes) == 1
    target.write_bytes(b'users file')
    with pytest.raises(AssetError): store.stage('A', frozen, event)
    assert target.read_bytes() == b'users file' and len(pushes) == 1
    assert not list(phone.rglob('*.partial'))


def test_checksum_unavailable_cancel_and_partial_failure_never_claim_delivery(tmp_path, monkeypatch):
    from farm import adb
    from farm.task_assets import AssetStore, AssetError, remote_path
    store = AssetStore(tmp_path / 'assets')
    meta = upload(store)
    frozen = dict(meta, parameter='video', remote_path=remote_path('b'*32, '1', meta))
    phone, pushes = fake_phone(tmp_path, monkeypatch)
    event = threading.Event(); event.set()
    with pytest.raises(AssetError): store.stage('A', frozen, event)
    assert not pushes and not list(phone.iterdir())
    event.clear()
    shell = adb.shell
    monkeypatch.setattr(adb, 'shell', lambda serial, command, timeout=None: 'unsupported' if command.startswith('sha256sum ') else shell(serial,command,timeout))
    with pytest.raises(AssetError): store.stage('A', frozen, event)
    assert not list(phone.rglob('*.partial')) and not list(phone.rglob(meta['id']+'.mp4'))
    monkeypatch.setattr(adb, 'shell', shell)
    raw = adb.raw
    def interrupted(args, **kwargs):
        raw(args, **kwargs)
        raise adb.AdbError('timeout after partial copy')
    monkeypatch.setattr(adb, 'raw', interrupted)
    with pytest.raises(AssetError): store.stage('A', frozen, event)
    assert not list(phone.rglob('*.partial')) and not list(phone.rglob(meta['id']+'.mp4'))


def test_package_staging_success_duplicate_hook_and_cancel_after_copy(tmp_path, monkeypatch):
    svc, runner, sc, module = service(tmp_path, monkeypatch)
    meta = upload(svc.assets)
    p = asset_preview(svc, meta); result = accept(svc, p)
    phone, pushes = fake_phone(tmp_path, monkeypatch)
    job = runner.get(result['jobs'][0]['id'])
    svc.before_job(job); svc.before_scenario(job)
    attempt = svc.get(result['package_id'])['rows'][0]['attempts'][0]
    assert attempt['scenario_entered'] and attempt['file_delivery'][0]['status'] == 'verified'
    assert (phone / job.params['text'].removeprefix('/sdcard/')).read_bytes() == b'hello'
    with pytest.raises(module.PackageError): svc.before_scenario(job)
    assert len(pushes) == 1
    job.status='passed'; job.finished_at=1; svc.job_done(job)
    response = svc.command(result['package_id'],'start',{'manifest_revision':result['manifest_revision'],'command_id':'next'})
    job2 = runner.get(response['jobs'][0]['id'])
    svc.before_job(job2)
    stage = svc.assets.stage
    def cancel_after(*args):
        evidence = stage(*args)
        runner.cancel(job2.id)
        return evidence
    monkeypatch.setattr(svc.assets,'stage',cancel_after)
    with pytest.raises(module.PackageError): svc.before_scenario(job2)
    attempt = svc.get(result['package_id'])['rows'][1]['attempts'][0]
    assert not attempt['scenario_entered'] and attempt['file_delivery'][0]['status'] == 'verified'
    assert len(pushes) == 2


def test_accept_rechecks_frozen_local_bytes_and_upload_reservations(tmp_path, monkeypatch):
    from farm.task_assets import AssetStore, AssetError
    store = AssetStore(tmp_path/'bounded', max_file=8, max_total=16, max_count=2)
    one=store.begin('one'); two=store.begin('two')
    with pytest.raises(AssetError): store.begin('three')
    one.close(); two.close()
    assert not list(store.root.glob('*.partial'))
    svc, runner, sc, module = service(tmp_path,monkeypatch)
    meta=upload(svc.assets); p=asset_preview(svc,meta)
    (svc.assets.root/meta['id']).unlink()
    with pytest.raises(module.PackageError): accept(svc,p)
    assert not runner.jobs


def test_abandoned_uploads_count_against_quota_after_restart(tmp_path):
    from farm.task_assets import AssetStore, AssetError
    store=AssetStore(tmp_path/'assets',max_file=8,max_total=16,max_count=2)
    # A dead process may leave its own temporary bytes; a new process must count them.
    (store.root/('c'*32+'.partial')).write_bytes(b'123456789')
    with pytest.raises(AssetError): store.begin('next')


def test_upload_api_stream_limit_and_cleanup(tmp_path,monkeypatch):
    from fastapi import FastAPI
    from farm.api import task_assets as api
    from farm.task_assets import AssetStore
    from types import SimpleNamespace
    store=AssetStore(tmp_path/'assets',max_file=8,max_total=32,max_count=4)
    monkeypatch.setattr(api,'get_service',lambda:SimpleNamespace(assets=store))
    app=FastAPI(); app.include_router(api.router)
    import asyncio, json
    class Client:
        def get(self,path): return self.request('GET',path,b'')
        def post(self,path,content): return self.request('POST',path,content)
        def request(self,method,url,body):
            path, _, query = url.partition('?')
            async def invoke():
                messages=[]
                # Exercise multi-chunk streaming, including an oversized final chunk.
                chunks=iter([(body[:2],True),(body[2:],False)])
                async def receive():
                    chunk,more=next(chunks)
                    return {'type':'http.request','body':chunk,'more_body':more}
                async def send(message): messages.append(message)
                await app({'type':'http','asgi':{'version':'3.0'},'http_version':'1.1','method':method,
                    'scheme':'http','path':path,'raw_path':path.encode(),'query_string':query.encode(),
                    'root_path':'','headers':[], 'client':('test',1),'server':('test',80)},receive,send)
                data=b''.join(m.get('body',b'') for m in messages)
                return SimpleNamespace(status_code=messages[0]['status'],json=lambda:json.loads(data))
            return asyncio.run(invoke())
    client=Client()
    response=client.post('/api/task-assets?name=clip.mp4',content=b'hello')
    assert response.status_code==200 and response.json()['size']==5
    assert client.get('/api/task-assets').json()==[response.json()]
    assert client.post('/api/task-assets?name=../escape',content=b'x').status_code==400
    assert client.post('/api/task-assets?name=big.mp4',content=b'123456789').status_code==413
    assert len(client.get('/api/task-assets').json())==1
    assert not list(store.root.glob('*.partial'))


def test_worker_failed_transfer_retries_once_per_command_and_consumes_matching_paths(tmp_path,monkeypatch):
    from farm import adb
    svc,runner,sc,module=service(tmp_path,monkeypatch)
    first=upload(svc.assets,'one.mp4',b'first row')
    second=upload(svc.assets,'two.mp4',b'second row')
    p=svc.preview({'scenario':'sample','csv':'phone;file\nA;one.mp4\nA;two.mp4','delimiter':';',
        'mapping':{'phone':'serial','file':'file:text'},'assets':{'one.mp4':first['id'],'two.mp4':second['id']}})
    result=accept(svc,p)
    rr=importlib.import_module('farm.devices.runner')
    monkeypatch.setattr(rr.registry,'acquire',lambda *_:True)
    monkeypatch.setattr(rr.registry,'release',lambda *_:None)
    monkeypatch.setattr(rr.control,'clear_logcat',lambda *_:None)
    for name in ('_collect_failure_artifacts','_mark_failed_step','_record_failure'):
        monkeypatch.setattr(rr,name,lambda *a,**kw:None)
    runner.WORKER_IDLE=.001
    phone,pushes=fake_phone(tmp_path,monkeypatch)
    raw=adb.raw
    def fail(args,**kwargs):
        raw(args,**kwargs)
        raise adb.AdbError('timeout')
    monkeypatch.setattr(adb,'raw',fail)
    runner._worker('A',runner._queues['A'])
    detail=svc.get(result['package_id']); failed=detail['rows'][0]
    assert failed['status']=='failed' and failed['retry_eligible'] and not failed['attempts'][0]['scenario_entered']
    job=runner.get(result['jobs'][0]['id'])
    assert not any(job.params['text'] in line for line in job.lines)
    monkeypatch.setattr(adb,'raw',raw)
    request={'manifest_revision':result['manifest_revision'],'command_id':'retry-transfer'}
    retry=svc.command(result['package_id'],'retry-failed',request)
    assert svc.command(result['package_id'],'retry-failed',request)==retry
    runner._worker('A',runner._queues['A'])
    detail=svc.get(result['package_id']); assert detail['can_start']
    next_result=svc.command(result['package_id'],'start',{'manifest_revision':result['manifest_revision'],'command_id':'rest'})
    runner._worker('A',runner._queues['A'])
    for entry,content in zip((retry,next_result),(b'first row',b'second row')):
        job=runner.get(entry['jobs'][0]['id'])
        assert job.status=='passed' and any(job.params['text'] in line for line in job.lines)
        assert (phone/job.params['text'].removeprefix('/sdcard/')).read_bytes()==content
    detail=svc.get(result['package_id'])
    assert [len(row['attempts']) for row in detail['rows']]==[2,1]
    assert len(pushes)==3 and all(row['outcome_evidence']=='execution_completed' for row in detail['rows'])


def test_upload_id_collision_cannot_remove_existing_file(tmp_path,monkeypatch):
    from farm import task_assets
    from types import SimpleNamespace
    store=task_assets.AssetStore(tmp_path/'assets')
    existing=store.root/('d'*32); existing.write_bytes(b'existing')
    monkeypatch.setattr(task_assets.uuid,'uuid4',lambda:SimpleNamespace(hex='d'*32))
    item=store.begin('new.mp4'); item.write(b'new')
    with pytest.raises(FileExistsError): item.finish()
    assert existing.read_bytes()==b'existing'
