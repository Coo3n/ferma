import json
import uuid
from types import SimpleNamespace
import pytest
from pydantic import ValidationError
from farm.api import journey as j

@pytest.fixture(autouse=True)
def reset(monkeypatch, tmp_path):
    monkeypatch.setattr(j.config, 'DATA_DIR', tmp_path)
    j.clear()
    monkeypatch.setattr(j.runner, 'get', lambda key: None)

def start(variant='baseline', case='screen-result'):
    return j.start(j.Start(variant=variant, case=case))['id']

def event(key, kind, **kw):
    return j.event(key, j.Event(event_id=str(uuid.uuid4()), kind=kind, **kw))

def test_privacy_and_untrusted_outcome():
    for payload in ({'confirmed':True}, {'text':'secret'}, {'serial':'phone'}):
        with pytest.raises(ValidationError):
            j.Event(event_id=str(uuid.uuid4()), kind='click', **payload)
    with pytest.raises(ValidationError):
        j.Start(variant='baseline', case='secret user task')

def test_dedup():
    key=start()
    body=j.Event(event_id=str(uuid.uuid4()), kind='click')
    j.event(key,body); j.event(key,body)
    assert j.export()['rows'][0]['actions']==1

def test_failed_and_unknown_stay_in_denominator(monkeypatch):
    key=start()
    job=SimpleNamespace(created_at=j._rows[key]['started_at']+1, status='failed',
        finished_at=j._rows[key]['started_at']+2, operator_actions=[], error='private error')
    monkeypatch.setattr(j.runner,'get',lambda k:job)
    monkeypatch.setattr(j.expected_outcome,'for_job',lambda job:{'state':'not_confirmed','text':'secret'})
    event(key,'submitted',job_id='job1')
    start() # abandoned/no submission also remains a started journey
    report=j.export()
    assert report['summary'][0]['started_journeys']==2
    assert report['summary'][0]['submitted_jobs']==1
    assert report['summary'][0]['failed_jobs']==1
    assert report['summary'][0]['confirmed_jobs']==0
    assert 'private error' not in json.dumps(report)
    assert 'secret' not in json.dumps(report)

def test_confirmed_comes_only_from_server(monkeypatch):
    key=start()
    job=SimpleNamespace(created_at=j._rows[key]['started_at']+1,status='passed',
        finished_at=j._rows[key]['started_at']+2,operator_actions=[],error=None)
    monkeypatch.setattr(j.runner,'get',lambda k:job)
    monkeypatch.setattr(j.expected_outcome,'for_job',lambda job:{'state':'confirmed'})
    event(key,'click'); event(key,'submitted',job_id='job1')
    assert j.export()['rows'][0]['first_confirmed_seconds']==2
    assert j.export()['rows'][0]['first_confirmed_actions']==1

def test_reject_old_run(monkeypatch):
    key=start()
    monkeypatch.setattr(j.runner,'get',lambda k:SimpleNamespace(created_at=0))
    with pytest.raises(j.HTTPException):
        event(key,'submitted',job_id='old')


def test_restart_preserves_measurements():
    key=start()
    event(key,'click')
    j._loaded_path=None
    j._rows={}
    assert j.export()['rows'][0]['actions']==1


def test_oversized_is_never_cached_as_empty(tmp_path):
    path=tmp_path/'journey_measurements.json'
    path.write_text('x'*(4*1024*1024+1))
    j._loaded_path=None
    for _ in range(2):
        with pytest.raises(j.HTTPException) as error:
            j.export()
        assert error.value.status_code==503
    assert path.stat().st_size==4*1024*1024+1

def test_preview_and_denied_git(monkeypatch):
    def denied(*a, **k):
        raise RuntimeError('fixture process denied')
    monkeypatch.setattr(j.subprocess,'check_output',denied)
    monkeypatch.setenv('FARM_PREVIEW_PORT','8080')
    start()
    row=j.export()['rows'][0]
    assert row['synthetic'] is True
    assert row['code_revision']=='unknown'


