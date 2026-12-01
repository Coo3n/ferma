"""Behavioral Node regressions for stale launch readiness and deleted details."""
import subprocess
from pathlib import Path

from _node import require_node

JS = Path(__file__).resolve().parents[2] / "frontend/js"


def test_run_autobind_keeps_selection_and_dialog_ownership():
    script = r"""
const fs=require('fs'),vm=require('vm'),assert=require('assert');
const nodes={rdScen:{value:'one'},rdGo:{disabled:false},modal:{classList:{contains:()=>true}}};
const requests=[],notices=[];
const ctx={window:{},S:{scenarios:[{key:'one',needs_accounts:['vk']}],
 devices:[{serial:'a',online:false}],hidden:new Set()},$:id=>nodes[id],
 t:k=>k,PLATFORM_NAMES:{vk:'VK'},toast:(...args)=>notices.push(args),
 post:(url,payload)=>new Promise((resolve,reject)=>requests.push({url,payload,resolve,reject}))};
vm.createContext(ctx);vm.runInContext(fs.readFileSync(process.argv[1],'utf8'),ctx);
vm.runInContext('RD.picked=new Set(["a"]);this.refreshes=0;rdRefresh=()=>refreshes++;rdRenderCheck=()=>{}',ctx);
(async()=>{
 const empty=ctx.rdAutobind('vk');
 assert.equal(requests.length,0,'empty choice must not invoke a farm-wide autobind');
 await empty;
 ctx.S.devices[0].online=true;
 const first=ctx.rdAutobind('vk');ctx.rdAutobind('vk');
 assert.equal(requests.length,1,'double click sent duplicate bindings');
 assert.deepEqual(Array.from(requests[0].payload.serials),['a']);
 nodes.rdScen={value:'one'};const noticesBefore=notices.length;
 requests[0].resolve({count:1});await first;
 assert.equal(ctx.refreshes,1,'reopened choice needs a fresh preflight after binding');
 assert.equal(notices.length,noticesBefore,'late binding reported into replacement dialog');
 const failing=ctx.rdAutobind('vk');requests[1].reject(Error('offline'));await failing;
 assert.equal(notices.at(-1)[0],'offline');
 const retry=ctx.rdAutobind('vk');assert.equal(requests.length,3,'failed binding blocked retry');
 requests[2].resolve({count:0});await retry;
 assert.ok(ctx.refreshes>0,'current binding did not refresh readiness');
 const changed=ctx.rdAutobind('vk');ctx.S.devices[0].online=false;
 const before=ctx.refreshes;requests[3].resolve({count:1});await changed;
 assert.equal(ctx.refreshes,before,'late binding applied to changed selection');
 console.log('autobind cases complete');
})().catch(e=>{console.error(e);process.exitCode=1});
"""
    result = subprocess.run([require_node(), "-e", script, str(JS / "rundialog.js")],
                            capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    assert "autobind cases complete" in result.stdout


def test_run_dialog_invalidates_old_preflight_and_ignores_late_errors():
    script = r"""
const fs=require('fs'),vm=require('vm'),assert=require('assert');
const nodes={rdGo:{disabled:false},rdCheck:{},rdScen:{value:'one'},
 modal:{classList:{contains:()=>true}},rdTrialRow:{hidden:true},rdTrial:{checked:false},rdRepeat:{value:'1',removeAttribute(){},setAttribute(){},focus(){}}};
const requests=[],runs=[],runResponses=[],storage=new Map();
const ctx={window:{},navigator:{locks:{request:async(key,fn)=>fn()}},crypto:{randomUUID:()=> 'ordinary-1'},store:{get:(k,d)=>storage.has(k)?JSON.parse(storage.get(k)):d,set:(k,v)=>storage.set(k,JSON.stringify(v))},S:{scenarios:[{key:'one',params:{}},{key:'two',params:{}}],
 devices:[{serial:'a',online:true},{serial:'b',online:true}],hidden:new Set()},
 $:id=>nodes[id],setTimeout,clearTimeout,t:k=>k,esc:String,
 setHTML:(el,s)=>el.innerHTML=s,disableWithReason:(el,off)=>el.disabled=off,
 paramsRead:()=>({}),closeModal(){},toast(){},showRuns(){},
 post:async(url,payload)=>{if(url==='/api/run'){runs.push(payload);return new Promise(resolve=>runResponses.push(resolve));}
 return new Promise((resolve,reject)=>requests.push({resolve,reject,payload}));}};
vm.createContext(ctx);vm.runInContext(fs.readFileSync(process.argv[1],'utf8'),ctx);
vm.runInContext('rdRenderTrial=()=>{}',ctx);
// Isolate account preflight races after the Android gate (covered separately).
ctx.rdReadinessFor=()=>({loading:false,hasErrors:false});
(async()=>{
 vm.runInContext("RD.picked=new Set(['a'])",ctx);
 const first=ctx.rdPreflight();requests[0].resolve({counts:{ready:1},devices:{a:{status:'ready'}}});await first;
 assert.equal(nodes.rdGo.disabled,false);
 vm.runInContext("RD.picked=new Set(['b']);rdRefresh();clearTimeout(RD.timer)",ctx);
 assert.equal(nodes.rdGo.disabled,true,'choice change must disable launch immediately');
 assert.equal(ctx.rdRunnable().length,0,'old phones must no longer be runnable');
 await ctx.rdGo();assert.equal(runs.length,0);
 const second=ctx.rdPreflight();requests[1].resolve({counts:{ready:1},devices:{b:{status:'ready'}}});await second;
 assert.deepEqual(Array.from(ctx.rdRunnable()),['b']);
 // Old failure must not erase readiness of a newer request.
 const old=ctx.rdPreflight(),current=ctx.rdPreflight();
 requests[3].resolve({counts:{ready:1},devices:{b:{status:'ready'}}});await current;
 requests[2].reject(new Error('old failure'));await old;
 assert.equal(nodes.rdGo.disabled,false);assert.deepEqual(Array.from(ctx.rdRunnable()),['b']);
 // Old success must not apply during the debounce before the new request starts.
 const late=ctx.rdPreflight();
 vm.runInContext("RD.picked=new Set(['a']);rdRefresh();clearTimeout(RD.timer)",ctx);
 requests[4].resolve({counts:{ready:1},devices:{b:{status:'ready'}}});await late;
 assert.equal(nodes.rdGo.disabled,true);assert.equal(ctx.rdRunnable().length,0);
 // The same readiness must not apply to another scenario, even without onchange.
 const fresh=ctx.rdPreflight();requests[5].resolve({counts:{ready:1},devices:{a:{status:'ready'}}});await fresh;
 nodes.rdScen.value='two';assert.equal(ctx.rdRunnable().length,0);
 // Re-rendering readiness while the first POST is pending must not allow a duplicate.
 nodes.rdScen.value='one';const launch=ctx.rdGo();await new Promise(setImmediate);ctx.rdRenderCheck();
 assert.equal(nodes.rdGo.disabled,true);await ctx.rdGo();assert.equal(runs.length,1);
 runResponses[0]({ok:true,command_id:'ordinary-1',batch:'batch',jobs:[{id:'one',batch:'batch'}]});await launch;
 // A fresh modal owns this subsequent readiness check; accepted owners cannot rerun.
 nodes.rdScen={value:'one'};
 // Polling can change readiness without firing a dialog input event. Clicking
 // the still-visible action must recheck rather than silently doing nothing.
 ctx.S.devices[0].online=false;
 await ctx.rdGo();
 assert.equal(nodes.rdGo.disabled,true,'stale launch button did not refresh readiness');
 assert.equal(runs.length,1,'changed readiness launched without a new check');
 vm.runInContext('clearTimeout(RD.timer)',ctx);
})().catch(e=>{console.error(e);process.exitCode=1;});
"""
    result = subprocess.run([require_node(), "-e", script, str(JS / "rundialog.js")],
                            capture_output=True, text=True)
    assert result.returncode == 0, result.stderr


def test_stale_popup_responses_do_not_restore_or_hide_other_scenario():
    script = r"""
const fs=require('fs'),vm=require('vm'),assert=require('assert');
const nodes={scSteps:{hidden:false},scPopups:{hidden:false,innerHTML:''}};
const requests=[];
const ctx={window:{},S:{scenario:'old'},$:id=>nodes[id],esc:String,t:k=>k,setHTML:(el,s)=>el.innerHTML=s,
 api:url=>new Promise((resolve,reject)=>requests.push({resolve,reject,url}))};
vm.createContext(ctx);
for(const path of process.argv.slice(1))vm.runInContext(fs.readFileSync(path,'utf8'),ctx);
ctx.popRuleRow=()=>'<li>current rule</li>';
(async()=>{
 const old=ctx.popScenarioLoad('old');
 ctx.S.scenario='code';
 await ctx.renderScenarioSteps({key:'code',editable:false});
 requests[0].resolve({rules:[],packages:[],off:false});await old;
 assert.equal(nodes.scPopups.hidden,true,'late success must not reopen hidden old rules');
 ctx.S.scenario='old';const failed=ctx.popScenarioLoad('old');
 ctx.S.scenario='current';const current=ctx.popScenarioLoad('current');
 requests[2].resolve({rules:[{id:'current'}],packages:[],off:false});await current;
 assert.equal(nodes.scPopups.hidden,false);
 requests[1].reject(new Error('old failure'));await failed;
 assert.equal(nodes.scPopups.hidden,false,'late failure must not hide current rules');
})().catch(e=>{console.error(e);process.exitCode=1;});
"""
    result = subprocess.run([require_node(), "-e", script, str(JS / "scenarios.js"), str(JS / "popups.js")],
                            capture_output=True, text=True)
    assert result.returncode == 0, result.stderr


def test_missing_scenario_clears_step_and_popup_details():
    script = r"""
const fs=require('fs'),vm=require('vm'),assert=require('assert');
const nodes={scParams:{innerHTML:'old'},scSteps:{innerHTML:'old steps',hidden:false},
 scPopups:{innerHTML:'old rules',hidden:false}};
const ctx={window:{},S:{scenario:null,scenarios:[]},POP:{scenKey:'deleted'},$:id=>nodes[id],setHTML:(el,s)=>el.innerHTML=s};
vm.createContext(ctx);vm.runInContext(fs.readFileSync(process.argv[1],'utf8'),ctx);
ctx.renderParams();
assert.equal(nodes.scParams.innerHTML,'');
assert.equal(nodes.scSteps.hidden,true);assert.equal(nodes.scSteps.innerHTML,'');
assert.equal(nodes.scPopups.hidden,true);assert.equal(nodes.scPopups.innerHTML,'');
assert.equal(ctx.POP.scenKey,null);
"""
    result = subprocess.run([require_node(), "-e", script, str(JS / "scenarios.js")],
                            capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
