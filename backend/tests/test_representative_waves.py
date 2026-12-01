"""Representative admission through real TaskPackages; no devices or live probes."""
import copy
import json
from pathlib import Path
from types import SimpleNamespace
import pytest
from farm import compatibility_environment as env
from test_task_packages import service, payload
from test_task_package_waves import finish


def measured(version='100', observed_at=1000):
    return {'android':'13','api':33,'version_name':version,'version_code':version,
            'system_locale':'ru-RU','app_locale_override':'ru','language':'ru',
            'language_source':'android_app_override','status':'measured','observed_at':observed_at}


def heterogeneous(tmp_path, monkeypatch):
    svc, runner, sc, module = service(tmp_path, monkeypatch)
    recipe_dir = Path(sc.path).parent / 'sample_assets'; recipe_dir.mkdir()
    (recipe_dir / 'recipe.json').write_text(json.dumps({'steps':[{'kind':'launch_app','args':{'package':'com.example.app'}}]}))
    devices = {str(i): SimpleNamespace(name=str(i), serial=str(i), online=True, enabled=True, rest='', busy_job='', busy_action=False) for i in range(1,13)}
    monkeypatch.setattr(module.registry, 'get', devices.get)
    snapshots = {str(i): {'com.example.app':measured(str(100 if i<=6 else 100+i))} for i in range(1,13)}
    monkeypatch.setattr(env, 'current', lambda serial: copy.deepcopy(snapshots[serial]))
    monkeypatch.setattr(env, 'probe_many', lambda *_a, **_kw: pytest.fail('must not probe'))
    monkeypatch.setattr(module.time, 'time', lambda: 1000)
    p = svc.preview(payload('phone;text;count\n'+'\n'.join(f'{i};row-{i};1' for i in range(1,13))))
    request = {'preview_id':p['preview_id'],'preview_revision':p['preview_revision'],
               'trial_row_id':'1','rollout_mode':'waves','wave_size':5,'wave_selection':'representative'}
    return svc, runner, module, p, request, snapshots


@pytest.mark.parametrize('selection,first,known,jobs', [
    ('csv',['2','3','4','5','6'],1,12),
    ('representative',['7','8','9','10','11'],6,6),
])
def test_first_wave_selects_diversity_and_failure_stops_admission(tmp_path, monkeypatch, selection, first, known, jobs):
    svc, runner, module, p, request, snapshots = heterogeneous(tmp_path, monkeypatch)
    request['wave_selection']=selection
    plan = svc.plan(request)
    assert plan['first_wave_row_ids']==first
    assert (plan['known_total'],plan['known_selected'],plan['unknown_rows'])==(7,known,0)
    assert plan['warnings']
    snapshots.clear()
    p['rows'][6]['params_preview']['text']='tampered'
    accepted=svc.accept({**request,'command_id':'accept','plan_revision':plan['plan_revision']})
    pid=accepted['package_id']; revision=accepted['manifest_revision']
    manifest=svc.store.get(pid)[0]
    assert manifest['wave_plan']==plan
    assert [r['row_id'] for r in manifest['rows']]==[str(i) for i in range(1,13)]
    assert manifest['rows'][6]['params']['text']=='row-7'
    assert svc.get(pid)['wave_plan']==plan
    finish(svc,runner,accepted['jobs'][0])
    cmd={'manifest_revision':revision,'wave_index':1,'command_id':'first'}
    wave=svc.command(pid,'start',cmd)
    assert [j['task_row_id'] for j in wave['jobs']]==first
    assert svc.command(pid,'start',cmd)==wave
    with pytest.raises(module.PackageError):
        svc.command(pid,'start',{**cmd,'wave_index':2,'command_id':'early'})
    for job in wave['jobs']:
        finish(svc,runner,job,status='failed' if job['task_row_id']=='10' else 'passed')
    if selection=='csv':
        rest=svc.command(pid,'start',{**cmd,'wave_index':2,'command_id':'rest'})
        assert [j['task_row_id'] for j in rest['jobs']]==['7','8','9','10','11','12']
        for job in rest['jobs']:
            finish(svc,runner,job,status='failed' if job['task_row_id']=='10' else 'passed')
    else:
        assert svc.get(pid)['next_wave_row_ids']==['2','3','4','5','6','12']
        with pytest.raises(module.PackageError):
            svc.command(pid,'start',{**cmd,'wave_index':2,'command_id':'blocked'})
    assert len(runner.jobs)==jobs