@pytest.mark.parametrize('suffix,confirmed', [(False,True),(True,False)])
def test_resume_suffix_is_not_full_success(monkeypatch, suffix, confirmed):
    key=start()
    job=SimpleNamespace(created_at=j._rows[key]['started_at']+1,status='passed',
        finished_at=j._rows[key]['started_at']+2,operator_actions=[],error=None,
        _resume_source='source',_resume_attempt='child' if suffix else None,
        _resume_result='confirmed')
    monkeypatch.setattr(j.runner,'get',lambda k:job)
    event(key,'submitted',job_id='resume_job')
    evidence=j.export()['rows'][0]['jobs']['resume_job']
    assert evidence['confirmed'] is confirmed
    assert evidence['suffix_confirmed'] is suffix
    assert evidence['coverage']==('suffix' if suffix else 'full')


def test_terminal_status_before_finished_timeline_is_refreshed(monkeypatch):
    key = start()
    started = j._rows[key]['started_at']
    # Runner publishes PASSED, then finished_at, then final timeline evidence.
    # Use the actual expected_outcome predicate, not a preconfirmed mock.
    job = SimpleNamespace(created_at=started + 1, status='passed', finished_at=None,
        operator_actions=[], error=None, _expected_outcome={'state':'not_confirmed', 'scope':'screen', 'step_index':0},
        _expected_wait_returned=True, _execution_returned=True, timeline=[{'i':0, 'status':'running'}],
        start_step=0, stop_step=None, review_flags=[])
    monkeypatch.setattr(j.runner, 'get', lambda _: job)
    event(key, 'submitted', job_id='finishing')
    row = j.current(key)
    assert row['jobs']['finishing']['terminal'] is False
    assert row['first_confirmed_seconds'] is None

    job.finished_at = started + 2
    assert j.current(key)['jobs']['finishing']['confirmed'] is False
    job.timeline[0]['status'] = 'ok'
    row = j.current(key)
    assert row['jobs']['finishing']['confirmed'] is True
    assert row['first_confirmed_seconds'] == 2
    # The server may prune the run after its evidence was observed.
    monkeypatch.setattr(j.runner, 'get', lambda _: None)
    assert j.current(key)['jobs']['finishing']['confirmed'] is True
    assert j.current(key)['first_confirmed_seconds'] == 2


@pytest.mark.parametrize('suffix', [False, True])
def test_late_resume_evidence_is_refreshed(monkeypatch, suffix):
    key = start()
    started = j._rows[key]['started_at']
    job = SimpleNamespace(created_at=started + 1, status='passed', finished_at=started + 2,
        operator_actions=[], error=None, _resume_source='source',
        _resume_attempt='child' if suffix else None, _resume_result=None)
    monkeypatch.setattr(j.runner, 'get', lambda _: job)
    event(key, 'submitted', job_id='resume_job')
    assert j.current(key)['jobs']['resume_job']['confirmed'] is False
    job._resume_result = 'confirmed'
    row = j.current(key)
    assert row['jobs']['resume_job']['confirmed'] is (not suffix)
    assert row['jobs']['resume_job']['suffix_confirmed'] is suffix
    assert row['first_confirmed_seconds'] == (None if suffix else 2)


def test_repeated_recovery_receipt_keeps_one_submitted_job(monkeypatch):
    key = start()
    job = SimpleNamespace(created_at=j._rows[key]['started_at'] + 1, status='running',
        finished_at=None, operator_actions=[], error=None)
    monkeypatch.setattr(j.runner, 'get', lambda _: job)
    event(key, 'submitted', job_id='recovered')
    event(key, 'submitted', job_id='recovered')
    assert j.export()['summary'][0]['submitted_jobs'] == 1


