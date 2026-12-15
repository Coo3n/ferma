"""Saved-state matrix, with no live device, scenario imports or raw screen payloads."""
import json
from types import SimpleNamespace

import pytest
from fastapi import HTTPException, Response

from farm import config, failure_replay
from farm.api import rehearsal as api


def run(root, jid='abc123', idx=1, texts=('Sensitive',), *, revision='rev', serial='dev', private=False, time=10):
    steps = [
        {'kind':'click', 'selector':{'call':'click','args':'text="Sensitive"','fallbacks':['text="Other"']}},
        {'kind':'wait_gone', 'any':['text="Notice"']},
        {'kind':'call','args':{'scenario':'secret-child'}},
    ]
    sc=SimpleNamespace(execution_revision=revision, execution_bundle_revision='bundle', sha256='hash',
                       execution_recipe={'steps':steps,'code_sha256':'hash'})
    job=SimpleNamespace(id=jid, scenario_key='demo', _scenario=sc, finished_at=time,
                        serial=serial, status='failed' if idx is not None else 'passed')
    path=root/jid
    path.mkdir()
    report={'job':jid, 'serial':serial, 'status':job.status, 'execution_revision':revision,
            'execution_bundle_revision':'bundle', 'finished_at':time,
            'steps':[{'i':idx,'status':'failed','private_screen':private}] if idx is not None else
                     [{'i':0,'status':'ok','shot':'step_01.jpg'}]}
    (path/'report.json').write_text(json.dumps(report))
    (path/'failure_size.json').write_text('{"width":400,"height":700}')
    if texts:
        (path/'failure_hierarchy.xml').write_text('<hierarchy>'+''.join(
            f'<node bounds="[0,0][40,40]" text="{v}"/>' for v in texts)+'</hierarchy>')
    return job


def test_replay_matrix_is_bounded_and_never_exposes_raw_values(tmp_path,monkeypatch):
    job=run(tmp_path)
    old=run(tmp_path,'abc124',0,('Notice','Notice','Other'),time=9)
    skip=[run(tmp_path,'abc125',serial='phone2'),run(tmp_path,'abc126',revision='rev2'),
          run(tmp_path,'abc127',time=11),run(tmp_path,'abc128',private=True)]
    monkeypatch.setattr(config,'ARTIFACTS_DIR',tmp_path)
    monkeypatch.setattr(api.runner,'get',lambda jid: job)
    monkeypatch.setattr(api.runner,'jobs',{j.id:j for j in [old,*skip]})
    monkeypatch.setattr(api.runner,'order',[old.id,*[j.id for j in skip]])
    response=Response()
    matrix=api.rehearsal(job.id,response)
    assert response.headers['cache-control']=='no-store'
    assert [s['id'] for s in matrix['sources']]==['abc123','abc124']
    assert matrix['rows'][0]['results']==[{'count':1,'fallback':False},{'count':1,'fallback':True}]
    assert [x['count'] for x in matrix['rows'][1]['results']]==[0,2]
    assert matrix['rows'][2]['results']==[None,None]
    for s in ['Sensitive','Notice','Other','secret-child','<node']:
        assert s not in json.dumps(matrix)
    with pytest.raises(HTTPException):
        api.rehearsal('../abc123',Response())
    with pytest.raises(HTTPException):
        api.rehearsal(job.id,Response(),-1)


def test_matrix_does_not_turn_missing_or_private_evidence_into_absence(tmp_path):
    empty=run(tmp_path,texts=None)
    private=run(tmp_path,'bbccdd',private=True)
    photo=run(tmp_path,'eeff00',idx=None)
    malformed=run(tmp_path,'eeff11')
    (tmp_path/malformed.id/'failure_hierarchy.xml').write_text('<!DOCTYPE x><hierarchy/>')
    secret=run(tmp_path,'eeff22')
    (tmp_path/secret.id/'failure_hierarchy.xml').write_text('<hierarchy><node password="true"/></hierarchy>')
    for job,status in [(empty,'missing'),(private,'private'),(photo,'photo'),(malformed,'missing'),(secret,'private')]:
        result=failure_replay.rehearse(job,[],tmp_path)
        assert result['sources'][0]['state']==status
        assert all(row['results']==[None] for row in result['rows'])


def test_matrix_pages_anchor_at_failure_and_reject_mismatch(tmp_path):
    job=run(tmp_path,idx=14)
    job._scenario.execution_recipe['steps']*=6
    matrix=failure_replay.rehearse(job,[],tmp_path)
    assert matrix['offset']==10 and matrix['total']==18
    assert len(failure_replay.rehearse(job,[],tmp_path,0)['rows'])==10
    job._scenario.execution_bundle_revision='other'
    with pytest.raises(failure_replay.ReplayError) as err:
        failure_replay.rehearse(job,[],tmp_path)
    assert err.value.status==409


def test_matrix_rejects_artifact_escape(tmp_path):
    job=run(tmp_path,texts=None)
    (tmp_path/job.id/'failure_hierarchy.xml').symlink_to(tmp_path/'outside.xml')
    with pytest.raises(failure_replay.ReplayError):
        failure_replay.rehearse(job,[],tmp_path)