@pytest.mark.parametrize('bad,reason', [
    ({'observed_at':699},'stale'), ({'observed_at':1001},'future'),
    ({'observed_at':float('nan')},'invalid'), ({'status':'partial'},'partial'),
    ({'language':None,'language_source':None,'app_locale_override':''},'invalid'),
    ({'extra':'untrusted'},'invalid'), ({'version_name':''},'incomplete'),
])
def test_unknown_cache_never_counts_as_known(bad, reason):
    from farm.wave_selection import capture_environment, build_plan
    recipe={'steps':[{'kind':'launch_app','args':{'package':'com.example.app'}}]}
    rows=[{'row_id':str(i),'serial':str(i),'params':{}} for i in range(1,8)]
    snapshot={**measured(),**bad}
    capture_environment(rows,recipe,1000,lambda _serial: {'com.example.app':snapshot})
    preview={'rows':rows,'created_at':1000,'preview_revision':'revision'}
    plan=build_plan(preview,'1','waves',5,'representative')
    assert plan['first_wave_row_ids']==['2','3','4','5','6']
    assert (plan['known_total'],plan['known_selected'],plan['unknown_rows'])==(0,0,7)
    assert rows[0]['environment']['apps'][0]['reason']==reason


def test_boundary_multiapp_and_unresolved_intent():
    from farm.wave_selection import capture_environment, build_plan
    def plan(steps, snapshots):
        rows=[{'row_id':'1','serial':'A','params':{}}]
        capture_environment(rows,{'steps':steps},1000,lambda _s:snapshots)
        return build_plan({'rows':rows,'created_at':1000,'preview_revision':'rev'},'1','waves',5,'representative')
    app={'kind':'launch_app','args':{'package':'com.example.app'}}
    assert plan([app],{'com.example.app':measured(observed_at=700)})['known_total']==1
    assert plan([app],{})['known_total']==0
    assert plan([app,{'kind':'launch_app','args':{'package':'com.example.other'}}],{'com.example.app':measured()})['known_total']==0
    assert plan([app,{'kind':'call','args':{'scenario':'child'}}],{'com.example.app':measured()})['known_total']==0
    assert plan([app,{'kind':'launch_app','param':'unknown','args':{}}],{'com.example.app':measured()})['known_total']==0


def test_manual_trial_plan_revision_and_preview_environment_are_bound(tmp_path, monkeypatch):
    svc, runner, module, p, request, snapshots = heterogeneous(tmp_path, monkeypatch)
    plan=svc.plan(request)
    other=svc.plan({**request,'trial_row_id':'10'})
    assert other['first_wave_row_ids']==['1','7','8','9','11']
    assert other['plan_revision']!=plan['plan_revision']
    assert svc.plan({**request,'wave_selection':'csv'})['plan_revision']!=plan['plan_revision']
    for change in ({'trial_row_id':'10'}, {'wave_selection':'csv'}, {'wave_size':4}):
        with pytest.raises(module.PackageError,match='План'):
            svc.accept({**request,**change,'plan_revision':plan['plan_revision'],'command_id':'wrong'})
    for change in ({'wave_selection':'random'},{'rollout_mode':'all'}, {'first_wave_row_ids':['2']}):
        with pytest.raises(module.PackageError): svc.plan({**request,**change})
    before=svc.previews[p['preview_id']]
    assert before['preview_revision']==module.digest({k:v for k,v in before.items() if k!='preview_revision'})
    changed=copy.deepcopy(before)
    changed['rows'][0]['environment']['apps'][0]['snapshot']['version_name']='changed'
    assert before['preview_revision']!=module.digest({k:v for k,v in changed.items() if k!='preview_revision'})
    assert not runner.jobs
    recipe=Path(module.config.SCENARIOS_DIR)/'sample_assets'/'recipe.json'
    recipe.write_text('{"steps":[]}')
    with pytest.raises(module.PackageError,match='Сценарий изменился'):
        svc.accept({**request,'command_id':'changed'})
    assert not runner.jobs


