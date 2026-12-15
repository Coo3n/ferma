import threading
from types import SimpleNamespace

import pytest


def fixture(tmp_path):
    from farm.situation_teaching import TeachingService
    ctx = SimpleNamespace(_situation_owner='catalog', _situation_step_index=0,
                          _situation_step_uid='a'*32, _situation_app='com.demo',
                          _situation_leaf=SimpleNamespace(key='catalog', sha256='revision',
                              execution_recipe={'steps':[{'kind':'click','uid':'a'*32}]}))
    job = SimpleNamespace(id='job1', serial='fake', status='held', held_at=12.5,
                          scenario_key='catalog', held_kind='', _decided=threading.Event(),
                          _cancel=threading.Event(), _situation_context=ctx,
                          _scenario=ctx._situation_leaf, _situation_hold_miss='{"sel":[{"text":"Ready"}]}')
    calls=[];screen={'nodes':[{'text':'Offer','package':'com.demo'}], 'package':'com.demo',
                     'width':400, 'height':800, 'screenshot':'data:image/jpeg;base64,FAKE'}
    class Runner:
        jobs={'job1':job}
        _lock=threading.RLock()
        def teaching_continue(self, job_id, held_at, *, handled_branch=False,teaching_token=None):
            calls.append(('continue',handled_branch));job._decided.set();return True
    def act(serial, payload):
        calls.append(('action',payload['type']))
        screen['nodes']=[{'text':'Ready','package':'com.demo'}]
    def save(rule, **kw):
        calls.append(('save',rule['scope']))
        return {'saved':True,'rule':dict(rule,revision='new')}
    service=TeachingService(tmp_path,Runner(),inspect_fn=lambda serial:dict(screen),action_fn=act,save_fn=save)
    return service, job, calls, screen


def test_action_receipt_replay_never_repeats_gesture(tmp_path):
    service,job,calls,_=fixture(tmp_path)
    s=service.begin({'job_id':'job1','held_at':12.5,'command_id':'begin1'})
    body={'command_id':'act1','action':{'type':'swipe','x1':.5,'y1':.8,'x2':.5,'y2':.2}}
    assert service.action(s['id'],body)['status']=='completed'
    assert service.action(s['id'],body)['status']=='completed'
    assert calls==[('action','swipe')]
    assert service.get(s['id'])['receipts'][0]['status']=='completed'


def test_changed_hold_and_second_browser_cannot_take_lease(tmp_path):
    from farm.situation_teaching import TeachingConflict
    service,job,calls,_=fixture(tmp_path)
    s=service.begin({'job_id':'job1','held_at':12.5,'command_id':'first'})
    with pytest.raises(TeachingConflict):
        service.begin({'job_id':'job1','held_at':12.5,'command_id':'second'})
    job.held_at=13
    with pytest.raises(TeachingConflict):
        service.action(s['id'],{'command_id':'late','action':{'type':'key','name':'back'}})
    assert not calls


def test_save_continue_are_separate_and_show_is_not_replayed(tmp_path):
    service,job,calls,screen=fixture(tmp_path)
    s=service.begin({'job_id':'job1','held_at':12.5,'command_id':'first'})
    service.action(s['id'],{'command_id':'act','action':{'type':'key','name':'back'}})
    payload={'command_id':'finish','scope':'application','name':'Close offer',
             'when':{'any':[{'all':[{'text':'Offer'}],'none':[]}]},
             'expected':{'package':'com.demo','any':[{'all':[{'text':'Ready'}],'none':[]}]},
             'steps':[{'kind':'key','args':{'name':'back'}}]}
    assert service.finish(s['id'],payload)['saved']
    assert service.get(s['id'])['state']=='saved'
    assert calls==[('action','key'),('save','application')]
    assert service.continue_(s['id'],{'command_id':'continue'})['continued']
    assert service.continue_(s['id'],{'command_id':'continue'})['continued']
    assert calls==[('action','key'),('save','application'),('continue',False)]


def test_failed_action_cannot_finish_and_does_not_retry(tmp_path):
    from farm.situation_teaching import TeachingConflict
    service,job,calls,_=fixture(tmp_path)
    service.perform=lambda serial,payload: (_ for _ in ()).throw(RuntimeError('connection lost'))
    s=service.begin({'job_id':'job1','held_at':12.5,'command_id':'begin'})
    receipt=service.action(s['id'],{'command_id':'act','action':{'type':'swipe'}})
    assert receipt['status']=='unknown'
    assert service.action(s['id'],{'command_id':'act','action':{'type':'swipe'}})==receipt
    with pytest.raises(TeachingConflict):
        service.finish(s['id'],{'command_id':'finish'})


