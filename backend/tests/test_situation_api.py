import pytest
from fastapi import HTTPException


def test_situation_api_exposes_receipts_and_conflict_without_device(monkeypatch):
    from farm.api import situations as api
    from farm.situation_teaching import TeachingConflict
    class Service:
        def begin(self, body):
            return {'id':'s1','state':'open','held_at':body['held_at'],'receipts':[]}
        def action(self, identity, body):
            return {'command_id':body['command_id'],'status':'completed','action':body['action']}
        def get(self, identity):
            raise TeachingConflict('Эта остановка изменилась')
    monkeypatch.setattr(api, 'get_service', lambda: Service())
    assert api.begin({'job_id':'j1','held_at':1,'command_id':'begin'})['state']=='open'
    assert api.action('s1',{'command_id':'act','action':{'type':'key','name':'back'}})['status']=='completed'
    with pytest.raises(HTTPException) as error:
        api.session('s1')
    assert error.value.status_code==409
    assert any(r.path=='/api/situations/teaching/{identity}/actions' for r in api.router.routes)


def test_rule_api_preserves_owner_and_exact_revision(monkeypatch):
    from farm.api import situations as api
    called=[]
    def save(rule, **kw):
        called.append((rule,kw));return {'saved':True,'rule':rule,'revision':'v2'}
    monkeypatch.setattr(api.situations,'save_rule',save)
    assert api.update('r1',{'rule':{'scope':'application','package':'com.demo'},
        'scenario':'catalog','expected_revision':'v1','command_id':'move'})['saved']
    assert called[0][0]['id']=='r1'
    assert called[0][1]=={'scenario':'catalog','expected_revision':'v1','command_id':'move'}


def test_rule_summary_uses_exact_revision_history(tmp_path,monkeypatch):
    import json
    from farm.api import situations as api
    monkeypatch.setattr(api.config,'ARTIFACTS_DIR',tmp_path)
    job=tmp_path/'job1';job.mkdir()
    (job/'situations.jsonl').write_text('\n'.join(json.dumps(row) for row in [
        {'rule_id':'r1','revision':'old','outcome':'result_failed','at':1},
        {'rule_id':'r1','revision':'v2','outcome':'verified','at':2}]))
    monkeypatch.setattr(api.situations,'list_rules',lambda **kw:{'rules':[{'id':'r1','revision':'v2'}],'revision':'all'})
    result=api.rules('catalog','com.demo')
    assert result['rules'][0]['last_outcome']=='Сработало автоматически'
    assert result['rules'][0]['last_at']==2
    assert len(api.history('r1','v2')['events'])==1
