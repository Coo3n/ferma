"""Stable failure identity and read-only handoff into the scenario editor."""
from pathlib import Path
import subprocess
from types import SimpleNamespace

from _node import require_node
from farm.devices.runner import Job, _open_step


def test_timeline_preserves_accepted_step_uid_only():
    for uid in ('stable-123', None, 'invalid id'):
        job = Job('demo', 'demo', 'Demo', 'A', 'Phone', {})
        job._scenario = SimpleNamespace(execution_recipe={'steps': [{'uid': uid}]})
        _open_step(job, 0, ['Play'])
        assert job.timeline[0].get('uid') == (uid if uid == 'stable-123' else None)


def test_editor_uses_stable_uid_and_returns_to_original_job():
    script = r"""
const assert=require('assert'),vm=require('vm'),fs=require('fs');
let button, calls=[];
const c={document:{createElement(){return {}}},$:id=>({appendChild:b=>button=b}),
 REC:{edit:null,steps:[]},S:{job:'j',devices:[{serial:'A',online:true}],hidden:new Set()},
 openDevice:serial=>calls.push(serial),editScenario:(key,ctx)=>calls.push(ctx),
 recRunShow:i=>calls.push(i),recBanner:msg=>calls.push(msg),showView:v=>calls.push(v),
 pickPhone:(title,cb,force)=>calls.push(force),toast:()=>{}};
c.window=c;vm.createContext(c);vm.runInContext(fs.readFileSync(process.argv[1],'utf8'),c);
c.pickJob=id=>calls.push(id);
vm.runInContext("jobStepView.data={id:'j',status:'failed',scenario_key:'scenario',serial:'A',timeline:[{status:'failed',i:1,uid:'b'}]}",c);
c.editScenarioFromJob('old');assert.equal(calls.length,0);
c.editScenarioFromJob('j');assert.equal(calls[0],'A');const ctx=calls[1];
c.REC.edit={key:'scenario'};c.REC.steps=[{uid:'b'},{uid:'a'}];
c.jobFocusEditor(ctx);assert.equal(calls[2],0);
button.onclick();assert.deepEqual(calls.slice(-2),['jobs','j']);
calls=[];c.jobFocusEditor({...ctx,uid:'removed'});assert.equal(calls.length,1);assert.match(calls[0],/определить шаг/);
c.S.devices[0].busy_job='busy';c.editScenarioFromJob('j');assert.equal(calls.at(-1),true);
"""
    js = Path(__file__).resolve().parents[2] / 'frontend/js/jobs.js'
    result = subprocess.run([require_node(), '-e', script, str(js)], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr


def test_help_shortcut_opens_single_hold_or_lists_only_holds():
    script = r"""
const assert=require('assert'),vm=require('vm'),fs=require('fs');
let calls=[];
const nodes={mBody:{},mTitle:{},mActs:{}};
const c={document:{},$:id=>nodes[id],esc:String,S:{jobs:[{id:'one',status:'held',step_index:2,serial:'A'},{id:'completed',status:'passed'}]},
 openModal:()=>calls.push('modal')};
c.window=c;vm.createContext(c);vm.runInContext(fs.readFileSync(process.argv[1],'utf8'),c);
c.pickJob=(id,focus)=>calls.push([id,focus]);c.jobHelpOpen();
assert.deepEqual(calls,[['one',true]]);
c.S.jobs.push({status:'held',id:'two',serial:'B'});c.jobHelpOpen();
assert.equal(calls.at(-1),'modal');
assert.ok(nodes.mBody.innerHTML.includes('Шаг 3'));
assert.ok(!nodes.mBody.innerHTML.includes('completed'));
assert.equal((nodes.mBody.innerHTML.match(/data-id=/g)||[]).length,2);
"""
    js = Path(__file__).resolve().parents[2] / 'frontend/js/jobs.js'
    result = subprocess.run([require_node(), '-e', script, str(js)], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
