import pytest
from test_verification_adversarial import telemetry, finish_local
from farm.interaction_analysis import analyze


def changed(kind):
    data=telemetry()
    if kind=='compressed_elapsed':
        for r in data['touches']:r['event_elapsed_ns']=1100000000+(r['event_time_ms']-1100)*100000
    elif kind=='uptime_after_elapsed':
        for r in data['touches']:r['event_time_ms']+=10000
    elif kind=='pointer_jump':data['touches'][1]['pointer_count']=2
    elif kind=='pointer_down_one':data['touches'][1]['action']=5
    elif kind=='pointer_up_one':data['touches'][1]['action']=6
    elif kind=='up_multiple':data['touches'][4]['pointer_count']=2
    elif kind=='sensor_hole':
        data['sensor_samples']=[r for r in data['sensor_samples'] if not 1200000000<r['timestamp_ns']<2200000000]
    return data


@pytest.mark.parametrize('kind',['compressed_elapsed','uptime_after_elapsed','pointer_jump','pointer_down_one','pointer_up_one','up_multiple','sensor_hole'])
def test_forgery_cannot_keep_full_coverage(monkeypatch,tmp_path,kind):
    result=finish_local(monkeypatch,tmp_path,changed(kind))
    assert result['decision']!='no_obvious_anomalies'
    assert result['coverage']['completed_layers']<6


def test_legitimate_sleep_offset_and_multitouch_are_not_flagged():
    data=telemetry()
    for r in data['touches']:r['event_time_ms']-=1000
    data['touches'][1].update(action=5,pointer_count=2)
    data['touches'][2].update(pointer_count=2)
    data['touches'][3].update(action=6,pointer_count=2)
    rows=analyze(data,max_capture_ms=5000)
    assert not any(c['status']=='attention' for c in rows)
    assert next(c['value'] for c in rows if c['id']=='complete_gestures')==2


@pytest.mark.parametrize('kind',['schema_float','numeric_overflow'])
def test_ambiguous_envelope_rejected(kind):
    import json
    from farm.verification_sessions import parse_envelope,SessionError
    payload={'session_id':'local','challenge':'a'*43}
    envelope={'schema_version':2,**payload,'payload':json.dumps(payload),'signature':'','certificate_chain':[]}
    if kind=='schema_float':envelope['schema_version']=2.0
    else:envelope['payload']='{"session_id":"local","challenge":"'+('a'*43)+'","n":1e309}'
    with pytest.raises(SessionError):parse_envelope(json.dumps(envelope))


def test_clock_sampling_jitter_does_not_invalidate_gestures():
    data=telemetry()
    for i,r in enumerate(data['touches']):r['event_elapsed_ns']-=(i%2)*10000000
    rows=analyze(data,max_capture_ms=5000)
    assert next(c['value'] for c in rows if c['id']=='complete_gestures')==2