def test_case_report_separates_accepted_from_confirmed_and_counts_work(monkeypatch):
    baseline = start(case='recover-run')
    candidate = start(variant='candidate', case='recover-run')
    start(case='screen-result')  # Another case must not dilute recover-run.
    started = j._rows[baseline]['started_at']
    jobs = {
        'accepted': SimpleNamespace(created_at=started + 1, status='running',
            finished_at=None, operator_actions=['retry'], error=None),
        'proven': SimpleNamespace(created_at=started + 1, status='passed',
            finished_at=started + 2, operator_actions=['inspect', 'resume'], error=None),
    }
    monkeypatch.setattr(j.runner, 'get', lambda key: jobs[key])
    monkeypatch.setattr(j.expected_outcome, 'for_job', lambda job: {'state': 'confirmed'})
    for _ in range(3):
        event(baseline, 'click')
    event(baseline, 'submitted', job_id='accepted')
    for _ in range(2):
        event(candidate, 'change')
    event(candidate, 'submitted', job_id='proven')

    report = j.export()
    recover = {item['variant']: item for item in report['by_case'] if item['case'] == 'recover-run'}
    assert recover['baseline']['started_journeys'] == 1
    assert recover['baseline']['submitted_jobs'] == 1
    assert recover['baseline']['confirmed_jobs'] == 0
    assert recover['baseline']['confirmed_journeys'] == 0
    assert recover['baseline']['received_actions'] == 3
    assert recover['baseline']['runner_interventions'] == 1
    assert recover['candidate']['confirmed_journeys'] == 1
    assert recover['candidate']['confirmed_jobs'] == 1
    assert recover['candidate']['received_actions'] == 2
    assert recover['candidate']['runner_interventions'] == 2
    assert report['summary'][0]['confirmed_journeys'] == 0


def captured_journey(monkeypatch):
    clock = [100.0]
    monkeypatch.setattr(j, 'time', SimpleNamespace(time=lambda: clock[0]))
    key = start()
    job = SimpleNamespace(created_at=101.0, status='passed', finished_at=110.0,
                          operator_actions=[], error=None)
    monkeypatch.setattr(j.runner, 'get', lambda _: job)
    monkeypatch.setattr(j.expected_outcome, 'for_job', lambda _: {'state':'confirmed'})
    return key, clock


def test_complete_capture_only_after_confirmation_and_delivered_actions(monkeypatch):
    key, clock = captured_journey(monkeypatch)
    with pytest.raises(j.HTTPException) as error:
        j.complete(key)
    assert error.value.status_code == 409
    clock[0] = 112
    event(key, 'click', elapsed_ms=3000, anchor_rtt_ms=100)
    event(key, 'submitted', job_id='job')
    row = j.complete(key)
    assert row['capture_complete'] is True
    assert row['first_confirmed_actions'] == 1
    assert j.complete(key)['first_confirmed_actions'] == 1
    assert j.export()['summary'][0]['complete_confirmed_journeys'] == 1
    with pytest.raises(j.HTTPException) as error:
        event(key, 'click', elapsed_ms=4000, anchor_rtt_ms=100)
    assert error.value.status_code == 409
    j._loaded_path = None
    j._rows = {}
    assert j.current(key)['capture_complete'] is True


@pytest.mark.parametrize('elapsed,rtt,received,want_min,want_max,want_scalar', [
    (8000, 1000, 112, 1, 1, 1),    # delayed, definitely before completion
    (10500, 1000, 112, 0, 1, None), # anchor interval straddles completion
    (12000, 1000, 114, 0, 0, 0),   # definitely after completion
    (11500, 2000, 111, 0, 1, None), # upper bound is capped at server receipt
    (10000, 0, 112, 1, 1, 1),      # inclusive completion boundary
    (10, 20, 112, 1, 1, 1),        # action captured before the start acknowledgement
])
def test_capture_interval_counts(monkeypatch, elapsed, rtt, received, want_min, want_max, want_scalar):
    key, clock = captured_journey(monkeypatch)
    clock[0] = received
    event(key, 'submitted', job_id='job')
    row = event(key, 'click', elapsed_ms=elapsed, anchor_rtt_ms=rtt)
    assert row['actions'] == 1
    assert row['first_confirmed_seconds'] == 10
    assert row['first_confirmed_actions_min'] == want_min
    assert row['first_confirmed_actions_max'] == want_max
    assert row['first_confirmed_actions'] == want_scalar
    assert 'action_bounds' not in row and 'action_times' not in row
    if received == 111:
        assert j._rows[key]['action_bounds'] == [[9.5, 11.0]]


