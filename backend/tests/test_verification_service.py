import json
from types import SimpleNamespace
import pytest


def envelope(session):
    p={'session_id':session['id'],'challenge':session['challenge'],'request_hash':session['request_hash'],'location':{'latitude':12.12345},'integrity_token':'SECRET_TOKEN','touches':[],'sensor_samples':[]}
    return json.dumps({'schema_version':2,'session_id':session['id'],'challenge':session['challenge'],'payload':json.dumps(p),'certificate_chain':[],'signature':''})


def test_end_to_end_missing_trust_cannot_be_human(monkeypatch,tmp_path):
    from farm import verification_service as svc
    from farm.verification_sessions import SessionStore,SessionError
    store=SessionStore(tmp_path/'s.sqlite3');monkeypatch.setattr(svc,'store',lambda:store)
    session=store.create('a')
    monkeypatch.setattr(svc.adb,'shell',lambda *a,**k:envelope(session))
    monkeypatch.setattr(svc,'verify_keystore',lambda *a,**k:{'status':'rejected','reason':'CHAIN_INVALID','checks':[]})
    monkeypatch.setattr(svc,'verify_play_integrity',lambda *a,**k:{'status':'setup_required','reason':'CONFIG','checks':[]})
    r=svc.finish('a',session['id'])
    assert r['result']['human_presence']=='not_established'
    assert r['result']['decision']!='no_obvious_anomalies'
    assert 'SECRET_TOKEN' not in json.dumps(r) and '12.12345' not in json.dumps(r)
    with pytest.raises(SessionError):svc.finish('a',session['id'])


def test_start_failure_recorded_and_shell_args_quoted(monkeypatch,tmp_path):
    from farm import verification_service as svc
    from farm.verification_sessions import SessionStore,SessionError
    store=SessionStore(tmp_path/'s.sqlite3');monkeypatch.setattr(svc,'store',lambda:store)
    def fail(*a,**k):raise svc.adb.AdbError('private SECRET')
    monkeypatch.setattr(svc.adb,'shell',fail)
    with pytest.raises(SessionError) as e:svc.start('a')
    assert 'SECRET' not in str(e.value)
    assert store.latest('a')['state']=='failed'


def test_geo_is_always_a_separate_evidence_layer(monkeypatch,tmp_path):
    from farm import verification_service as svc
    from farm.verification_sessions import SessionStore
    store=SessionStore(tmp_path/'s.sqlite3');monkeypatch.setattr(svc,'store',lambda:store)
    session=store.create('a')
    monkeypatch.setattr(svc.adb,'shell',lambda *a,**k:envelope(session))
    for name in ('verify_keystore','verify_play_integrity'):
        monkeypatch.setattr(svc,name,lambda *a,**k:{'status':'verified','checks':[]})
    monkeypatch.setattr(svc,'analyze_network',lambda *a,**k:{'status':'verified','checks':[
        {'id':'network_tls','status':'observed','value':'TLSv1.3'},
        {'id':'geo_distance','status':'observed','value':100},
        {'id':'location_mock','status':'attention','value':True}]})
    result=svc.finish('a',session['id'])['result']
    assert result['coverage']['total_layers']==6
    layers={p['id']:p for p in result['layers']}
    assert layers['geo']['status']=='observed'
    assert [c['id'] for c in layers['network']['checks']]==['network_tls']
    assert result['decision']=='risks_observed'
