import json
import sqlite3
import pytest
from farm import diagnostic_resilience as dr


def test_catalog_runs_real_checks_and_has_honest_scope(tmp_path):
    report=dr.run(tmp_path/'resilience.sqlite3')
    assert report['summary']['missed']==3
    assert all(c['status']!='missed' for c in report['cases'] if c['group']!='mutations')
    assert report['summary']['error']==0
    assert report['summary']['detected']>=25
    assert report['summary']['control_passed']>=2
    assert report['summary']['not_tested']>=3
    assert len({c['id'] for c in report['cases']})==len(report['cases'])
    assert report['human_presence']=='not_established'
    assert not any(key in json.dumps(report) for key in ('certificate_chain','probe_receipt','request_hash'))
    assert dr.history(tmp_path/'resilience.sqlite3')['items'][0]['id']==report['id']


def test_runner_reports_missed_detection_and_control_failure(monkeypatch,tmp_path):
    monkeypatch.setattr(dr,'analyze',lambda *a,**k:[])
    report=dr.run(tmp_path/'r.sqlite3')
    assert report['summary']['missed']>0
    assert report['summary']['control_failed']>0
    assert report['status']=='attention'


def test_exceptions_are_errors_not_success(monkeypatch,tmp_path):
    def broken(*a,**k):raise RuntimeError('private sentinel')
    monkeypatch.setattr(dr,'analyze',broken)
    report=dr.run(tmp_path/'r.sqlite3')
    assert report['summary']['error']>0
    assert 'private sentinel' not in json.dumps(report)
    assert report['status']=='attention'


def test_history_version_and_limit(monkeypatch,tmp_path):
    path=tmp_path/'r.sqlite3'
    monkeypatch.setattr(dr,'execute_cases',lambda:[])
    for _ in range(22):dr.run(path)
    assert len(dr.history(path)['items'])==20
    monkeypatch.setattr(dr,'CODE_VERSION','changed')
    assert all(x['requires_recheck'] for x in dr.history(path)['items'])


def test_competing_run_and_storage_failure_are_explicit(tmp_path):
    path=tmp_path/'r.sqlite3';dr.run(path)
    conn=sqlite3.connect(path);conn.execute('BEGIN IMMEDIATE')
    try:
        with pytest.raises(dr.ResilienceBusy):dr.run(path)
    finally:conn.close()
    bad=tmp_path/'file';bad.write_text('occupied')
    with pytest.raises(dr.ResilienceStorageError):dr.run(bad/'r.sqlite3')


@pytest.mark.parametrize('target',['parser','session'])
def test_reject_all_validator_cannot_pass_control(monkeypatch,tmp_path,target):
    def reject(*a,**k):raise dr.SessionError('reject all')
    if target=='parser':monkeypatch.setattr(dr,'parse_envelope',reject)
    else:monkeypatch.setattr(dr.SessionStore,'claim',reject)
    result=dr.run(tmp_path/'r.sqlite3')
    assert result['summary']['control_failed']>0
    assert result['status']=='attention'


@pytest.mark.parametrize('kind',['nan','oversize','deep'])
def test_parser_fixture_does_not_hide_target_failure_behind_bad_binding(monkeypatch,kind):
    seen=[]
    def permissive(raw):
        envelope=json.loads(raw);seen.append(envelope)
        # Inspect without requiring Python to decode intentionally extreme nesting.
        assert '"session_id": "local"' in envelope['payload']
        assert '"challenge": "'+('a'*43)+'"' in envelope['payload']
        if kind!='deep':assert isinstance(json.loads(envelope['payload']),dict)
        return envelope,{}
    monkeypatch.setattr(dr,'parse_envelope',permissive)
    detected,_=dr.malformed_case(kind)
    assert detected is False
    assert seen