def test_late_capture_recounts_after_confirmation_prune_and_restart(monkeypatch):
    key, clock = captured_journey(monkeypatch)
    clock[0] = 112
    assert event(key, 'submitted', job_id='job')['first_confirmed_actions'] == 0
    clock[0] = 113
    body = j.Event(event_id=str(uuid.uuid4()), kind='click', elapsed_ms=3000, anchor_rtt_ms=100)
    assert j.event(key, body)['first_confirmed_actions'] == 1
    assert j.event(key, body)['first_confirmed_actions'] == 1  # retry is not another action
    monkeypatch.setattr(j.runner, 'get', lambda _: None)
    clock[0] = 114
    assert event(key, 'change', elapsed_ms=6000, anchor_rtt_ms=100)['first_confirmed_actions'] == 2
    for _ in range(2):
        report = j.export()
        assert report['schema'] == 2
        assert report['rows'][0]['first_confirmed_actions_min'] == 2
        assert report['rows'][0]['first_confirmed_actions_max'] == 2
    j._loaded_path = None
    j._rows = {}
    row = j.current(key)
    assert row['first_confirmed_seconds'] == 10
    assert row['first_confirmed_actions'] == 2


@pytest.mark.parametrize('payload', [
    {'elapsed_ms':1}, {'anchor_rtt_ms':1},
    {'elapsed_ms':float('nan'), 'anchor_rtt_ms':0},
    {'elapsed_ms':1, 'anchor_rtt_ms':float('inf')},
    {'elapsed_ms':-1, 'anchor_rtt_ms':0},
    {'elapsed_ms':1, 'anchor_rtt_ms':-1},
    {'elapsed_ms':86400001, 'anchor_rtt_ms':0},
    {'elapsed_ms':1, 'anchor_rtt_ms':86400001},
    {'elapsed_ms':True, 'anchor_rtt_ms':0},
    {'elapsed_ms':'100', 'anchor_rtt_ms':0},
])
def test_capture_metadata_is_paired_finite_and_bounded(payload):
    with pytest.raises(ValidationError):
        j.Event(event_id=str(uuid.uuid4()), kind='click', **payload)


def test_future_capture_is_rejected_without_counting(monkeypatch):
    key, clock = captured_journey(monkeypatch)
    clock[0] = 111
    with pytest.raises(j.HTTPException) as error:
        event(key, 'click', elapsed_ms=13000, anchor_rtt_ms=1000)
    assert error.value.status_code == 422
    assert j.current(key)['actions'] == 0
    assert len(j._rows[key]['events']) == 0


def test_capture_metadata_is_for_actions_only():
    with pytest.raises(ValidationError):
        j.Event(event_id=str(uuid.uuid4()), kind='submitted', job_id='job', elapsed_ms=1, anchor_rtt_ms=0)


def test_legacy_event_uses_receipt_as_upper_bound(monkeypatch):
    key, clock = captured_journey(monkeypatch)
    clock[0] = 105
    event(key, 'click')
    clock[0] = 112
    event(key, 'submitted', job_id='job')
    row = event(key, 'change')
    assert row['first_confirmed_actions_min'] == 1
    assert row['first_confirmed_actions_max'] == 2
    assert row['first_confirmed_actions'] is None


@pytest.mark.parametrize('stamps,minimum', [([104.0,112.0],1), ([],0)])
def test_legacy_saved_timestamps_recount_conservatively(monkeypatch, stamps, minimum):
    key, clock = captured_journey(monkeypatch)
    row = j._rows[key]
    row.pop('action_bounds', None)
    row.pop('capture_complete', None)
    row.update(actions=2, action_times=stamps, first_confirmed_seconds=10,
               first_confirmed_actions=2)
    j.save()
    j._loaded_path = None
    j._rows = {}
    restored = j.current(key)
    assert restored['capture_complete'] is False
    assert restored['first_confirmed_actions_min'] == minimum
    assert restored['first_confirmed_actions_max'] == 2
    assert restored['first_confirmed_actions'] is None
