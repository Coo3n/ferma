import pytest


def test_probe_token_and_receipt_are_bound_signed_and_expiring():
    from farm.verification_network import sign,unpack,make_receipt,validate_receipt,ProbeError
    secret=b'x'*32
    request={'kind':'request','session_id':'s','nonce':'n','iat':1000,'exp':1300}
    token=sign(request,secret)
    assert unpack(token,secret,now=1001,kind='request')['nonce']=='n'
    with pytest.raises(ProbeError):unpack(token,secret,now=1301,kind='request')
    with pytest.raises(ProbeError):unpack(token[:-1]+'!',secret,now=1001,kind='request')
    receipt=make_receipt(token,secret,'203.0.113.10','TLSv1.3','TLS_AES_256_GCM_SHA384',1440,now=1001)
    assert validate_receipt(receipt,secret,'s','n',1000,1300,now=1002)['tls_version']=='TLSv1.3'
    with pytest.raises(ProbeError):validate_receipt(receipt,secret,'other','n',1000,1300,now=1002)
    with pytest.raises(ProbeError):validate_receipt(token,secret,'s','n',1000,1300,now=1002)


def test_network_absence_and_bad_location_never_pass(monkeypatch):
    from farm.verification_network import analyze_network,geo_distance
    monkeypatch.delenv('FARM_DIAGNOSTICS_PROBE_URL',raising=False)
    checks=analyze_network({}, {'id':'s','challenge':'n','issued_at':1000,'expires_at':1300})['checks']
    assert all(r['status'] in {'unknown','setup_required'} for r in checks)
    assert geo_distance({'latitude':0,'longitude':0,'accuracy_m':5,'age_ms':1}, {'latitude':0,'longitude':1,'accuracy_radius':20})['distance_km']>100
    assert geo_distance({'latitude':float('nan'),'longitude':0},{}) is None


def test_https_configuration_rejects_credentials_and_local_addresses():
    from farm.verification_network import valid_probe_url
    for url in ['http://example.org/probe','https://user:pass@example.org/probe','https://127.0.0.1/probe','https://localhost/probe','https://example.org/probe?key=x','https://example.org/#x']:
        assert valid_probe_url(url) is None
    assert valid_probe_url('https://probe.example.org/probe')=='https://probe.example.org/probe'

@pytest.mark.parametrize('huge',[10**400,-10**400])
def test_oversized_location_numbers_are_unavailable(huge):
    from farm.verification_network import geo_distance
    assert geo_distance({'latitude':huge,'longitude':0,'age_ms':1,'accuracy_m':1}, {'latitude':0,'longitude':0,'accuracy_radius':1}) is None
