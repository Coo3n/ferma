import math


def rows(data):
    from farm.interaction_analysis import analyze
    return {r['id']:r for r in analyze(data)}


def touch(t,action=0,**kw):
    return dict(event_time_ms=t,event_elapsed_ns=t*1000000,action=action,x=20,y=30,pressure=.5,size=.2,source=4098,tool_type=1,flags=0,pointer_count=1,**kw)


def test_empty_or_malformed_never_human_or_pass():
    r=rows({});assert all(x['status']=='unknown' for x in r.values())
    r=rows({'touches':[touch(1),touch(float('nan'))],'sensor_samples':'bad'})
    assert r['touch_validity']['status']=='attention'
    assert 'human' not in str(r)


def test_adb_looking_input_is_only_an_observation():
    r=rows({'touches':[touch(1000),touch(1010,1),touch(1500),touch(1510,1)]})
    assert r['touch_sources']['status']=='observed' and '4098' in r['touch_sources']['value']
    assert r['complete_gestures']['value']==2
    assert r['sensor_overlap']['status']=='unknown'


def test_repeated_tap_intervals_are_heuristic_not_verdict():
    data={'touches':[e for i in range(10) for e in (touch(1000+i*500),touch(1050+i*500,1))]}
    r=rows(data);assert r['tap_interval_cv']['status']=='attention'
    assert 'эвристика' in r['tap_interval_cv']['detail'].lower()


def test_sensor_clock_and_insufficient_motion():
    data={'sensor_samples':[{'type':kind,'timestamp_ns':i*100000000,'accuracy':3,'values':vec} for i in range(30) for kind,vec in [(1,[0,0,9.81]),(4,[0,0,0])]]}
    r=rows(data);assert r['sensor_monotonic']['value'] is True
    assert r['gyro_gravity_residual']['status']=='unknown', 'stationary device cannot calibrate motion consistency'
    data['sensor_samples'].append({'type':1,'timestamp_ns':1,'values':[0,0,9.81]})
    assert rows(data)['sensor_monotonic']['status']=='attention'

def test_oversized_json_integers_are_rejected_without_overflow():
    r=rows({'touches':[touch(10**400)],'sensor_samples':[{'type':1,'timestamp_ns':1,'values':[10**400,0,9.81]}]})
    assert r['touch_validity']['status']=='attention'
    assert r['sensor_validity']['status']=='attention'
    assert r['gyro_gravity_residual']['status']=='unknown'
