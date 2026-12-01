"""Start must not infer empty data or submit anything while rendering."""
import subprocess
from pathlib import Path
from _node import require_node
ROOT = Path(__file__).resolve().parents[2]
SCRIPT = r"""
const fs=require('fs'),vm=require('vm'),assert=require('assert');
let calls=[], paints=0;const box={innerHTML:''};
const ctx={S:{devices:[],scenarios:[],jobs:[],hidden:new Set()},$:()=>box,esc:String,t:(k,p)=>k+(p?JSON.stringify(p):''),
setHTML:(e,h)=>{paints++;e.innerHTML=h},openRunDialog:()=>calls.push('run'),showView:v=>calls.push(v),deviceConnectOpen:()=>calls.push('connect')};
ctx.window=ctx;vm.createContext(ctx);vm.runInContext(fs.readFileSync(process.argv[1],'utf8'),ctx);
ctx.startRender();assert(box.innerHTML.includes('start.loading'));assert(!box.innerHTML.includes('start.no_phones'));assert.deepEqual(calls,[]);
ctx.S.scenariosLoaded=true;ctx.S.devicesLoaded=true;ctx.startRender();assert(box.innerHTML.includes('start.connect'));
ctx.startRun();assert.deepEqual(calls,[ctx.S.scenarios.length ? 'scen' : 'gallery']);calls=[];
ctx.S.devices=[{serial:'a',online:true}];ctx.startRun();assert.deepEqual(calls,['gallery']);calls=[];ctx.S.devices=[];
ctx.S.scenarios=[{key:'a'}];ctx.startRender();assert(box.innerHTML.includes('start.connect'));ctx.startRun();assert.deepEqual(calls,[ctx.S.scenarios.length ? 'scen' : 'gallery']);calls=[];
ctx.S.devicesError=true;ctx.startRender();assert(box.innerHTML.includes('start.devices_error'));ctx.startTaskOpen();assert.deepEqual(calls,[]);
ctx.S.scenariosError=true;ctx.startRender();assert(box.innerHTML.includes('start.scenarios_error'));ctx.startTaskOpen();assert.deepEqual(calls,[]);
ctx.S.scenariosError=false;ctx.S.devicesError=false;ctx.S.devices=[{serial:'a',online:true}];ctx.S.jobsLoaded=true;ctx.S.jobs=[{status:'held'},{status:'running'}];
ctx.S.startStatus={running:1,queued:0,held:1};ctx.startRender();assert(box.innerHTML.includes('start.held'));assert(!box.innerHTML.includes('start.active_known'));assert.deepEqual(calls,[]);
const before=paints;ctx.startRender();assert.equal(paints,before,'unchanged poll must preserve DOM');
ctx.startRun();assert.deepEqual(calls,['scen'],'library must remain reachable without a direct hash');
assert.equal((box.innerHTML.match(/class="primary"/g)||[]).length,1);
// A recoverable wizard input must be visible before offering another task field.
let restored=false;
ctx.aiInputDraftRestore=()=>{restored=true};ctx.aiHasDraft=()=>restored;
calls=[];ctx.startRender();
assert(box.innerHTML.includes('start.resume_task'),'saved task not exposed on entry');
assert(!box.innerHTML.includes('id="startTask"'),'new input would be ignored by wizard restore');
assert.deepEqual(calls,[],'restoration must not navigate or launch');
"""
def test_start_known_state_and_no_automatic_actions():
    result = subprocess.run([require_node(), '-e', SCRIPT, str(ROOT / 'frontend/js/start.js')], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
