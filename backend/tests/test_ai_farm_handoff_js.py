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
 S:{scenarios:[{key:'A'}],devices:[{serial:'p',name:'Probe',online:true},{serial:'q',name:'Other',online:true}]},loadScenarios:()=>reload(),openRunDialog:o=>opened.push(o)};
vm.createContext(ctx);
vm.runInContext(fs.readFileSync(process.argv[1],'utf8')+`
 aiRender=()=>{}; this.f={W,aiFarmReadiness,aiOpenFarmRun,aiRunPanel,aiStage2,aiSelectPhone,aiTrialRecoveryPanel,aiOutcomeOpen};`,ctx);
const {W,aiFarmReadiness:ready,aiOpenFarmRun:open,aiRunPanel:panel}=ctx.f;
function reset(){opened=[];reads=[];recipe=async()=>({revision:'aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa'});reload=async()=>{};ctx.S.scenariosError=false;ctx.S.scenarios=[{key:'A'}];
 Object.assign(W,{open:true,saved:true,dirty:false,key:'A',version:'vA',serial:'p',session:1,
 editSeq:0,req:{},busy:{},expectedForm:null,outcomePick:null,returnView:null,recoveredJob:null,recoveryMsg:'',
 steps:[{kind:'key',args:{name:'home'}}],run:{run_id:'r',job_id:'abc123',execution_revision:'aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa',status:'passed',version:'vA',serial:'p',
 is_current:true,partial_run:false,review_required:false,operator_actions:[],review_flags:[],
 timeline:[{i:0,status:'ok',degraded:false}]}});
}
async function main(){
 reset();assert(!ready().ready);assert(ready().stepsReady);assert.equal(ready().outcome,'unset');
 await open();assert.equal(opened.length,0,'unchecked result cannot use the verified handoff');
 W.run.trial_finalizing=true;assert(!ready().stepsReady,'a passed status before finalization is not a completed trial');
 await open(true);assert.equal(opened.length,0);
 ctx.localStorage={getItem:()=>null};W.recoveredJob='abc123';W.recoveryMsg='Проверка отправлена на выбранный телефон.';
 assert(!ctx.f.aiTrialRecoveryPanel().includes(W.recoveryMsg),'finished trial repeats the receipt above its result');
 W.run.status='queued';assert(ctx.f.aiTrialRecoveryPanel().includes(W.recoveryMsg),'pending trial keeps its recovery link');
 delete ctx.localStorage;reset();
 let screen=ctx.f.aiStage2()[0];
 assert(screen.indexOf('data-act="expected-editor"')<screen.indexOf('class="ai-tl"'),'result choice precedes completed step details');
 assert(screen.indexOf('data-act="expected-editor"')<screen.indexOf('data-ai-disclosure="repeat-trial"'),'successful steps come before phone picker');
 assert(screen.indexOf('data-ai-disclosure="repeat-trial"')<screen.indexOf('data-act="run"'),'repeat trial is an explicit secondary disclosure');
 assert(!/data-ai-disclosure="repeat-trial"[^>]*open/.test(screen));
 assert(screen.includes('data-act="expected-editor"'));
 assert(screen.includes('data-act="farm-unverified"') && screen.includes('без проверки'));
 assert(!screen.includes('data-act="farm"'),'unchecked result must not look verified');
 assert(!screen.includes('class="primary" data-act="run"'));
 W.runMsg='Не удалось подтвердить ревизию';screen=ctx.f.aiStage2()[0];
 assert(screen.indexOf(W.runMsg)<screen.indexOf('data-ai-disclosure="repeat-trial"'),'handoff errors stay visible');W.runMsg='';
 for(const status of ['failed','running','held']){
  reset();W.run.status=status;screen=ctx.f.aiStage2()[0];
  assert(!screen.includes('data-ai-disclosure="repeat-trial"'),'unfinished/failed trial stays in normal flow');
  assert(!screen.includes('data-act="farm"'));assert(screen.includes('class="primary" data-act="run"'));
 }
 reset();W.run.version='old';screen=ctx.f.aiStage2()[0];
 assert(!screen.includes('data-act="farm"')&&!screen.includes('data-ai-disclosure="repeat-trial"'));
 reset();ctx.f.aiSelectPhone('q');screen=ctx.f.aiStage2()[0];
 assert(!ready().ready);assert(!screen.includes('data-ai-disclosure="repeat-trial"'),'selecting another trial phone restores ordinary trial flow');
 assert(screen.includes('class="primary" data-act="run"'));
 reset();ctx.localStorage={getItem:()=>JSON.stringify([{command_id:'pending',scenario_key:'A',version:'vA',serial:'p'}])};
 screen=ctx.f.aiStage2()[0];assert(screen.includes('Восстановить проверку'));
 assert(!screen.includes('data-ai-disclosure="repeat-trial"'),'pending command recovery cannot be collapsed');delete ctx.localStorage;
 reset();

 assert(panel().includes('data-act="expected-editor"'),'completed steps need a visible result choice');
 assert(panel().includes('data-act="outcome-open"'),'completed steps should suggest a result from the phone screen');
 assert(panel().includes('итог не проверен'),'execution was presented as a confirmed outcome');
 let releaseScreen;recipe=()=>new Promise(r=>releaseScreen=r);
 const staleScreen=ctx.f.aiOutcomeOpen();ctx.f.aiSelectPhone('q');
 releaseScreen({nodes:[{text:'Готово',package:'org.example.app'}]});await staleScreen;
 assert.equal(W.outcomePick,null,'late screen from another phone must not appear');
 reset();recipe=async()=>({nodes:[{text:'Готово',package:'org.example.app'}],screenshot:'data:image/jpeg;base64,abc'});
 await ctx.f.aiOutcomeOpen();assert.equal(W.outcomePick.candidates[0].text,'Готово');
 assert(panel().includes('data-act="outcome-choose"'),'screen text must be selectable');
 reset();recipe=async()=>({nodes:[{text:'Пароль',package:'org.example.app',password:true}],
   screenshot:'data:image/jpeg;base64,private'});
 await ctx.f.aiOutcomeOpen();assert.equal(W.outcomePick.candidates.length,0);
 assert(!panel().includes('private'),'secret screen must not appear in the suggestion panel');
 reset();
 for(const change of [()=>W.dirty=true,()=>W.saved=false,()=>W.run.version='old',()=>W.run.serial='other',
 ()=>W.run.is_current=false,()=>W.run.partial_run=true,()=>delete W.run.review_required,()=>delete W.run.execution_revision,()=>delete W.run.job_id,
 ()=>W.run.operator_actions=[{}],()=>W.run.review_flags=['fallback'],()=>W.run.timeline=[],
 ()=>W.run.timeline[0].status='skipped',()=>W.run.timeline[0].degraded=true,()=>W.busy.draft=true]){
  reset();change();assert(!ready().stepsReady);await open(true);assert.equal(opened.length,0);
 }
 reset();W.steps.push({kind:'wait',args:{timeout:20,on_fail:'fail'},any:['text="Готово", packageName="org.example.app"']});
 W.run.timeline.push({i:1,status:'ok',degraded:false});
 assert(!ready().ready,'clean timeline without server screen proof is insufficient');
 W.run.expected_outcome={scope:'screen',state:'confirmed'};
 assert(ready().ready);assert.equal(ready().outcome,'found');
 await open();assert.equal(opened[0].outcome_verified,true,'verified screen proof must remain distinct from a steps-only trial');
 reset();W.steps.push({kind:'wait',args:{timeout:20,on_fail:'fail'},any:['text="Готово", packageName="org.example.app"']});
 W.run.timeline.push({i:1,status:'ok',degraded:false});
 W.run.expected_outcome={scope:'screen',state:'confirmed'};
 W.run.timeline[1].status='retried';assert(!ready().ready,'final assertion must be explicitly confirmed');
 await open(true);assert.equal(opened.length,0,'unchecked expected result cannot be bypassed as an unverified run');
 reset();await open(true);assert.equal(opened.length,1);assert.equal(opened[0].scenario,'A');
 assert.equal(opened[0].serials.length,0);assert.equal(opened[0].expected_revision,'aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa');
 assert.equal(opened[0].outcome_verified,false,'steps-only trial must stay visibly unverified in recipient dialog');
 assert(reads.includes('/api/recorder/recipe/A?job_id=abc123'),'did not compare with accepted execution');assert.equal(W.open,false);
 for(const change of [()=>W.dirty=true,()=>W.version='vB',()=>W.session++,()=>W.run={...W.run},
 ()=>ctx.S.scenariosError=true,()=>ctx.S.scenarios=[],()=>W.open=false]){
  reset();let resolve;reload=()=>new Promise(r=>resolve=r);const pending=open(true);
  await open(true);change();resolve();await pending;assert.equal(opened.length,0,'late handoff');
 }
 reset();let resolve;reload=()=>new Promise(r=>resolve=r);const first=open(true);await open(true);
 resolve();await first;assert.equal(opened.length,1,'double click opened two dialogs');
 reset();recipe=async()=>({revision:'bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb'});await open(true);assert.equal(opened.length,0,'changed saved revision used old trial');
 assert(W.open);assert(W.runMsg);
 reset();recipe=async()=>{throw Error('Сценарий изменился')};await open(true);assert.equal(opened.length,0);
 reset();let releaseRecipe,entered;const started=new Promise(r=>entered=r);
 recipe=()=>new Promise(r=>{releaseRecipe=r;entered()});const checking=open(true);
 await started;W.dirty=true;releaseRecipe({revision:'aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa'});await checking;
 assert.equal(opened.length,0,'edited wizard opened after recipe check');
 reset();reload=async()=>{throw Error('offline')};await open(true);assert.equal(opened.length,0);assert(W.open);assert(W.runMsg);
}
main().then(()=>console.log('handoff checks complete')).catch(e=>{console.error(e);process.exitCode=1});
"""

def test_farm_handoff_requires_current_complete_evidence():
    run = subprocess.run([require_node(), '-e', SCRIPT, str(JS)], capture_output=True, text=True)
    assert run.returncode == 0, run.stdout + run.stderr
    assert 'handoff checks complete' in run.stdout, 'async checks did not finish'
