"""One-click review of sibling attempts without replaying phone actions."""
import subprocess
from pathlib import Path

from _node import require_node


def test_repeats_are_per_phone_and_revision_and_filters_do_not_renumber():
    script = r"""
const assert = require('node:assert/strict'), vm = require('node:vm');
const S = {jobs:[],job:'third',runBatch:'batch'};
const ctx = {S,document:{},window:{},jobStatusWord:s=>s,esc:String,
    t:(key,p={})=>key + '(' + Object.values(p).join(',') + ')'};
vm.createContext(ctx);
vm.runInContext(require('node:fs').readFileSync(process.argv[1],'utf8'),ctx);
const base={batch:'batch',serial:'one',scenario_key:'wb',scenario_name:'WB',
    execution_revision:'version',execution_bundle_revision:'bundle',params:{text:'never_display'},
    account_bindings:[{id:'secret_id'}],created_at:1,status:'failed',step_index:4};
const first={...base,id:'first'}, second={...base,id:'second',created_at:2};
const third={...base,id:'third',created_at:3,status:'passed'};
const others=[{serial:'two'},{batch:'other'},{execution_revision:'other'},{execution_bundle_revision:'other'},
  {task_package_id:'table'},{resume:{enabled:true}},{stop_step:3},{params:{text:'changed'}},
  {account_bindings:[]},{scenario_key:'other'}].map((row,i)=>({...base,...row,id:'other'+i}));
S.jobs=[third,...others,second,first];
const before=S.jobs.map(j=>j.id);
assert.equal(ctx.jobRepeatIndex(S.jobs).size,3);
assert.deepEqual(S.jobs.map(j=>j.id),before);
const html=ctx.jobCard(second,true);
assert.match(html,/aria-label="[^"]*jobs.repeat_position\(2,3\)/);
assert(!html.includes('never_display') && !html.includes('secret_id'));
assert.match(ctx.jobRepeatSummary(third),/jobs.repeat_target\(2,jobs.history_step\(5\)\)/);
assert.match(ctx.jobRepeatSummary(second),/jobs.repeat_same_step\(5,2\)/);
assert.match(ctx.jobRepeatSummary(second),/data-id="third"/);
const opened=[];ctx.pickJob=(id,focus)=>opened.push([id,focus]);
ctx.jobRepeatOpen('other1');
assert.equal(opened.length,0);
ctx.jobRepeatOpen('second');
assert.deepEqual(opened,[['second',true]]);
vm.runInContext("JOB_FILTER.status='passed';JOB_FILTER.direct=true",ctx);
assert.match(ctx.jobRepeatSummary(third),/jobs.repeat_position\(3,3\)/);
assert(!ctx.jobRepeatSummary(third).includes('<button'));
ctx.jobRepeatOpen('second');assert.equal(opened.length,1);
S.jobs=[third];
assert.equal(ctx.jobRepeatSummary(third),'','old index expires on poll');
vm.runInContext("JOB_FILTER.status='';JOB_FILTER.direct=false",ctx);
const draft={...first,origin:'recorder_draft',batch:'draft1'};
const retest={...third,origin:'recorder_draft',batch:'draft2'};
S.jobs=[retest,draft,{...draft,id:'other',batch:'different',execution_bundle_revision:'changed'}];
S.runBatch='draft2';
assert.match(ctx.jobRepeatSummary(retest),/jobs.repeat_comparable\(\) · 2\/2/);
ctx.jobRepeatOpen('first');
assert.equal(S.runBatch,'draft1');
assert.deepEqual(opened.at(-1),['first',true]);
S.jobs=[{...draft,execution_revision:''},{...retest,execution_revision:''}];
assert.equal(ctx.jobRepeatIndex(S.jobs).size,0);
const compare=[1,2,3].map(i=>({...third,id:'run'+i,batch:'batch'+i,
  params:i===2?{term:'x',lang:'ru'}:{lang:'ru',term:'x'},created_at:i,duration:20+i}));
S.jobs=compare;
const series=ctx.jobRepeatSummary(compare[2]);
assert.match(series,/jobs.repeat_comparable\(\) · 3\/3/);
assert.match(series,/data-id="run2"/);
assert.match(series,/22 с/);
S.job='run3';S.runBatch='batch3';ctx.jobRepeatOpen('run2');
assert.equal(S.runBatch,'batch2');
assert.deepEqual(opened.at(-1),['run2',true]);
for(const missing of [{execution_revision:''},{execution_bundle_revision:''},{params:undefined},{params:null},
                       {execution_revision:'  '},{batch:''},{trial:{rest:3}},{serial:''}]) {
    const rows=compare.map(row=>({...row,...missing}));
    assert.equal(ctx.jobRepeatIndex(rows).size,0);
}
for(const changed of [{serial:'two'},{scenario_key:'alt'},{params:{term:'other'}},
                       {execution_revision:'alt'},{execution_bundle_revision:'alt'},{speed:0.5},
                       {account_bindings:[]},{stop_step:2},{start_step:1}]) {
    const rows=[compare[0],{...compare[1],...changed}];
    assert.equal(ctx.jobRepeatIndex(rows).size,0);
}
S.jobs=[...compare,{...compare[0],id:'four',serial:'other'}];
assert(!ctx.jobRepeatIndex(S.jobs).has('run1'),'multi-phone batch cannot be treated as an individual run');
assert.equal(ctx.jobRepeatIndex(S.jobs).size,2);
S.jobs=Array.from({length:1000},(_,i)=>({...base,id:'j'+i,created_at:1000-i}));
assert.equal(ctx.jobRepeatIndex(S.jobs).size,1000);
assert.strictEqual(ctx.jobRepeatIndex(S.jobs),ctx.jobRepeatIndex(S.jobs),'one index for the full poll');
"""
    path = Path(__file__).resolve().parents[2] / "frontend/js/jobs.js"
    subprocess.run([require_node(), "-e", script, str(path)], check=True)
