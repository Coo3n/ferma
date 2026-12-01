import base64
import copy
import pytest
from farm import play_integrity_verifier as pi

DIGEST = 'ab' * 32
NOW = 1_800_000_100_000

@pytest.fixture
def configured(monkeypatch):
    monkeypatch.setenv('FARM_INTEGRITY_PACKAGE', 'dev.farmlab.probe')
    monkeypatch.setenv('FARM_INTEGRITY_CERT_SHA256', DIGEST)
    monkeypatch.setenv('FARM_INTEGRITY_CLOUD_PROJECT', '123456789')
    data = {'tokenPayloadExternal': {
        'requestDetails': {'requestPackageName': 'dev.farmlab.probe', 'requestHash': 'hash', 'timestampMillis': str(NOW-1000)},
        'appIntegrity': {'appRecognitionVerdict': 'PLAY_RECOGNIZED', 'packageName': 'dev.farmlab.probe', 'certificateSha256Digest': [base64.urlsafe_b64encode(bytes.fromhex(DIGEST)).decode().rstrip('=')]},
        'accountDetails': {'appLicensingVerdict': 'LICENSED'},
        'deviceIntegrity': {'deviceRecognitionVerdict': ['MEETS_DEVICE_INTEGRITY']}}}
    monkeypatch.setattr(pi, '_decode_google', lambda *args: copy.deepcopy(data))
    return data['tokenPayloadExternal']

def check():
    return pi.verify_play_integrity('encrypted-token', 'hash', NOW-2000, NOW)

def test_valid_server_decode_and_absent_optionals(configured):
    result=check()
    assert result['status']=='verified'
    rows={r['id']:r for r in result['checks']}
    assert rows['play_strong']['status']=='unknown'
    assert rows['play_access_risk']['status']=='unknown'
    assert 'encrypted-token' not in str(result)

@pytest.mark.parametrize('field,value,reason', [('requestHash','wrong','REQUEST_MISMATCH'), ('requestPackageName','attacker','REQUEST_MISMATCH'), ('timestampMillis',str(NOW+1),'TOKEN_TIME_INVALID'), ('timestampMillis',str(NOW-300001),'TOKEN_TIME_INVALID'), ('timestampMillis','nan','TOKEN_TIME_INVALID')])
def test_wrong_request_or_time(configured,field,value,reason):
    configured['requestDetails'][field]=value
    assert check()['reason']==reason

def test_wrong_signing_digest(configured):
    configured['appIntegrity']['certificateSha256Digest']=['a'*43]
    assert check()['status']=='rejected'

def test_replayed_token_cleared_verdict(configured):
    configured['appIntegrity']={'appRecognitionVerdict':'UNEVALUATED'}
    configured['accountDetails']={'appLicensingVerdict':'UNEVALUATED'}
    configured['deviceIntegrity']={}
    assert check()['status']!='verified'

@pytest.mark.parametrize('field', ['appIntegrity','requestDetails','deviceIntegrity'])
def test_missing_required_sections(configured,field):
    configured.pop(field)
    assert check()['status']!='verified'

def test_network_unavailable(configured,monkeypatch):
    def fail(*args): raise pi.DecodeUnavailable('GOOGLE_NETWORK_UNAVAILABLE')
    monkeypatch.setattr(pi,'_decode_google',fail)
    assert check()['status']=='unavailable'

def test_client_decoded_json_not_accepted(configured):
    assert pi.verify_play_integrity(configured,'hash',NOW-2000,NOW)['status']=='rejected'

def test_absent_configuration(monkeypatch):
    for key in ('FARM_INTEGRITY_PACKAGE','FARM_INTEGRITY_CERT_SHA256','FARM_INTEGRITY_CLOUD_PROJECT'): monkeypatch.delenv(key,raising=False)
    assert check()['status']=='setup_required'

def test_missing_token(configured):
    assert pi.verify_play_integrity(None,'hash',NOW-2000,NOW)['status']=='unavailable'

@pytest.mark.parametrize('licensing', ['UNLICENSED', 'UNEVALUATED', None])
def test_licensing_is_reported_independently(configured,licensing):
    configured['accountDetails']={'appLicensingVerdict':licensing}
    result=check()
    assert result['status']=='verified'
    row=next(r for r in result['checks'] if r['id']=='play_license')
    assert row['status']==('attention' if licensing=='UNLICENSED' else 'unknown')

def test_unknown_optional_fields_do_not_become_a_positive_verdict(configured):
    configured['environmentDetails']={'futureSignal':{'secret':'never return'}}
    result=check()
    assert result['status']=='verified'
    assert 'secret' not in str(result)

def test_token_predates_session(configured):
    configured['requestDetails']['timestampMillis']=str(NOW-2500)
    assert check()['reason']=='TOKEN_TIME_INVALID'

def test_expired_session(configured):
    assert pi.verify_play_integrity('encrypted-token','hash',NOW-300001,NOW)['reason']=='SESSION_TIME_INVALID'

