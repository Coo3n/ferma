"""Farm handoff requires current complete evidence and never starts devices."""
import subprocess
from pathlib import Path
from _node import require_node

JS = Path(__file__).resolve().parents[2] / 'frontend/js/ai-wizard.js'
SCRIPT = r"""
const fs=require('fs'),vm=require('vm'),assert=require('assert');
let opened=[],reload=async()=>{},recipe=async()=>({revision:'aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa'});
let reads=[];
const node={hidden:false,classList:{remove(){}}};
const ctx={t:k=>k,esc:String,$:()=>node,window:{},clearTimeout(){},
 api:async path=>{reads.push(path);return recipe()},
 S:{scenarios:[{key:'A'}]},loadScenarios:()=>reload(),openRunDialog:o=>opened.push(o)};
vm.createContext(ctx);
vm.runInContext(fs.readFileSync(process.argv[1],'utf8')+`
 aiRender=()=>{}; this.f={W,aiFarmReadiness,aiOpenFarmRun,aiRunPanel};`,ctx);
const {W,aiFarmReadiness:ready,aiOpenFarmRun:open,aiRunPanel:panel}=ctx.f;
function reset(){opened=[];reads=[];recipe=async()=>({revision:'aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa'});reload=async()=>{};ctx.S.scenariosError=false;ctx.S.scenarios=[{key:'A'}];
 Object.assign(W,{open:true,saved:true,dirty:false,key:'A',version:'vA',serial:'p',session:1,
 editSeq:0,req:{},busy:{},expectedForm:null,returnView:null,
 steps:[{kind:'key',args:{name:'home'}}],run:{run_id:'r',job_id:'abc123',execution_revision:'aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa',status:'passed',version:'vA',serial:'p',
 is_current:true,partial_run:false,review_required:false,operator_actions:[],review_flags:[],
 timeline:[{i:0,status:'ok',degraded:false}]}});
}
async function main(){
 reset();assert(ready().ready);assert.equal(ready().outcome,'unset');
 assert(panel().includes('data-act="farm"'),'success has no visible handoff');
 assert(panel().includes('не подтверждён'),'execution was presented as a confirmed outcome');
 for(const change of [()=>W.dirty=true,()=>W.saved=false,()=>W.run.version='old',()=>W.run.serial='other',
 ()=>W.run.is_current=false,()=>W.run.partial_run=true,()=>delete W.run.review_required,()=>delete W.run.execution_revision,()=>delete W.run.job_id,
 ()=>W.run.operator_actions=[{}],()=>W.run.review_flags=['fallback'],()=>W.run.timeline=[],
 ()=>W.run.timeline[0].status='skipped',()=>W.run.timeline[0].degraded=true,()=>W.busy.draft=true]){
  reset();change();assert(!ready().ready);await open();assert.equal(opened.length,0);
 }
 reset();W.steps.push({kind:'wait',args:{timeout:20,on_fail:'fail'},any:['text="Готово", packageName="org.example.app"']});
 W.run.timeline.push({i:1,status:'ok',degraded:false});assert(ready().ready);assert.equal(ready().outcome,'found');
 W.run.timeline[1].status='retried';assert(!ready().ready,'final assertion must be explicitly confirmed');
 reset();await open();assert.equal(opened.length,1);assert.equal(opened[0].scenario,'A');
 assert.equal(opened[0].serials.length,0);assert.equal(opened[0].expected_revision,'aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa');
 assert(reads.includes('/api/recorder/recipe/A?job_id=abc123'),'did not compare with accepted execution');assert.equal(W.open,false);
 for(const change of [()=>W.dirty=true,()=>W.version='vB',()=>W.session++,()=>W.run={...W.run},
 ()=>ctx.S.scenariosError=true,()=>ctx.S.scenarios=[],()=>W.open=false]){
  reset();let resolve;reload=()=>new Promise(r=>resolve=r);const pending=open();
  await open();change();resolve();await pending;assert.equal(opened.length,0,'late handoff');
 }
 reset();let resolve;reload=()=>new Promise(r=>resolve=r);const first=open();await open();
 resolve();await first;assert.equal(opened.length,1,'double click opened two dialogs');
 reset();recipe=async()=>({revision:'bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb'});await open();assert.equal(opened.length,0,'changed saved revision used old trial');
 assert(W.open);assert(W.runMsg);
 reset();recipe=async()=>{throw Error('Сценарий изменился')};await open();assert.equal(opened.length,0);
 reset();let releaseRecipe,entered;const started=new Promise(r=>entered=r);
 recipe=()=>new Promise(r=>{releaseRecipe=r;entered()});const checking=open();
 await started;W.dirty=true;releaseRecipe({revision:'aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa'});await checking;
 assert.equal(opened.length,0,'edited wizard opened after recipe check');
 reset();reload=async()=>{throw Error('offline')};await open();assert.equal(opened.length,0);assert(W.open);assert(W.runMsg);
}
main().then(()=>console.log('handoff checks complete')).catch(e=>{console.error(e);process.exitCode=1});
"""

def test_farm_handoff_requires_current_complete_evidence():
    run = subprocess.run([require_node(), '-e', SCRIPT, str(JS)], capture_output=True, text=True)
    assert run.returncode == 0, run.stdout + run.stderr
    assert 'handoff checks complete' in run.stdout, 'async checks did not finish'
