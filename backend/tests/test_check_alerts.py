"""Feed projection only; no ADB, service network, signed material or secrets."""
import asyncio
from datetime import datetime, timezone
import json
from types import SimpleNamespace

import pytest
from fastapi import FastAPI

from farm import check_alerts as feed, config, verification_service as svc, service_outcomes
from farm.api import fleet_diagnostics as api
from farm.devices.registry import Registry, Device

NOW = 1_800_000_000


@pytest.fixture(autouse=True)
def lab(monkeypatch, tmp_path):
    monkeypatch.setattr(config, 'DATA_DIR', tmp_path)
    clock = [NOW]
    monkeypatch.setattr(feed, 'time', SimpleNamespace(time=lambda: clock[0]))
    phones = Registry()
    for serial in ('demo-a','demo-b'):
        phones._devices[serial] = Device(serial=serial, state='device')
    monkeypatch.setattr(feed, 'registry', phones)
    monkeypatch.setattr(svc.adb, 'shell', lambda *a, **k: pytest.fail('must not inspect any phone'))
    return clock


def request(body=None, *, content_type=b'application/json', query=b''):
    app = FastAPI()
    app.include_router(api.router)
    async def perform():
        messages = []
        async def receive():
            return {'type':'http.request', 'body':body or b'', 'more_body':False}
        async def send(message):
            messages.append(message)
        await app({'type':'http', 'asgi':{'version':'3.0'}, 'http_version':'1.1',
                   'method':'GET' if body is None else 'POST',
                   'path':'/api/diagnostics/check-alerts'+('' if body is None else '/qa'),
                   'scheme':'http', 'query_string':query, 'headers':[(b'content-type',content_type)],
                   'client':('127.0.0.1',1), 'server':('localhost',80)}, receive, send)
        return messages[0]['status'], json.loads(b''.join(m.get('body',b'') for m in messages))
    return asyncio.run(perform())


def save(result, serial='demo-a'):
    db=svc.store()
    session=db.create(serial,now=NOW-30)
    db.claim(serial,session['id'],session['challenge'],now=NOW-25)
    db.finish(serial, session['id'], result, now=NOW-20)
    return session


def test_disjoint_sources_and_no_sensitive_data(lab):
    result={'policy_version':svc.POLICY_VERSION, 'decision':'risks_observed',
            'layers':[{'id':'keystore','status':'rejected','reason':'PRIVATE'}]}
    session=save(result)
    when=datetime.fromtimestamp(NOW-45, timezone.utc)
    event=service_outcomes.OutcomeEvent(outcome='deny', decided_at=when, job_id='PRIVATE_JOB')
    service_outcomes.outcome_store().add('demo-a',[event],now=when)
    status, posted=request(b'{"serial":"demo-a","check":"app_integrity","status":"passed"}')
    assert status==200 and posted['item']['source']=='qa'
    status, data=request()
    assert status==200
    assert data['counts']=={'rejected':2,'unavailable':0,'passed':1,'expired':0}
    assert [i['source'] for i in data['items']]==['device_lab','service_qa','qa']
    assert {'serial','id','check','source','status','checked_at','expires_at'}==set(data['items'][0])
    assert not any(key in json.dumps(data) for key in ('PRIVATE',session['id'],session['challenge']))
    assert svc.store().latest('demo-a',now=NOW)['result']==result


def test_qa_ingestion_and_dedup_without_extending_ttl(lab):
    first=feed.submit('demo-a','request_signature','rejected')
    lab[0]+=30
    second=feed.submit('demo-a','request_signature','rejected')
    assert second['duplicate'] and first['item']==second['item']
    assert feed.overview()['items']==[first['item']]
    lab[0]=NOW+feed.TTL
    assert feed.overview()['items'][0]['status']=='expired'
    updated=feed.submit('demo-a','request_signature','passed')
    assert not updated['duplicate'] and updated['item']['id']!=first['item']['id']
    assert feed.overview()['items']==[updated['item']]


def test_health_and_alert_states_are_not_inferred_from_heuristics(lab):
    result={'policy_version':svc.POLICY_VERSION,'decision':'risks_observed',
            'layers':[{'id':'network','status':'unavailable'}]}
    save(result)
    assert feed.overview()['items'][0]['status']=='unavailable'
    save({**result,'policy_version':0,'layers':[{'status':'rejected'}]})
    assert feed.overview()['items'][0]['status']=='unavailable'
    save({**result,'decision':'no_obvious_anomalies','authenticated_telemetry':True,
          'layers':[{'id':'keystore','status':'verified'}]})
    assert feed.overview()['items'][0]['status']=='unavailable'
    save({**result,'decision':'no_obvious_anomalies','authenticated_telemetry':True,
          'layers':[{'id':k,'status':'verified' if k in ('keystore','play') else 'observed'}
                    for k in feed.SESSION_LAYERS]})
    assert feed.overview()['items'][0]['status']=='passed'
    save({**result,'layers':[{'id':'play','status':'rejected'}]})
    svc.store().create('demo-a',now=NOW)
    assert feed.overview()['items'][0]['status']=='rejected'
    lab[0]+=301
    assert feed.overview()['items'][0]['status']=='expired'


def test_rate_and_input_limits(lab):
    body=b'{"serial":"demo-a","check":"publish","status":"rejected"}'
    for i in range(6):
        assert request(body if i%2==0 else body.replace(b'rejected',b'passed'))[0]==200
    assert request(body)[0]==429
    assert request(body.replace(b'publish', b'upload'))[0]==200
    lab[0]+=60
    assert request(body)[0]==200
    assert request(body+b' '*600)[0]==413
    assert request(body,content_type=b'text/plain')[0]==415
    assert request(body,query=b'key=PRIVATE')[0]==400


@pytest.mark.parametrize('bad', [
    b'{"serial":"demo-a","check":"publish","status":"rejected","token":"PRIVATE"}',
    b'{"serial":"demo-a","check":"PRIVATE","status":"rejected"}',
    b'{"serial":"demo-a","check":"device_session","status":"passed"}',
    b'{"serial":"demo-a","check":"login","status":"passed","source":"device_lab"}',
    b'{"serial":"demo-a","check":"login","status":"passed","status":"PRIVATE"}',
    b'{"serial":"demo-a","check":"login","status":["PRIVATE"]}',
    b'{"serial":"demo-a","check":"login","status":"expired"}',
    b'PRIVATE', b'\xff'
])
def test_bad_input_never_persisted_or_echoed(bad):
    status,data=request(bad)
    assert status==400 and 'токены' in data['detail'] and 'PRIVATE' not in str(data)
    assert not feed._path().exists()


def test_visibility_order_and_limit(monkeypatch):
    assert request(b'{"serial":"missing","check":"sync","status":"passed"}')[0]==404
    for i,name in enumerate(sorted(feed.QA_CHECKS)):
        feed.submit('demo-a',name,'rejected' if i==0 else 'passed')
    feed.submit('demo-b','login','unavailable')
    monkeypatch.setattr(feed, 'MAX_ITEMS', 2)
    data=feed.overview()
    assert data['truncated'] and [i['status'] for i in data['items']]==['rejected','unavailable']
    del feed.registry._devices['demo-a']
    assert len(feed.overview()['items'])==1