@pytest.mark.parametrize('value,status',[('NO_ISSUES','observed'),('NO_DATA','unknown'),('POSSIBLE_RISK','attention'),('MEDIUM_RISK','attention'),('HIGH_RISK','attention'),('UNEVALUATED','unknown'),('FUTURE_VALUE','unknown')])
def test_play_protect_verdict(configured,value,status):
    configured['environmentDetails']={'playProtectVerdict':value}
    row=next(r for r in check()['checks'] if r['id']=='play_protect')
    assert row['status']==status

@pytest.mark.parametrize('labels,status',[(['KNOWN_INSTALLED'],'observed'),(['UNKNOWN_CAPTURING'],'attention'),(['KNOWN_CONTROLLING'],'attention'),(['UNKNOWN_OVERLAYS'],'attention'),([], 'unknown'),(['FUTURE_VALUE'],'unknown')])
def test_access_risk_labels(configured,labels,status):
    configured['environmentDetails']={'appAccessRiskVerdict':{'appsDetected':labels}}
    row=next(r for r in check()['checks'] if r['id']=='play_access_risk')
    assert row['status']==status

@pytest.mark.parametrize('level,status',[('LEVEL_4','observed'),('UNEVALUATED','unknown'),('future','unknown')])
def test_recent_activity(configured,level,status):
    configured['deviceIntegrity']['recentDeviceActivity']={'deviceActivityLevel':level}
    row=next(r for r in check()['checks'] if r['id']=='play_recent_activity')
    assert row['status']==status

def test_recall_allowlisted_booleans_only(configured):
    configured['deviceIntegrity']['deviceRecall']={'values':{'bitFirst':True,'bitSecond':False,'secret':'do-not-leak'},'writeDates':{'yyyymmFirst':202610,'yyyymmThird':202699,'secret':'do-not-leak'}}
    row=next(r for r in check()['checks'] if r['id']=='play_device_recall')
    assert row['status']=='observed'
    assert row['value']=={'values':{'bitFirst':True,'bitSecond':False},'writeDates':{'yyyymmFirst':202610}}
    assert 'do-not-leak' not in str(row)

@pytest.mark.parametrize('recall',[{}, {'values':{},'writeDates':{}}, {'values':{'bitFirst':'true'}}, {'unknown':True}])
def test_absent_recall_is_unknown(configured,recall):
    configured['deviceIntegrity']['deviceRecall']=recall
    assert next(r for r in check()['checks'] if r['id']=='play_device_recall')['status']=='unknown'

@pytest.mark.parametrize('status,expected',[ (200,'ok'),(400,'rejected'),(403,'unavailable'),(429,'unavailable'),(500,'unavailable')])
def test_adc_transport_uses_narrow_scope_and_no_redirects(monkeypatch,status,expected):
    import sys
    import types
    calls={}
    google=types.ModuleType('google');google.__path__=[]
    auth=types.ModuleType('google.auth');auth.__path__=[]
    transport=types.ModuleType('google.auth.transport');transport.__path__=[]
    requests=types.ModuleType('google.auth.transport.requests')
    exceptions=types.ModuleType('google.auth.exceptions')
    exceptions.DefaultCredentialsError=type('DefaultCredentialsError',(Exception,),{})
    credentials=object()
    def default(*,scopes):
        calls['scopes']=scopes
        return credentials,'project'
    auth.default=default;google.auth=auth
    class Session:
        def __init__(self,received,**kwargs):
            assert received is credentials
            calls['session_options']=kwargs
        def __enter__(self):return self
        def __exit__(self,*args):pass
        def post(self,url,**kwargs):
            calls['url']=url;calls['request']=kwargs
            return types.SimpleNamespace(status_code=status,content=b'{}',json=lambda:{'tokenPayloadExternal':{}})
    requests.AuthorizedSession=Session
    for name,module in [('google',google),('google.auth',auth),('google.auth.transport',transport),('google.auth.transport.requests',requests),('google.auth.exceptions',exceptions)]:
        monkeypatch.setitem(sys.modules,name,module)
    if expected=='ok':
        assert pi._decode_google('opaque-secret','dev.farmlab.probe')=={'tokenPayloadExternal':{}}
    else:
        with pytest.raises(pi.DecodeRejected if expected=='rejected' else pi.DecodeUnavailable) as error:
            pi._decode_google('opaque-secret','dev.farmlab.probe')
        assert 'opaque-secret' not in str(error.value)
    assert calls['scopes']==['https://www.googleapis.com/auth/playintegrity']
    assert calls['url']=='https://playintegrity.googleapis.com/v1/dev.farmlab.probe:decodeIntegrityToken'
    assert calls['request']['allow_redirects'] is False
    assert calls['request']['timeout']==(5,15)
    assert calls['session_options']['max_refresh_attempts']==0
    assert calls['request']['json']=={'integrity_token':'opaque-secret'}
