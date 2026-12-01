import json
from concurrent.futures import ThreadPoolExecutor
import pytest


def test_sessions_bound_to_device_expire_and_consume_once(tmp_path):
    from farm.verification_sessions import SessionStore, SessionError
    store=SessionStore(tmp_path/'sessions.sqlite3');s=store.create('one',now=1000)
    assert s['expires_at']==1300 and len(s['challenge'])>=43
    with pytest.raises(SessionError):store.claim('two',s['id'],s['challenge'],now=1001)
    assert store.claim('one',s['id'],s['challenge'],now=1002)['state']=='processing'
    with pytest.raises(SessionError):store.claim('one',s['id'],s['challenge'],now=1003)
    old=store.create('one',now=2000)
    with pytest.raises(SessionError):store.claim('one',old['id'],old['challenge'],now=2301)


def test_claim_atomic_and_new_session_invalidates_previous(tmp_path):
    from farm.verification_sessions import SessionStore, SessionError
    store=SessionStore(tmp_path/'sessions.sqlite3');first=store.create('a',now=1000);s=store.create('a',now=1001)
    with pytest.raises(SessionError):store.claim('a',first['id'],first['challenge'],now=1002)
    def run(_):
        try:store.claim('a',s['id'],s['challenge'],now=1002);return True
        except SessionError:return False
    with ThreadPoolExecutor(max_workers=4) as pool: assert sum(pool.map(run,range(4)))==1
    store.finish('a',s['id'],{'human_presence':'not_established','checks':[]},now=1003)
    assert store.latest('a',now=1004)['result']['human_presence']=='not_established'


def test_malformed_envelopes_do_not_parse_as_attested():
    from farm.verification_sessions import parse_envelope, SessionError
    for data in ['[]','{"schema_version":1}','{"schema_version":2,"payload":"NaN"}','x'*524289]:
        with pytest.raises(SessionError):parse_envelope(data)
    payload=json.dumps({'session_id':'s','challenge':'a'*43})
    envelope={'schema_version':2,'session_id':'s','challenge':'a'*43,'payload':payload,'certificate_chain':[],'signature':''}
    parsed,evidence=parse_envelope(json.dumps(envelope));assert evidence['session_id']=='s'
    envelope['payload']='{"session_id":"different","challenge":"c"}'
    with pytest.raises(SessionError):parse_envelope(json.dumps(envelope))

@pytest.mark.parametrize('challenge',['я','é'*43,'a'*42,'a'*44,'a'*42+'!'])
def test_invalid_challenge_is_rejected_at_envelope_boundary(challenge):
    from farm.verification_sessions import parse_envelope,SessionError
    payload={'session_id':'s','challenge':challenge}
    envelope={'schema_version':2,**payload,'payload':json.dumps(payload),'certificate_chain':[],'signature':''}
    with pytest.raises(SessionError):parse_envelope(json.dumps(envelope))

def test_claim_unicode_challenge_is_a_normal_rejection(tmp_path):
    from farm.verification_sessions import SessionStore,SessionError
    store=SessionStore(tmp_path/'sessions.sqlite3');session=store.create('one',now=1000)
    with pytest.raises(SessionError):store.claim('one',session['id'],'я',now=1001)
    assert store.get('one',session['id'],now=1001)['state']=='pending'
