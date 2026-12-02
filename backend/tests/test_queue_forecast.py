from farm.queue_forecast import forecast


def job(id='q', serial='a', **extra):
    return dict(id=id, serial=serial, scenario_key='s', execution_bundle_revision='b',
                params={}, status='queued', created_at=90, **extra)


def history(serial='a'):
    return [{**job(str(i), serial), 'status': 'passed', 'started_at': 10,
             'finished_at': 10 + duration, 'operator_actions':[], 'review_flags':[], 'step_total':0, 'timeline':[], 'recorded':False} for i, duration in enumerate((10, 20, 30))]


def phone(serial='a', **extra):
    return dict(serial=serial, state='device', enabled=True, **extra)


def test_sequential_on_phone_parallel_between_phones():
    result = forecast(history() + history('b') + [job(), job('q2'), job('q3', 'b')],
                      [phone(), phone('b')], now=100)
    assert result['waiting'] == 3
    assert result['eta'] == {'seconds': 40, 'low_seconds': 20, 'high_seconds': 60}
    assert result['devices'][0]['jobs'][0]['sample_count'] == 3
    assert result['devices'][0]['jobs'][1]['eta']['seconds'] == 20


def test_history_requires_exact_bundle_phone_parameters_and_clean_full_execution():
    for changed in ({'execution_bundle_revision':'old'}, {'serial':'b'}, {'params':{'x':'secret'}},
                    {'operator_actions':[{'action':'retry'}]}, {'review_flags':['fallback']},
                    {'start_step':1}, {'stop_step':2}, {'status':'failed'}, {'degraded':True}):
        samples = [{**j, **changed} for j in history()]
        assert forecast(samples + [job()], [phone()], now=100)['eta'] is None, changed
    assert forecast(history()[:2] + [job()], [phone()], now=100)['eta'] is None
    assert forecast(history() + [{**job(), 'execution_bundle_revision':''}], [phone()], now=100)['eta'] is None


def test_blocked_unknown_and_overdue_never_finite():
    for state in ('held', 'cancelling', 'mystery'):
        result = forecast(history() + [{**job(), 'status':state}, job('q2')], [phone()], now=100)
        assert result['eta'] is None
        assert result['devices'][0]['blocked']
    for device in ({**phone(), 'state':'offline'}, phone(busy_action=True), phone(rest='hot')):
        assert forecast(history() + [job()], [device], now=100)['eta'] is None
    assert forecast(history() + [job()], [], now=100)['eta'] is None
    running = {**job(), 'status':'running', 'started_at':95}
    result = forecast(history() + [running, job('q2')], [phone(busy_job='q')], now=100)
    assert result['eta'] == {'seconds':35, 'low_seconds':15, 'high_seconds':55}
    assert forecast(history() + [{**running, 'started_at':60}], [phone()], now=100)['eta'] is None


def test_idle_and_missing_worker_job():
    result = forecast([], [phone(), phone('b', busy_job='unseen')], now=100)
    assert result['eta'] is None
    assert result['devices'][0]['state'] == 'idle'
    assert result['devices'][1]['blocked']


def test_failed_power_observation_blocks_new_work_and_hides_eta():
    for code in ('power_poll_failed', 'power_observation_incomplete'):
        result = forecast(history() + [job()], [phone(power_observation_error=code)], now=100)
        row = result['devices'][0]
        assert row['state'] == 'blocked' and row['blocked']
        assert row['eta'] is None and result['eta'] is None
        assert 'заряд' in row['reason']


def test_partial_timeline_and_unknown_cleanliness_are_not_samples():
    for change in ({'step_total':2, 'timeline':[{'i':0, 'status':'ok'}]},
                   {'step_total':1, 'timeline':[{'i':0, 'status':'skipped'}]},
                   {'step_total':1, 'timeline':[{'i':0, 'status':'ok', 'degraded':True}]},
                   {'operator_actions':None}, {'review_flags':None}, {'recorded':True}, {'recorded':None}):
        assert forecast([{**j, **change} for j in history()] + [job()], [phone()], now=100)['eta'] is None


def test_readonly_endpoint_hides_parameters(monkeypatch):
    import json
    from types import SimpleNamespace
    from threading import RLock
    from farm.api import queue_forecast as endpoint
    from farm.devices.runner import Job
    queued = Job('q', 's', 'Scenario', 'a', 'Phone', {'password':'private-sentinel'})
    queued._package_bundle_revision = 'b'
    fake_runner = SimpleNamespace(_lock=RLock(), jobs={'q':queued})
    monkeypatch.setattr(endpoint, 'runner', fake_runner)
    device = SimpleNamespace(serial='a', name='Phone', state='device', enabled=True,
                             rest='', busy_job=None, busy_action=False)
    monkeypatch.setattr(endpoint.registry, 'all', lambda:[device])
    result = endpoint.queue_forecast()
    assert result['waiting'] == 1
    assert 'private-sentinel' not in json.dumps(result)
    assert 'params' not in json.dumps(result)
    assert all(route.methods == {'GET'} for route in endpoint.router.routes)
    assert queued.status == 'queued' and device.busy_job is None


def test_running_beyond_typical_duration_or_changed_by_operator_has_no_eta():
    for changes in ({'started_at':75}, {'operator_actions':[{'decision':'retry'}]},
                    {'review_flags':['blind']}):
        running = {**job(), 'status':'running', 'started_at':95, **changes}
        assert forecast(history() + [running], [phone()], now=100)['eta'] is None


def test_parked_is_retained_but_never_busy_queued_or_estimated():
    parked = {**job('paused'), 'status': 'parked'}
    result = forecast(history() + [parked], [phone()], now=100)
    row = result['devices'][0]
    assert result['parked'] == row['parked'] == 1
    assert result['active'] == result['waiting'] == result['blocked_devices'] == 0
    assert row['state'] == 'parked' and not row['blocked']
    assert row['eta'] is None and result['eta'] is None
    assert [(j['id'], j['status'], j['eta']) for j in row['jobs']] == [('paused', 'parked', None)]
    assert 'не начинался' in row['jobs'][0]['reason']


def test_parked_does_not_hide_or_extend_other_batch_active_eta():
    running = {**job('active'), 'status': 'running', 'started_at': 95}
    parked = {**job('paused'), 'status': 'parked'}
    result = forecast(history() + [running, job('queued'), parked,
                                  {**job('other-pause', 'b'), 'status': 'parked'}],
                      [phone(busy_job='active'), phone('b')], now=100)
    assert (result['active'], result['waiting'], result['parked']) == (1, 1, 2)
    assert result['eta']['seconds'] == 35
    assert result['devices'][0]['state'] == 'busy'
    assert result['devices'][0]['jobs'][-1]['eta'] is None
    # Unknown execution remains unknown; parked must not conceal it.
    uncertain = forecast(history() + [parked, {**job('uncertain'), 'status': 'unknown'}], [phone()], now=100)
    assert uncertain['eta'] is None and uncertain['devices'][0]['state'] == 'unknown'
