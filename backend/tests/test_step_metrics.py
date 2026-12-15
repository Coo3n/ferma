from pathlib import Path
import subprocess
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from _node import require_node
from farm.api import jobs


def test_metrics_projection(monkeypatch):
    item = {'i': 1, 'label': 'Test', 'status': 'failed', 'secs': 4}
    fake = SimpleNamespace(status='failed', timeline=[{**item, 'private_screen': True, 'detail': 'secret'},
                                                     {**item, 'open': 123}])
    monkeypatch.setattr(jobs.runner, 'get', {'one': fake, 'two': SimpleNamespace(status='running')}.get)
    assert jobs.step_metrics('one,two,three,one') == {'jobs': [{'id': 'one', 'timeline': [item]}]}
    with pytest.raises(HTTPException):
        jobs.step_metrics(','.join(str(i) for i in range(101)))


def test_metrics_ui():
    path = Path(__file__).resolve().parents[2] / 'frontend/js/step-metrics.js'
    script = r"""
const assert=require('assert'),vm=require('vm'),fs=require('fs');
const ctx={window:{},esc:s=>String(s).replace(/</g,'&lt;')};
vm.createContext(ctx);vm.runInContext(fs.readFileSync(process.argv[1],'utf8'),ctx);
const make=(id,status,extra={})=>({id,scenario_key:'A',status:status==='failed'?'failed':'passed',
    timeline:[{i:2,label:'<test>',status,secs:2,n:3}, {i:1,status:'ok',open:22}],...extra});
const rows=[make('a','ok'),make('a','ok'),make('b','failed'),make('c','retried'),make('d','skipped'),
    make('e','blind'),make('f','ok',{status:'cancelled'}),make('g','ok',{execution_revision:'2'}),
    make('h','skipped',{scenario_key:'B'})];
const summary=ctx.stepMetricsSummarize(rows);
assert.equal(summary.covered,7);assert.equal(summary.items.length,3);
const r=summary.items[0];
assert.equal(r.rate,2/3);assert.equal(r.failure,'b');assert.equal(r.timed,5);assert.equal(r.seconds,10);
assert(!ctx.stepMetricsRow(r).includes('<test>'));
assert.equal(summary.items.find(x=>x.scenario==='B').rate,null);
(async()=>{
 const jobs=Array.from({length:103},(_,i)=>make(String(i),'ok'));
 ctx.api=async url=>({jobs:decodeURIComponent(url.split('=')[1]).split(',').map(i=>jobs[i])});
 const data=await ctx.stepMetricsLoad(jobs,()=>true);
 assert.equal(data.covered,103);
 ctx.api=async url=>{if(url.includes('metrics'))throw {status:404};return jobs[url.split('/').pop()]};
 const fallback=await ctx.stepMetricsLoad(jobs,()=>true);
 assert.equal(fallback.limit,25);assert.equal(fallback.covered,25);
})().catch(err=>{console.error(err);process.exitCode=1});
"""
    subprocess.run([require_node(), '-e', script, str(path)], check=True)