def test_small_packages_duplicate_serial_and_original_input_are_stable():
    from farm.wave_selection import capture_environment, build_plan
    recipe={'steps':[{'kind':'launch_app','args':{'package':'com.example.app'}}]}
    for size in range(1,7):
        rows=[{'row_id':str(i),'serial':'A','params':{'text':str(i)}} for i in range(1,size+1)]
        reads=[]
        def current(serial):
            reads.append(serial)
            return {'com.example.app':measured()}
        capture_environment(rows,recipe,1000,current)
        assert reads==['A']
        preview={'rows':rows,'created_at':1000,'preview_revision':'revision'}
        before=copy.deepcopy(preview)
        result=build_plan(preview,str(size),'waves',5,'representative')
        assert result['first_wave_row_ids']==[str(i) for i in range(1,size)]
        assert (result['known_total'],result['known_selected'],result['unknown_rows'])==(1,1,0)
        assert preview==before


@pytest.mark.parametrize('bad',[{'status':[]},{'version_code':'invalid'},{'android':' '},{'version_name':'unknown'}])
def test_malformed_measured_cache_is_not_coverage(bad):
    from farm.wave_selection import capture_environment, build_plan
    rows=[{'row_id':'1','serial':'A','params':{}}]
    capture_environment(rows,{'steps':[{'kind':'launch_app','args':{'package':'com.example.app'}}]},1000,
                        lambda _: {'com.example.app':{**measured(),**bad}})
    plan=build_plan({'rows':rows,'created_at':1000,'preview_revision':'revision'},'1','waves',5,'representative')
    assert plan['known_total']==0


def test_partial_static_wait_intent_cannot_claim_complete_combination():
    from farm.wave_selection import capture_environment, build_plan
    for selectors in ([{'packageName':'com.example.app'},{'packageName':'${dynamic}'}],
                      [{'packageName':f'com.example.app{i}'} for i in range(9)]):
        rows=[{'row_id':'1','serial':'A','params':{}}]
        recipe={'steps':[{'kind':'wait','args':{},'any':selectors}]}
        cache={selector['packageName']:measured() for selector in selectors}
        capture_environment(rows,recipe,1000,lambda _: cache)
        plan=build_plan({'rows':rows,'created_at':1000,'preview_revision':'revision'},'1','waves',5,'representative')
        assert plan['known_total']==0