def test_unknown_branch_continues_after_branch_once(tmp_path):
    service,job,calls,screen=fixture(tmp_path)
    job.held_kind='branch_unknown'
    s=service.begin({'job_id':'job1','held_at':12.5,'command_id':'first'})
    service.action(s['id'],{'command_id':'act','action':{'type':'key','name':'back'}})
    service.finish(s['id'],{'command_id':'finish','scope':'application','name':'Handle new screen',
        'when':{'any':[{'all':[{'text':'Offer'}],'none':[]}]},
        'expected':{'package':'com.demo','any':[{'all':[{'text':'Ready'}],'none':[]}]},
        'steps':[{'kind':'key','args':{'name':'back'}}]})
    assert service.continue_(s['id'],{'command_id':'continue'})['continued']
    assert calls[-1]==('continue',True)


def test_failed_result_does_not_publish_memory(tmp_path):
    from farm.situation_teaching import TeachingConflict
    service,job,calls,screen=fixture(tmp_path)
    s=service.begin({'job_id':'job1','held_at':12.5,'command_id':'first'})
    service.action(s['id'],{'command_id':'act','action':{'type':'key','name':'back'}})
    with pytest.raises(TeachingConflict,match='результат'):
        service.finish(s['id'],{'command_id':'finish','scope':'application','name':'Not ready',
        'when':{'any':[{'all':[{'text':'Offer'}],'none':[]}]},
        'expected':{'package':'com.demo','any':[{'all':[{'text':'Never'}],'none':[]}]},
        'steps':[{'kind':'key','args':{'name':'back'}}]})
    assert not any(c[0]=='save' for c in calls)


@pytest.mark.parametrize('change',['episode','cancel'])
def test_queued_action_validates_episode_at_actual_lane_start(tmp_path,monkeypatch,change):
    import time
    from concurrent.futures import ThreadPoolExecutor
    from farm.api import screen as screen_api
    from farm.situation_teaching import _perform
    service,job,calls,_=fixture(tmp_path)
    service.perform=_perform
    lane=ThreadPoolExecutor(1)
    gate=threading.Event();occupied=threading.Event();hardware=[]
    monkeypatch.setattr(screen_api,'_lane',lambda serial:lane)
    monkeypatch.setattr(screen_api,'_require_online',lambda serial:None)
    monkeypatch.setitem(screen_api.ACTIONS,'key',lambda serial,payload:hardware.append(payload))
    s=service.begin({'job_id':'job1','held_at':12.5,'command_id':'begin'})
    lane.submit(lambda:(occupied.set(),gate.wait(2)))
    assert occupied.wait(1)
    outcome=[]
    thread=threading.Thread(target=lambda:outcome.append(service.action(s['id'],{'command_id':'queued','action':{'type':'key','name':'back'}})))
    thread.start()
    for _ in range(100):
        if service.get(s['id'])['receipts']:
            break
        time.sleep(.005)
    if change=='episode':
        job.held_at=13
    else:
        service.cancel(s['id'],{'command_id':'cancel'})
    gate.set();thread.join(2);lane.shutdown()
    assert not hardware
    assert outcome[0]['status']!='completed'


def test_restart_changes_in_flight_receipt_to_unknown_without_replay(tmp_path):
    import json
    from farm.situation_teaching import TeachingService
    service,job,calls,_=fixture(tmp_path)
    s=service.begin({'job_id':'job1','held_at':12.5,'command_id':'first'})
    service.action(s['id'],{'command_id':'act','action':{'type':'key','name':'back'}})
    path=tmp_path/(s['id']+'.json');saved=json.loads(path.read_text())
    saved['receipts'][0]['status']='running';path.write_text(json.dumps(saved))
    restored=TeachingService(tmp_path,service.runner,inspect_fn=service.inspect,action_fn=service.perform,save_fn=service.save)
    r=restored.action(s['id'],{'command_id':'act','action':{'type':'key','name':'back'}})
    assert r['status']=='unknown'
    assert calls==[('action','key')]


