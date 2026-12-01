import base64
import json
import subprocess
import pytest
from farm import attestation_verifier as av

CHALLENGE=base64.urlsafe_b64encode(b'a'*32).decode().rstrip('=')
DIGEST='ab'*32

def envelope():
    return {'schema_version':2,'session_id':'session','challenge':CHALLENGE,'payload':json.dumps({'session_id':'session','challenge':CHALLENGE,'request_hash':'hash'}),'signature':base64.b64encode(b'signature').decode(),'certificate_chain':[base64.b64encode(b'certificate').decode()]*3}

def test_malformed_envelope_rejected():
    assert av.verify_keystore({},CHALLENGE,'dev.farmlab.probe',DIGEST)['status']=='rejected'

def test_wrong_nonce_rejected():
    data=envelope(); data['challenge']='wrong'
    assert av.verify_keystore(data,CHALLENGE,'dev.farmlab.probe',DIGEST)['reason']=='CHALLENGE_MISMATCH'

def test_payload_binding_rejected():
    data=envelope(); data['payload']='{"session_id":"other"}'
    assert av.verify_keystore(data,CHALLENGE,'dev.farmlab.probe',DIGEST)['status']=='rejected'

def test_missing_adapter_is_setup_required(monkeypatch):
    monkeypatch.setenv('FARM_ATTESTATION_VERIFIER','/does/not/exist')
    assert av.verify_keystore(envelope(),CHALLENGE,'dev.farmlab.probe',DIGEST)['status']=='setup_required'

@pytest.mark.parametrize('status,reason',[('verified','HARDWARE_ATTESTATION_VERIFIED'),('rejected','PROOF_SIGNATURE_INVALID'),('rejected','CHAIN_INVALID'),('rejected','CHALLENGE_MISMATCH'),('unavailable','TRUST_SERVICE_UNAVAILABLE')])
def test_adapter_result_strictly_filtered(monkeypatch,status,reason):
    monkeypatch.setattr(av,'_run_adapter',lambda request: {'status':status,'reason':reason,'checks':[],'secret':'do-not-leak'})
    result=av.verify_keystore(envelope(),CHALLENGE,'dev.farmlab.probe',DIGEST)
    assert result['status']==status
    assert 'secret' not in result

def test_adapter_timeout_is_unavailable(monkeypatch):
    def timeout(*args): raise subprocess.TimeoutExpired('verifier',25)
    monkeypatch.setattr(av,'_run_adapter',timeout)
    assert av.verify_keystore(envelope(),CHALLENGE,'dev.farmlab.probe',DIGEST)['status']=='unavailable'

def test_bundled_jvm_rejects_malformed_certificates(monkeypatch):
    monkeypatch.delenv('FARM_ATTESTATION_VERIFIER',raising=False)
    assert av._ADAPTER.is_file(), 'Build the portable runtime with gradle publishRuntime'
    result=av.verify_keystore(envelope(),CHALLENGE,'dev.farmlab.probe',DIGEST)
    assert result=={'status':'rejected','reason':'ENVELOPE_OR_CHAIN_INVALID','checks':[]}