def test_reordering_preserves_exact_account_file_and_retry_bindings(tmp_path, monkeypatch):
    from farm import accounts, scenarios
    from test_task_assets import upload
    svc, runner, module, _, request, _ = heterogeneous(tmp_path, monkeypatch)
    source=Path(module.config.SCENARIOS_DIR)/'sample.py'
    source.write_text(source.read_text().replace('ctx.log(ctx.params["text"])','ctx.account("vk")\n    ctx.log(ctx.params["text"])'))
    sc=scenarios._load_file(source)
    monkeypatch.setattr(scenarios,'get',lambda key: sc if key=='sample' else None)
    monkeypatch.setattr(accounts,'_items',[{'id':f'account-{i}','serial':str(i),'platform':'vk','status':'active'} for i in range(1,13)])
    meta=upload(svc.assets)
    data={'scenario':'sample','csv':'phone;account;file\n'+'\n'.join(f'{i};account-{i};clip.mp4' for i in range(1,13)),
          'delimiter':';','mapping':{'phone':'serial','account':'account_id','file':'file:text'},'assets':{'clip.mp4':meta['id']}}
    p=svc.preview(data)
    assert p['valid']
    original=copy.deepcopy(svc.previews[p['preview_id']]['rows'])
    request.update(preview_id=p['preview_id'],preview_revision=p['preview_revision'])
    accepted=svc.accept({**request,'command_id':'accept'})
    pid=accepted['package_id']; revision=accepted['manifest_revision']
    monkeypatch.setattr(svc.assets,'stage',lambda _s,attachment,_cancel:dict(attachment,status='verified'))
    finish(svc,runner,accepted['jobs'][0])
    cmd={'manifest_revision':revision,'command_id':'first','wave_index':1}
    wave=svc.command(pid,'start',cmd)
    assert [j['task_row_id'] for j in wave['jobs']]==['7','8','9','10','11']
    manifest=svc.store.get(pid)[0]
    for old,new in zip(original,manifest['rows']):
        for field in ('row_id','serial','account_id','account_bindings','params','files'):
            assert new[field]==old[field]
    for data in wave['jobs']:
        job=runner.get(data['id']); row=original[int(job.task_row_id)-1]
        assert (job.serial,job.params,job.account_bindings)==(row['serial'],row['params'],row['account_bindings'])
        assert row['files'][0]['sha256']==meta['sha256']
        assert row['params']['text']==row['files'][0]['remote_path']
        finish(svc,runner,data,status='failed' if job.task_row_id=='10' else 'passed',entered=job.task_row_id!='10')
    retry=svc.command(pid,'retry-failed',{'manifest_revision':revision,'command_id':'retry'})
    assert [j['task_row_id'] for j in retry['jobs']]==['10']
    assert svc.get(pid)['rows'][9]['attempts'][-1]['wave_index']==1
    finish(svc,runner,retry['jobs'][0])
    assert svc.get(pid)['next_wave_row_ids']==['2','3','4','5','6','12']
    assert svc.command(pid,'start',cmd)==wave


@pytest.mark.parametrize('step',[
    {'kind':'shell','args':{'cmd':'am start ...'}},
    {'kind':'open_url','args':{'url':'https://example.com'}},
    {'kind':'ensure_app','args':{'package':'com.example.other'}},
    {'kind':'future_dynamic_step','args':{}},
])
def test_unsupported_app_intent_remains_unknown(step):
    from farm.wave_selection import capture_environment, build_plan
    rows=[{'row_id':'1','serial':'A','params':{}}]
    recipe={'steps':[{'kind':'launch_app','args':{'package':'com.example.app'}},step]}
    capture_environment(rows,recipe,1000,lambda _: {'com.example.app':measured()})
    assert build_plan({'rows':rows,'created_at':1000,'preview_revision':'revision'},'1','waves',5,'representative')['known_total']==0


@pytest.mark.parametrize('trial_row_id',[[], {}, None])
def test_invalid_trial_type_is_a_package_validation_error(tmp_path, monkeypatch, trial_row_id):
    svc, runner, module, _, request, _ = heterogeneous(tmp_path, monkeypatch)
    with pytest.raises(module.PackageError,match='Выберите строку'):
        svc.plan({**request,'trial_row_id':trial_row_id})
    assert not runner.jobs


@pytest.mark.parametrize('field,value',[
    ('preview_id',[]),('preview_id',{}),('preview_id',None),
    ('rollout_mode',[]),('wave_selection',{}),('wave_size',[]),
])
def test_invalid_plan_field_types_are_package_validation_errors(tmp_path, monkeypatch, field, value):
    svc, runner, module, _, request, _ = heterogeneous(tmp_path, monkeypatch)
    with pytest.raises(module.PackageError):
        svc.plan({**request,field:value})
    assert not runner.jobs
