"""Local forged evidence only: no ADB, credentials, or live integrity services."""
import json
import pytest
from farm import verification_service as svc
from farm.interaction_analysis import analyze
from farm.verification_sessions import SessionStore, SessionError, parse_envelope


def telemetry():
    touches=[]
    for start in (1100, 2100):
        for offset, action in ((0,0),(50,2),(100,2),(150,2),(200,1)):
            t=start+offset
            touches.append(dict(event_time_ms=t,event_elapsed_ns=t*1000000,action=action,
                x=20+offset,y=30,pressure=.5,size=.2,source=4098,tool_type=1,flags=0,pointer_count=1))
    return {'capture_start_elapsed_ns':1000000000,'capture_end_elapsed_ns':4000000000,
        'session_elapsed_ms':3000,'touches':touches,
        'sensor_samples':[{'type':kind,'timestamp_ns':1000000000+i*100000000,'values':vec}
            for i in range(30) for kind,vec in ((1,[0,0,9.81]),(4,[0,.2,0]))]}


def finish_local(monkeypatch,tmp_path,data,trust='verified'):
    store=SessionStore(tmp_path/'s.sqlite3')
    monkeypatch.setattr(svc,'store',lambda:store)
    monkeypatch.setattr(svc.time,'time',lambda:1005)
    session=store.create('a',now=1000)
    payload={**data,'session_id':session['id'],'challenge':session['challenge'],'request_hash':session['request_hash']}
    envelope={'schema_version':2,'session_id':session['id'],'challenge':session['challenge'],
        'payload':json.dumps(payload),'certificate_chain':[],'signature':''}
    monkeypatch.setattr(svc.adb,'shell',lambda *a,**k:json.dumps(envelope))
    # Only external verifiers are substituted. Session, parsing, analysis and decision are real.
    monkeypatch.setattr(svc,'verify_keystore',lambda *a,**k:{'status':trust,'reason':'LOCAL_FIXTURE','checks':[]})
    monkeypatch.setattr(svc,'verify_play_integrity',lambda *a,**k:{'status':'verified','checks':[]})
    monkeypatch.setattr(svc,'analyze_network',lambda *a,**k:{'status':'verified','checks':[
        {'id':'network_tls','status':'observed','value':'TLSv1.3'},
        {'id':'geo_distance','status':'observed','value':0},
        {'id':'location_mock','status':'observed','value':False}]})
    return svc.finish('a',session['id'])['result']


@pytest.mark.parametrize('trust',['rejected','unavailable','setup_required'])
def test_unauthenticated_device_claims_do_not_count_as_completed(monkeypatch,tmp_path,trust):
    result=finish_local(monkeypatch,tmp_path,telemetry(),trust)
    layers={p['id']:p for p in result['layers']}
    for name in ('interaction','sensors','geo'):
        assert layers[name]['status'] not in ('observed','verified')
        assert not any(c['status']=='observed' for c in layers[name]['checks'])
    assert layers['network']['status']=='verified', 'independently signed receipt remains independent'
    assert result['coverage']['completed_layers']==2
    assert result['decision']!='no_obvious_anomalies'


@pytest.mark.parametrize('attack',['stale_touches','stale_sensors','future_touches','long_window','missing_window','contradictory_clock'])
def test_fresh_signature_does_not_promote_invalid_capture(monkeypatch,tmp_path,attack):
    data=telemetry()
    if attack=='stale_touches':
        for r in data['touches']:r['event_elapsed_ns']-=1000000000
    elif attack=='stale_sensors':
        for r in data['sensor_samples']:r['timestamp_ns']-=1000000000
    elif attack=='future_touches':
        for r in data['touches']:r['event_elapsed_ns']+=4000000000
    elif attack=='long_window':data['capture_end_elapsed_ns']=60000000000;data['session_elapsed_ms']=59000
    elif attack=='missing_window':
        for k in ('capture_start_elapsed_ns','capture_end_elapsed_ns','session_elapsed_ms'):data.pop(k)
    else:data['touches'][1]['event_elapsed_ns']=1000000000
    result=finish_local(monkeypatch,tmp_path,data)
    assert result['decision']!='no_obvious_anomalies'
    layers={p['id']:p for p in result['layers']}
    assert layers['interaction']['status']!='observed' or layers['sensors']['status']!='observed'


def test_nested_down_cannot_be_silently_discarded_into_clean_gestures():
    data=telemetry();data['touches'].insert(2,{**data['touches'][1],'action':0})
    rows=analyze(data)
    assert any(r['status']=='attention' for r in rows)
    assert next(r for r in rows if r['id']=='complete_gestures')['value'] is None


@pytest.mark.parametrize('raw',['{"duplicate":1,"duplicate":2}','{"number":NaN}','{"nested":'+('['*1100)+(']'*1100)+'}'])
def test_nested_invalid_payload_is_rejected(raw):
    outer={'schema_version':2,'session_id':'s','challenge':'a'*43,'payload':raw,'certificate_chain':[],'signature':''}
    with pytest.raises(SessionError):parse_envelope(json.dumps(outer))


