"""Independent run review: observable API contracts under operator races."""
import subprocess
from pathlib import Path

import pytest

from _node import require_node


JS = Path(__file__).resolve().parents[2] / "frontend" / "js"


@pytest.mark.parametrize("outcome", ["success", "failure", "late-success", "late-failure"])
def test_schedule_scenario_change_cannot_duplicate_pending_create(outcome):
    script = r"""
const fs=require('fs'),vm=require('vm'),assert=require('assert');
const nodes={};
for(const id of ['schForm','schName','schScen','schFrom','schTo','schRuns',
                 'schFormError','schSave','schParams','modal']) {
 nodes[id]={value:'',disabled:false,dataset:{},classList:{contains:()=>true},
   querySelector:()=>({dataset:{kind:'all'}}),
   querySelectorAll:sel=>sel.includes('sch-days')?[{dataset:{day:'0'}}]:[],
   appendChild(){}};
}
Object.assign(nodes.schName,{value:'Morning'});
Object.assign(nodes.schScen,{value:'first'});
Object.assign(nodes.schFrom,{value:'10:00'});
Object.assign(nodes.schTo,{value:'14:00'});
Object.assign(nodes.schRuns,{value:'1'});
const payloads=[],pending=[],closed=[],notices=[];
const outcome=process.argv[2];
const c={console,window:{},S:{scenarios:[{key:'first'},{key:'second'}],devices:[]},
 $:id=>nodes[id],t:k=>k,paramsRead:()=>({}),paramsFormHtml:()=>'',
 disableWithReason:(el,disabled)=>{el.disabled=disabled},toast:msg=>notices.push(msg),closeModal:()=>closed.push(true),
 post:(url,data)=>{payloads.push({url,data});return new Promise((resolve,reject)=>pending.push({resolve,reject}))}};
vm.createContext(c);
vm.runInContext(fs.readFileSync(process.argv[1]+'/schedule.js','utf8'),c);
c.loadSchedules=async()=>{};
(async()=>{
 const first=c.schSave(nodes.schSave);
 const oldForm=nodes.schForm,oldButton=nodes.schSave;
 assert.equal(payloads.length,1);
 assert.equal(payloads[0].data.scenario,'first');
 assert.equal(nodes.schSave.disabled,true);
 // The scenario select stays editable while the create request is pending.
 nodes.schScen.value='second';
 c.schParamsRender();
 const second=c.schSave(nodes.schSave);
 const submitted=payloads.length;
 if(outcome.startsWith('late')) {
   // A different modal owns these IDs and has its own pending operation.
   nodes.schForm={dataset:{saving:'true'},appendChild(){throw Error('old response touched new form')}};
   nodes.schSave={disabled:true};nodes.schFormError={textContent:'new form error'};
 }
 pending.forEach(p=>outcome.endsWith('failure')?p.reject(Error('network down')):p.resolve({}));
 await Promise.all([first,second]);
 assert.equal(submitted,1,'changing scenario during POST must not create a second schedule');
 assert.equal(oldForm.dataset.saving,undefined,'settled form lock must be released');
 assert.equal(oldButton.disabled,false);
 if(outcome.startsWith('late')) {
   assert.equal(closed.length,0,'old success must not close the new modal');
   assert.equal(nodes.schForm.dataset.saving,'true','old finally must not unlock new form');
   assert.equal(nodes.schSave.disabled,true);
   assert.equal(nodes.schFormError.textContent,'new form error');
 } else if(outcome==='failure') {
   assert.equal(closed.length,0);assert.equal(nodes.schFormError.textContent,'network down');
   const retry=c.schSave(nodes.schSave);
   assert.equal(payloads.length,2,'failure must permit a retry');
   assert.equal(payloads[1].data.scenario,'second','retry must use the current selection');
   pending.at(-1).resolve({});await retry;
   assert.equal(oldForm.dataset.saving,undefined);assert.equal(oldButton.disabled,false);
 } else assert.equal(closed.length,1);
})().catch(e=>{console.error(e);process.exitCode=1});
"""
    result = subprocess.run(
        [require_node(), "-e", script, str(JS), outcome], capture_output=True, text=True
    )
    assert result.returncode == 0, result.stderr


def test_group_run_zero_repeat_must_not_launch_once():
    script = r"""
const fs=require('fs'),vm=require('vm'),assert=require('assert');
const sel={value:'demo',dataset:{group:'g'}},calls=[];
const nodes={rdRepeat:{value:'0',attrs:{},
 setAttribute(k,v){this.attrs[k]=String(v)},removeAttribute(k){delete this.attrs[k]},
 getAttribute(k){return this.attrs[k]??null},focus(){}},modal:{classList:{contains:()=>true}}};
const c={console,window:{},store:{get:(k,d)=>d},t:k=>k,S:{devices:[{serial:'a',group:'g',online:true}],hidden:new Set()},
 $:id=>nodes[id],document:{querySelectorAll:()=>[sel]},toast(){},closeModal(){},showRuns(){},
 post:async(url,data)=>{calls.push({url,data});return {jobs:[{id:'job'}]}}};
vm.createContext(c);vm.runInContext(fs.readFileSync(process.argv[1]+'/rundialog.js','utf8'),c);
sel._check={devices:{a:{status:'ready'}}};sel._checkKey=c.rdGroupSelectionKey(sel);
(async()=>{
 await c.rdGroupsGo({currentTarget:{disabled:false}});
 assert.equal(calls.length,0,'repeat=0 must not be silently changed into one actual run');
})().catch(e=>{console.error(e);process.exitCode=1});
"""
    result = subprocess.run([require_node(), "-e", script, str(JS)], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr


def test_rerun_deleted_scenario_must_not_launch_different_scenario():
    script = r"""
const fs=require('fs'),vm=require('vm'),assert=require('assert');
const nodes={},calls=[];
for(const id of ['mTitle','mBody','mActs','rdScen','rdGo','rdRepeat','rdFormError','modal'])
 nodes[id]={value:'',disabled:false,classList:{contains:()=>true},removeAttribute(){}};
nodes.rdRepeat.value='1';
const c={console,window:{},FLEET:{},S:{scenarios:[{key:'different',name:'Different'}],
 devices:[{serial:'a',online:true}],hidden:new Set(),selected:new Set(),
 jobs:[{id:'failed',scenario_key:'deleted',serial:'a',params:{}}]},
 $:id=>nodes[id],store:{get:()=>'',set(){}},esc:String,t:k=>k,
 modalSheet(){},openModal(){},closeModal(){},toast(){},showRuns(){},
 post:async(url,data)=>{calls.push({url,data});return {batch:'batch'}}};
vm.createContext(c);
for(const file of ['rundialog','inbox'])vm.runInContext(fs.readFileSync(process.argv[1]+'/'+file+'.js','utf8'),c);
// Isolate the explicit repeat action from DOM layout and readiness polling.
c.rdScenarioChanged=()=>{};c.rdRenderCheck=()=>{};
c.rdRunnable=()=>['a'];c.rdTrialOn=()=>false;c.rdParams=()=>({});
(async()=>{
 c.inboxRerun('failed');
 // Operator confirms the rerun without explicitly selecting a replacement.
 await c.rdGo();
 assert.equal(calls.length,0,'rerun of deleted scenario must not silently submit '+JSON.stringify(calls));
})().catch(e=>{console.error(e);process.exitCode=1});
"""
    result = subprocess.run([require_node(), "-e", script, str(JS)], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
