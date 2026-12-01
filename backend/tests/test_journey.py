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

def start():
    return j.start(j.Start(variant='baseline', case='screen-result'))['id']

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
