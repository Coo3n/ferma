"""Fleet contracts: a bounded queue, cancellation and honest per-device outcomes."""
from concurrent.futures import ThreadPoolExecutor
from threading import Event
from types import SimpleNamespace
import time
import pytest
from fastapi import HTTPException
from farm import device_diagnostics
from farm.capability_history import HistoryStore


def manager_type():
    from farm import fleet_diagnostics
    return fleet_diagnostics.FleetDiagnostics


def devices(*serials):
    return [SimpleNamespace(serial=s, name='Phone '+s, online=s!='offline', enabled=False) for s in serials]


def wait_done(manager, job_id):
    end=time.monotonic()+3
    while time.monotonic()<end:
        data=manager.get(job_id)
        if data['status'] in {'completed','cancelled'}: return data
        time.sleep(.005)
    pytest.fail('Batch did not finish')


def report():
    return {'checked_at':'2026-12-01T10:00:00Z','status':'partial',
            'summary':{'measured':1,'total':2,'unknown':1,'attention':0,'setup_required':0},
            'history':{'saved':True,'report_id':17}}


def test_duplicate_start_and_cancel_leave_current_read_finish():
    entered,release=Event(),Event();calls=[]
    def run(serial):
        calls.append(serial);entered.set();assert release.wait(3);return report()
    manager=manager_type()(lambda:devices('a','b','offline'),run)
    first=manager.start();assert entered.wait(1)
    try:
        with ThreadPoolExecutor(max_workers=4) as pool:
            futures=[pool.submit(manager.start) for _ in range(4)]
            for future in futures:
                with pytest.raises(HTTPException) as exc:future.result()
                assert exc.value.status_code==409
        cancelled=manager.cancel(first['id'])
        assert cancelled['status']=='cancelling'
        assert [x['status'] for x in cancelled['devices']]==['running','cancelled','skipped']
    finally:release.set()
    done=wait_done(manager,first['id'])
    assert done['status']=='cancelled'
    assert calls==['a']
    assert done['counts']=={'queued':0,'running':0,'completed':1,'error':0,'skipped':1,'cancelled':1}
    assert done['devices'][0]['report_id']==17
    assert done['devices'][1]['report_id'] is None
    assert done['devices'][2]['error_code']=='offline'


def test_reads_persist_per_phone_and_errors_never_reuse_previous_success(monkeypatch,tmp_path):
    from farm.api import device_diagnostics as endpoint
    registry={d.serial:d for d in devices('a','failed','offline')}
    monkeypatch.setattr(endpoint.registry,'get',registry.get)
    store=HistoryStore(tmp_path/'history.sqlite3')
    monkeypatch.setattr(device_diagnostics,'history_store',lambda:store)
    old=store.append('failed',device_diagnostics.build({},{}))
    def collect(serial):
        if serial=='failed':raise device_diagnostics.capabilities.CapabilityError('SECRET')
        return device_diagnostics.build({}, {})
    monkeypatch.setattr(device_diagnostics,'collect',collect)
    manager=manager_type()(lambda:list(registry.values()),endpoint.diagnose)
    job=wait_done(manager,manager.start()['id'])
    rows={x['serial']:x for x in job['devices']}
    assert rows['a']['status']=='completed'
    assert store.list('a')[0]['id']==rows['a']['report_id']
    assert rows['failed']['status']=='error' and rows['failed']['report_id'] is None
    assert rows['failed']['error_code']=='read_error'
    assert store.list('failed')[0]['error_code']=='read_error'
    assert store.list('failed')[1]['id']==old['id']
    assert rows['offline']['status']=='skipped' and store.list('offline')==[]
    assert 'SECRET' not in str(job)


def test_snapshot_is_immutable_history_bounded_and_limit_is_explicit():
    collection=devices('a','offline')
    manager=manager_type()(lambda:collection,lambda serial:report())
    original=wait_done(manager,manager.start()['id'])
    collection[0].name='Changed';collection.append(devices('new')[0])
    original['devices'][0]['name']='Tampered'
    assert manager.get(original['id'])['devices'][0]['name']=='Phone a'
    assert len(manager.get(original['id'])['devices'])==2
    for _ in range(3):wait_done(manager,manager.start()['id'])
    with pytest.raises(HTTPException) as exc:manager.get(original['id'])
    assert exc.value.status_code==404
    over=manager_type()(lambda:devices(*map(str,range(501))),lambda s:report())
    with pytest.raises(HTTPException) as exc:over.start()
    assert exc.value.status_code==422


def test_busy_and_disconnect_are_distinct_from_measurement_and_empty_scope_finishes():
    def diagnose(serial):
        raise HTTPException({'busy':429,'gone':404,'offline_later':409}[serial],'SECRET')
    manager=manager_type()(lambda:devices('busy','gone','offline_later'),diagnose)
    job=wait_done(manager,manager.start()['id'])
    assert [r['error_code'] for r in job['devices']]==['busy','not_found','offline']
    assert all(r['report_id'] is None for r in job['devices'])
    assert 'SECRET' not in str(job)
    empty=manager_type()(lambda:[],diagnose)
    assert wait_done(empty,empty.start()['id'])['counts']['completed']==0
