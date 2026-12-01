import json
from types import SimpleNamespace
import pytest
from farm import device_diagnostics as diag
from farm.capability_history import HistoryStore


def raw(**fields):
    return ''.join(f'__farm_diag_{k}__\n{v}\n' for k,v in fields.items())


def test_catalog_never_turns_missing_integration_into_pass():
    result=diag.build({}, {})
    checks={c['id']:c for c in result['checks']}
    assert checks['play_integrity']['status']=='setup_required'
    assert checks['motion_events']['status']=='setup_required'
    assert checks['sensor_fusion']['status']=='setup_required'
    assert checks['keystore']['status']=='setup_required'
    assert result['summary']['measured']==0
    assert 'human' not in result


def test_observations_are_redacted_and_failures_are_unknown():
    fields=diag.parse(raw(features='feature:android.hardware.sensor.accelerometer\nfeature:android.hardware.sensor.gyroscope', features_rc='0',
        proxy='user:SECRET@host:8080', proxy_rc='0', encryption='encrypted', encryption_rc='0',
        gms='package:/private/SECRET/base.apk', gms_rc='0', store_rc='1', frida='SECRET error', frida_rc='1'))
    result=diag.build({},fields)
    checks={c['id']:c for c in result['checks']}
    assert checks['google_services']['value'] is True
    assert checks['play_store']['status']=='unknown'
    assert checks['http_proxy']['status']=='unknown', 'malformed proxy must not be interpreted'
    assert checks['frida']['status']=='unknown'
    assert checks['sensor_accelerometer']['value'] is True
    assert 'SECRET' not in json.dumps(result)


def test_duplicate_markers_and_truncation_are_unknown():
    fields=diag.parse(raw(encryption='encrypted',encryption_rc='0')+raw(encryption='unencrypted'))
    assert diag.build({},fields)['checks']
    check=next(c for c in diag.build({},fields)['checks'] if c['id']=='encryption')
    assert check['status']=='unknown'
    assert diag.parse('x'*70000)=={}


def test_transport_failure_keeps_base_evidence(monkeypatch):
    monkeypatch.setattr(diag.capabilities,'collect',lambda serial:{'adb_shell_root':False,'checked_at':'2026-12-01T10:00:00Z','signals':[]})
    def fail(*args,**kwargs):raise diag.adb.AdbError('private SECRET')
    monkeypatch.setattr(diag.adb,'shell',fail)
    result=diag.collect('serial; unsafe')
    assert next(c for c in result['checks'] if c['id']=='adb_root')['value'] is False
    assert result['status']=='partial'
    assert 'SECRET' not in json.dumps(result)


def test_separate_history_preserves_unknown_and_diffs(tmp_path):
    store=HistoryStore(tmp_path/'diagnostics.sqlite3')
    first=diag.build({},diag.parse(raw(encryption='encrypted',encryption_rc='0')))
    store.append('a',first)
    second=store.append('a',diag.build({},{}))
    change=next(c for c in second['changes'] if c['signal_id']=='encryption')
    assert change['after_status']=='unknown' and change['after'] is None
    assert store.list('a')[0]['report']['checks']


def test_api_unknown_offline_and_history_are_separate(monkeypatch,tmp_path):
    from farm.api import device_diagnostics as endpoint
    from fastapi import HTTPException
    monkeypatch.setattr(diag,'history_store',lambda:HistoryStore(tmp_path/'new.sqlite3'))
    monkeypatch.setattr(endpoint.registry,'get',lambda serial:None)
    with pytest.raises(HTTPException) as e:endpoint.diagnose('missing')
    assert e.value.status_code==404
    monkeypatch.setattr(endpoint.registry,'get',lambda serial:SimpleNamespace(online=False))
    with pytest.raises(HTTPException) as e:endpoint.diagnose('offline')
    assert e.value.status_code==409
    assert endpoint.history('offline',20)['items'][0]['error_code']=='offline'
    monkeypatch.setattr(endpoint.registry,'get',lambda serial:SimpleNamespace(online=True))
    monkeypatch.setattr(diag,'collect',lambda serial:diag.build({},{}))
    report=endpoint.diagnose('online')
    assert report['history']['saved']
    assert endpoint.history('online',20)['items'][0]['report']['checks']


def test_api_busy_and_storage_failure_do_not_forge_success(monkeypatch,tmp_path):
    from farm.api import device_diagnostics as endpoint
    from fastapi import HTTPException
    from farm.capability_history import HistoryError
    monkeypatch.setattr(endpoint.registry,'get',lambda serial:SimpleNamespace(online=True))
    monkeypatch.setattr(diag,'collect',lambda serial:diag.build({},{}))
    class Broken:
        def append(self,*a,**k):raise HistoryError('private SECRET')
    monkeypatch.setattr(diag,'history_store',lambda:Broken())
    assert endpoint.diagnose('a')['history']['saved'] is False
    assert endpoint._slots.acquire(False) and endpoint._slots.acquire(False)
    try:
        with pytest.raises(HTTPException) as e:endpoint.diagnose('a')
        assert e.value.status_code==429
    finally:endpoint._slots.release();endpoint._slots.release()