def test_unrelated_sensor_stream_cannot_bridge_touch_motion_gap(monkeypatch,tmp_path):
    data=telemetry()
    # Accel/gyro end at 3.9 s. Touches are at 4.1–5.3 s; magnetometer spans both.
    data['capture_end_elapsed_ns']=6000000000;data['session_elapsed_ms']=5000
    for r in data['touches']:
        r['event_time_ms']+=3000;r['event_elapsed_ns']+=3000000000
    data['sensor_samples'] += [{'type':2,'timestamp_ns':t,'values':[1,1,1]} for t in (1000000000,5900000000)]
    result=finish_local(monkeypatch,tmp_path,data)
    sensors=next(p for p in result['layers'] if p['id']=='sensors')
    assert sensors['status']!='observed'
    assert result['decision']=='insufficient_evidence'


def test_untrusted_warning_and_values_remain_visible(monkeypatch,tmp_path):
    data=telemetry();data['touches'][0]['flags']=1
    result=finish_local(monkeypatch,tmp_path,data,'unavailable')
    rows={c['id']:c for p in result['layers'] for c in p['checks']}
    assert rows['touch_events']['value']==10
    assert rows['touch_events']['status']=='unknown'
    assert rows['touch_obscured']['status']=='attention'
    assert result['decision']=='risks_observed'


@pytest.mark.parametrize('attack',['request_hash','session_id','challenge'])
def test_cross_session_envelope_cannot_consume_pending_session(monkeypatch,tmp_path,attack):
    store=SessionStore(tmp_path/'s.sqlite3');monkeypatch.setattr(svc,'store',lambda:store)
    current=store.create('a');other=store.create('b')
    data={**telemetry(),'session_id':current['id'],'challenge':current['challenge'],'request_hash':current['request_hash']}
    data[attack]=other['id' if attack=='session_id' else attack]
    envelope={'schema_version':2,'session_id':data['session_id'],'challenge':data['challenge'],
              'payload':json.dumps(data),'certificate_chain':[],'signature':''}
    monkeypatch.setattr(svc.adb,'shell',lambda *a,**k:json.dumps(envelope))
    with pytest.raises(SessionError):svc.finish('a',current['id'])
    assert store.get('a',current['id'])['state']=='pending'


def test_consistent_local_fixture_still_produces_descriptive_result(monkeypatch,tmp_path):
    result=finish_local(monkeypatch,tmp_path,telemetry())
    assert result['decision']=='no_obvious_anomalies'
    assert result['human_presence']=='not_established'
    assert result['coverage']['completed_layers']==6


@pytest.mark.parametrize('version',[None,1,'3',True,3.0,2])
def test_old_policy_result_requires_recheck_without_rewriting_history(monkeypatch,tmp_path,version):
    store=SessionStore(tmp_path/'s.sqlite3');monkeypatch.setattr(svc,'store',lambda:store)
    session=store.create('a');store.claim('a',session['id'],session['challenge'])
    historical={'decision':'no_obvious_anomalies','authenticated_telemetry':True,
        'coverage':{'completed_layers':6,'total_layers':6,'attention':1},
        'layers':[{'id':'interaction','status':'observed','checks':[{'id':'warning','status':'attention','value':True}]}]}
    if version is not None:historical['policy_version']=version
    store.finish('a',session['id'],historical)
    original=store.get('a',session['id'])
    public=svc.public_session(original)['result']
    latest=svc.latest('a')['session']['result']
    for result in (public,latest):
        assert result.get('requires_recheck') is True
        assert result['decision']=='insufficient_evidence'
        assert result['authenticated_telemetry'] is False
        assert result['historical_decision']=='no_obvious_anomalies'
        assert result['coverage']['completed_layers']==0
        assert result['layers'][0]['checks'][0]['status']=='attention'
    assert original['result']==historical, 'rendering must not mutate its argument'
    assert store.get('a',session['id'])['result']==historical, 'reading must not rewrite SQLite history'


def test_current_policy_result_remains_current_on_read(monkeypatch,tmp_path):
    store=SessionStore(tmp_path/'s.sqlite3');monkeypatch.setattr(svc,'store',lambda:store)
    session=store.create('a');store.claim('a',session['id'],session['challenge'])
    result={'policy_version':svc.POLICY_VERSION,'decision':'no_obvious_anomalies','authenticated_telemetry':True,
            'coverage':{'completed_layers':6,'total_layers':6},'layers':[]}
    store.finish('a',session['id'],result)
    public=svc.latest('a')['session']['result']
    assert public.get('requires_recheck') is False
    assert public['decision']=='no_obvious_anomalies'
    assert public['authenticated_telemetry'] is True
    assert public['coverage']['completed_layers']==6
    assert 'historical_decision' not in public
    assert store.get('a',session['id'])['result']==result


def test_new_verification_records_current_policy(monkeypatch,tmp_path):
    result=finish_local(monkeypatch,tmp_path,telemetry())
    assert result.get('policy_version')==svc.POLICY_VERSION
    assert result.get('requires_recheck') is False
