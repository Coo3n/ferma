"""Advisory queue and scenario estimates from retained data only."""
import json
from pathlib import Path
import subprocess
from types import SimpleNamespace
from threading import RLock

import pytest
from fastapi import HTTPException

from _node import require_node
from farm.api import queue_forecast as api
from farm.devices.runner import Job


def setup_history(monkeypatch, tmp_path):
    path = tmp_path / 'recording.py'
    path.write_text('# example')
    revision = api.save.execution_revision(path)
    sc = SimpleNamespace(key='scenario', params={'limit': {'default': 2}}, error='',
                         path=str(path), recorded=True, execution_bundle_revision='bundle',
                         execution_revision=revision)
    monkeypatch.setattr(api.scenarios, 'get', lambda key: sc)
    monkeypatch.setattr(api.execution, 'freeze', lambda *_: pytest.fail('must not freeze or dispatch'))
    monkeypatch.setattr(api.execution, 'bundle_info', lambda *args, **kwargs: {'revision':'bundle'})
    bindings = [{'id':'private-identity', 'serial':'available', 'platform':'tg'}]
    monkeypatch.setattr(api.accounts, 'snapshot_bindings', lambda serials: {k: bindings for k in serials})
    jobs = {}
    for i, duration in enumerate([20, 50, 30, 0]):
        job = Job(str(i), 'scenario', 'private-name', 'available', 'Device', {'limit':2,'title':'private-text'},
                  _scenario=sc, status='passed' if duration else 'queued', started_at=200.,
                  finished_at=200.+duration if duration else None, speed=1.0, account_bindings=bindings,
                  step_total=1, timeline=[{'i':0, 'status':'ok'}])
        jobs[job.id] = job
    device = SimpleNamespace(serial='available', name='Phone', state='device', enabled=True,
                             rest='', busy_job=None, busy_action=False)
    monkeypatch.setattr(api, 'runner', SimpleNamespace(_lock=RLock(),jobs=jobs))
    monkeypatch.setattr(api.registry, 'all', lambda:[device])
    return jobs,device,dict(scenario='scenario',serials=['available'],params={'title':'private-text'})


def test_preview_never_inserts_job_and_separates_queue_from_duration(monkeypatch,tmp_path):
    jobs,device,payload=setup_history(monkeypatch,tmp_path)
    result=api.run_preview(payload)
    row=result['devices'][0]
    assert row['waiting_seconds']==30 and row['seconds']==30 and row['sample_count']==3
    assert 'private-' not in json.dumps(result) and 'params' not in json.dumps(result)
    assert len(jobs)==4 and jobs['3'].status=='queued'
    changed=api.run_preview(dict(payload,params={'title':'different'}))['devices'][0]
    assert changed['waiting_seconds']==30 and changed['seconds'] is None
    jobs['0'].review_flags=['fallback']
    row=api.run_preview(payload)['devices'][0]
    assert row['sample_count']==2 and row['seconds'] is None and row['waiting_seconds'] is None
    jobs.pop('3')
    assert api.run_preview(payload)['devices'][0]['waiting_seconds']==0
    device.lab_block_reason='lab'
    assert api.run_preview(payload)['devices'][0]['waiting_seconds'] is None


def test_preview_requires_revision_parameters_and_accounts(monkeypatch,tmp_path):
    jobs,_,payload=setup_history(monkeypatch,tmp_path)
    monkeypatch.setattr(api.accounts, 'snapshot_bindings', lambda _: {'available':[]})
    assert api.run_preview(payload)['devices'][0]['seconds'] is None
    monkeypatch.setattr(api.accounts, 'snapshot_bindings', lambda _: {'available':jobs['0'].account_bindings})
    (tmp_path/'recording.py').write_text('# changed')
    assert api.run_preview(payload)['devices'][0]['seconds'] is None
    assert api.run_preview(dict(payload,serials=['missing']))['devices'][0]['state']=='offline'
    with pytest.raises(HTTPException):
        api.run_preview(dict(payload,serials=['test']*201))


def test_preview_browser_accepts_only_current_selection():
    script = r"""
const assert=require('node:assert/strict'), vm=require('node:vm'), fs=require('node:fs');
const box={isConnected:true},nodes={rdEstimate:box,rdScen:{},rdRepeat:{value:'1'},
    modal:{classList:{contains:()=>true}}};
let active=['a'],timers=[],calls=[];
const ctx={setTimeout:cb=>timers.push(cb),clearTimeout:()=>{},RD:{check:{devices:{}},flow:true,flowStep:1},
    S:{devices:[{serial:'a',name:'A'},{serial:'b',name:'B'}]},
    $:id=>nodes[id],esc:String,rdScenario:()=>({key:'s'}),rdUnconfirmedCommand:()=>false,rdParams:()=>({}),
    rdRunnable:()=>active,post:(url,body)=>new Promise(resolve=>calls.push({url,body,resolve}))};
vm.createContext(ctx);vm.runInContext(fs.readFileSync(process.argv[1],'utf8'),ctx);
(async()=>{
    ctx.runEstimateRefresh();assert.equal(timers.length,0);
    ctx.RD.flowStep=2;ctx.runEstimateRefresh();ctx.runEstimateRefresh();assert.equal(timers.length,1);
    const stale=timers.shift()();
    active=['b'];ctx.runEstimateRefresh();const current=timers.shift()();
    assert.equal(calls.length,2);
    assert(calls.every(c=>c.url==='/api/queue-forecast/preview'));
    const data={minimum_samples:3,devices:[{serial:'b',seconds:70,sample_count:4,waiting_seconds:30}]};
    calls[1].resolve(data);await current;
    assert.match(box.innerHTML,/Очередь ≈ 30 с/);
    assert.match(box.innerHTML,/Сценарий ≈ 1 мин 10 с/);
    const stable=box.innerHTML;
    calls[0].resolve({});await stale;assert.equal(box.innerHTML,stable);
    const html=ctx.runEstimateHtml({...data,devices:[...data.devices,{serial:'a',waiting_seconds:0,sample_count:1,seconds:null}]},
        {payload:{serials:['a','b']},trial:'a',repeat:2});
    assert.match(html,/Проба · A · Без очереди · Мало истории · 1 из 3/);
    assert.match(html,/остальные телефоны ждут пробу/i);
    assert.match(html,/Повторов на телефон — 2/);
    ctx.RD.flowStep=1;ctx.runEstimateRefresh();assert.equal(box.hidden,true);
})().catch(err=>{console.error(err);process.exitCode=1});
"""
    js=Path(__file__).resolve().parents[2]/'frontend/js/run-estimate.js'
    subprocess.run([require_node(),'-e',script,str(js)],check=True,timeout=10)