def test_extended_catalog_rejects_bad_values_and_keeps_history_bounded(tmp_path):
    fields=diag.parse(raw(secure_adb='1',secure_adb_rc='0',vendor_patch='invalid',vendor_patch_rc='0',
        abi='arm64-v8a,x86_64',abi_rc='0',memory='MemTotal: 1048576 kB\nMemAvailable: 524288 kB',memory_rc='0',
        features='feature:android.hardware.strongbox_keystore=100\nfeature:android.hardware.sensor.light',features_rc='0'))
    result=diag.build({},fields);checks={x['id']:x for x in result['checks']}
    assert len(checks)==len(result['checks'])==72
    assert checks['secure_adb']['value'] is True
    assert checks['vendor_patch']['status']=='unknown'
    assert checks['ram_available']['value']==512
    assert checks['strongbox_feature']['value'] is True
    assert checks['integrity_protect']['status']=='setup_required'
    assert checks['sensor_light']['value'] is True
    assert len(json.dumps(result,ensure_ascii=False).encode())<32768
    assert HistoryStore(tmp_path/'expanded.sqlite3').append('a',result)['report']['checks']


def test_lab_report_redacts_and_does_not_promote_attestation():
    from farm import diagnostic_lab as lab
    data={'schema_version':1,'touch_event_count':42,'sensor_sample_count':True,
          'location':{'latitude':'SECRET'},'environment':{'self_maps_readable':True,'debugger_connected':'false'},
          'keystore':{'inside_secure_hardware':False,'attestation_extension_present':True,'server_verification':'passed'}}
    result=lab.summarize(data);checks={x['id']:x for x in result['checks']}
    assert checks['touch_event_count']['value']==42
    assert checks['sensor_sample_count']['value'] is None
    assert checks['environment_debugger_connected']['status']=='unknown'
    assert checks['keystore_inside_secure_hardware']['value'] is False
    assert result['freshness']=='unknown'
    assert 'SECRET' not in json.dumps(result) and 'passed' not in json.dumps(result)
    with pytest.raises(ValueError):lab.summarize([])


def test_lab_uses_pinned_apk_and_fixed_commands(monkeypatch,tmp_path):
    from farm import diagnostic_lab as lab
    calls=[]
    monkeypatch.setattr(lab.adb,'shell',lambda serial,cmd,**kw:calls.append((cmd,{'serial':serial})) or '')
    monkeypatch.setattr(lab.adb,'raw',lambda args,**kw:calls.append((args,kw)) or 'Success\n')
    assert lab.install('device')['status']=='installed'
    assert calls[0]==(['am','force-stop','dev.farmlab.probe'],{'serial':'device'})
    assert calls[1][0][:2]==['install','-r'] and calls[1][1]['serial']=='device'
    bad=tmp_path/'bad.apk';bad.write_bytes(b'changed');monkeypatch.setattr(lab,'APK',bad)
    with pytest.raises(ValueError):lab.install('device')
    assert len(calls)==2
    monkeypatch.setattr(lab.adb,'shell',lambda *a,**k:'Error: Activity not found')
    with pytest.raises(ValueError):lab.open_app('device')
    monkeypatch.setattr(lab.adb,'shell',lambda *a,**k:'x'*(lab.MAX_REPORT+1))
    with pytest.raises(ValueError):lab.read_report('device')


def test_lab_api_unknown_action_offline_and_sanitized_error(monkeypatch):
    from farm.api import device_diagnostics as endpoint
    from farm import diagnostic_lab as lab
    from fastapi import HTTPException
    monkeypatch.setattr(endpoint.registry,'get',lambda s:SimpleNamespace(online=False))
    with pytest.raises(HTTPException) as e:endpoint.lab_action('a','remove')
    assert e.value.status_code==404
    with pytest.raises(HTTPException) as e:endpoint.lab_action('a','install')
    assert e.value.status_code==409
    monkeypatch.setattr(endpoint.registry,'get',lambda s:SimpleNamespace(online=True))
    def fail(serial):raise diag.adb.AdbError('SECRET')
    monkeypatch.setattr(lab,'install',fail)
    with pytest.raises(HTTPException) as e:endpoint.lab_action('a','install')
    assert e.value.status_code==503 and 'SECRET' not in e.value.detail