def test_begin_reserves_lease_during_ordered_capture_and_rechecks_episode(tmp_path,monkeypatch):
    from fastapi import HTTPException, Response
    from farm.api import screen as screen_api
    from farm import situation_teaching
    from farm.situation_teaching import TeachingConflict
    service,job,calls,screen=fixture(tmp_path)
    started=threading.Event();gate=threading.Event();errors=[]
    def inspect(serial):
        started.set();gate.wait(2);return dict(screen)
    service.inspect=inspect
    monkeypatch.setattr(situation_teaching,'_service',service)
    def begin():
        try: service.begin({'job_id':'job1','held_at':12.5,'command_id':'first'})
        except TeachingConflict as error: errors.append(error)
    worker=threading.Thread(target=begin);worker.start()
    assert started.wait(1)
    assert service.locked('fake')
    with pytest.raises(TeachingConflict):
        service.begin({'job_id':'job1','held_at':12.5,'command_id':'second'})
    with pytest.raises(HTTPException) as error:
        screen_api.action('fake',Response(),{'type':'key','name':'back'})
    assert error.value.status_code==409
    job.held_at=13;gate.set();worker.join(2)
    assert errors
    assert not service.locked('fake')
    assert not calls


def test_local_finish_rejects_changed_source_even_with_existing_uid(tmp_path,monkeypatch):
    from farm.situation_teaching import TeachingConflict
    from farm.recorder import save
    service,job,calls,screen=fixture(tmp_path)
    s=service.begin({'job_id':'job1','held_at':12.5,'command_id':'first'})
    service.action(s['id'],{'command_id':'act','action':{'type':'key','name':'back'}})
    service._default_save=True
    monkeypatch.setattr(save,'load_recipe',lambda key:{'code_sha256':'changed-in-other-tab','steps':[{'uid':'a'*32}]})
    with pytest.raises(TeachingConflict,match='изменился'):
        service.finish(s['id'],{'command_id':'finish','scope':'scenario','name':'Local fix',
            'when':{'any':[{'all':[{'text':'Offer'}],'none':[]}]},
            'expected':{'package':'com.demo','any':[{'all':[{'text':'Ready'}],'none':[]}]},
            'steps':[{'kind':'key','args':{'name':'back'}}]})
    assert not any(c[0]=='save' for c in calls)


def test_failed_capture_can_retry_same_command_without_stuck_lease(tmp_path):
    from farm.situation_teaching import TeachingConflict
    service,job,calls,screen=fixture(tmp_path)
    original=service.inspect
    service.inspect=lambda serial:(_ for _ in ()).throw(RuntimeError('capture unavailable'))
    payload={'job_id':'job1','held_at':12.5,'command_id':'same-begin'}
    with pytest.raises(TeachingConflict):
        service.begin(payload)
    assert not service.locked('fake')
    service.inspect=original
    assert service.begin(payload)['state']=='open'


def test_public_decisions_cannot_bypass_active_teaching_or_running_gesture(tmp_path):
    from farm.devices.runner import Runner
    service,job,calls,screen=fixture(tmp_path)
    actual=object.__new__(Runner);actual.jobs={job.id:job};actual._lock=threading.RLock()
    job.operator_actions=[];job.step_index=0;job.add_line=lambda message:None;job.target_patch=None
    service.runner=actual
    s=service.begin({'job_id':'job1','held_at':12.5,'command_id':'begin'})
    assert actual.decide(job.id,'retry',expected_held_at=12.5) is False
    assert actual.teaching_continue(job.id,12.5) is False
    started=threading.Event();gate=threading.Event();outcome=[]
    def perform(serial,action):started.set();gate.wait(2)
    service.perform=perform
    worker=threading.Thread(target=lambda:outcome.append(service.action(s['id'],{'command_id':'gesture','action':{'type':'key','name':'back'}})))
    worker.start();assert started.wait(1)
    assert actual.decide(job.id,'skip',expected_held_at=12.5) is False
    service.cancel(s['id'],{'command_id':'cancel'})
    assert actual.decide(job.id,'retry',expected_held_at=12.5) is False
    gate.set();worker.join(2)
    assert actual.decide(job.id,'retry',expected_held_at=12.5) is True


def test_active_lookup_exposes_only_exact_live_episode_without_claiming_lease(tmp_path):
    service, job, calls, _ = fixture(tmp_path)
    session = service.begin({'job_id':'job1','held_at':12.5,'command_id':'owner'})
    before = job._situation_lease
    assert service.active('job1',12.5) == {key:session[key] for key in ('id','serial','job_id','held_at','state')}
    assert service.active('job1',13) is None
    assert service.active('other-job',12.5) is None
    assert job._situation_lease == before
    assert calls == []
    job.held_at = 13
    assert service.active('job1',12.5) is None
