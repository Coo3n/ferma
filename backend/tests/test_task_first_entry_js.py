"""Task-first entry never replaces work or submits a model/device request."""
import subprocess
from pathlib import Path
from _node import require_node
ROOT = Path(__file__).resolve().parents[2]
SCRIPT = r"""
const fs=require('fs'),vm=require('vm'),assert=require('assert');
let calls=[], paints=0;
const nodes={startContent:{innerHTML:''},'view-scen':{classList:{add(){},remove(){}}},aiWiz:{hidden:true,addEventListener(){}}};
const ctx={console,S:{view:'start',devicesLoaded:true,scenariosLoaded:true,devices:[{serial:'phone',online:true}],scenarios:[],hidden:new Set()},
 $:id=>nodes[id],t:k=>k,esc:String,document:{addEventListener(){}},confirm:()=>true,
 setHTML:(e,h)=>{paints++;e.innerHTML=h},showView:v=>{ctx.S.view=v;calls.push(v)},
 api:()=>{throw Error('entry must not send requests')},clearInterval(){},
 deviceConnectOpen:()=>calls.push('connect'),openRunDialog:()=>calls.push('run')};
ctx.window=ctx;vm.createContext(ctx);
const core=fs.readFileSync(require('path').join(require('path').dirname(process.argv[1]),'core.js'),'utf8');
vm.runInContext(core.match(/^function startPanel\([^]*?^}/m)[0],ctx);

for(const p of process.argv.slice(1))vm.runInContext(fs.readFileSync(p,'utf8'),ctx);
vm.runInContext('aiRender=()=>{};this.W=W;',ctx);
ctx.startRender();assert(nodes.startContent.innerHTML.includes('startTask'));
ctx.startTaskInput('Open settings and return home');
let focused=0,selection;
nodes.startTask={selectionStart:4,selectionEnd:9,focus(){focused++},setSelectionRange(...range){selection=range}};
ctx.document.activeElement=nodes.startTask;
ctx.startRender();assert.equal(focused,1);assert.deepEqual(selection,[4,9]);
ctx.document.activeElement=null;delete nodes.startTask;
assert(nodes.startContent.innerHTML.includes('Open settings and return home'));
ctx.startTaskOpen();assert.equal(ctx.S.view,'scen');assert.equal(ctx.W.task,'Open settings and return home');
assert.equal(ctx.W.stage,0);assert.equal(ctx.W.serial,'phone');assert.deepEqual(calls,['scen']);
Object.assign(ctx.W,{serial:'phone',set:{model:'chosen'},questions:['which?'],answers:['mine']});
ctx.aiClose();assert.equal(ctx.S.view,'start');assert.equal(ctx.W.task,'Open settings and return home');
ctx.startRender();assert(nodes.startContent.innerHTML.includes('start.resume_task'));
assert(!nodes.startContent.innerHTML.includes('id="startTask"'));
ctx.aiOpen({task:'replacement'});assert.equal(ctx.W.task,'Open settings and return home');
assert.equal(ctx.W.serial,'phone');assert.equal(ctx.W.set.model,'chosen');assert.deepEqual(ctx.W.answers,['mine']);
ctx.W.task='';ctx.W.steps=[{kind:'key'}];ctx.aiOpen({task:'replacement'});assert.equal(ctx.W.task,'');
ctx.W.steps=[];ctx.W.key='saved';ctx.aiOpen({task:'replacement'});assert.equal(ctx.W.task,'');
ctx.W.key=null;ctx.W.questions=[];ctx.W.answers=[];ctx.W.dirty=false;ctx.W.stage=0;ctx.W.draftOperation=null;
assert(!ctx.aiHasDraft(),'empty questions must not count as a draft');
ctx.aiOpen({task:'  exact task  '});assert.equal(ctx.W.task,'  exact task  ');assert.equal(ctx.W.serial,'phone');
ctx.aiOpen();ctx.S.view='scen';ctx.aiClose();assert.equal(ctx.S.view,'scen');
ctx.aiOpen({returnView:'fleet'});ctx.S.view='scen';ctx.aiClose();assert.equal(ctx.S.view,'fleet');
// A rejected close stays in the wizard, preserving the return destination.
ctx.aiOpen({returnView:'start'});ctx.S.view='scen';ctx.W.dirty=true;ctx.confirm=()=>false;
ctx.aiClose();assert(ctx.W.open);assert.equal(ctx.S.view,'scen');
ctx.confirm=()=>true;ctx.aiClose();assert.equal(ctx.S.view,'start');
ctx.S.devicesError=true;const before=calls.length;ctx.startTaskOpen();assert.equal(calls.length,before);ctx.S.devicesError=false;
ctx.S.devices=[];ctx.startRender();assert(!nodes.startContent.innerHTML.includes('id="startTask"'));
ctx.startTaskOpen();assert.equal(calls.at(-1),'connect');
assert.equal((nodes.startContent.innerHTML.match(/class="primary"/g)||[]).length,1);
"""
def test_task_entry_preserves_context_and_does_not_send():
    p = subprocess.run([require_node(), '-e', SCRIPT, str(ROOT/'frontend/js/ai-wizard.js'), str(ROOT/'frontend/js/start.js')], capture_output=True, text=True)
    assert p.returncode == 0, p.stderr
