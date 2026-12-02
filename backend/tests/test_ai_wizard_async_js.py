"""Delayed wizard responses must not mutate another scenario or launch another phone."""
import subprocess
from pathlib import Path

from _node import require_node

JS = Path(__file__).resolve().parents[2] / "frontend" / "js" / "ai-wizard.js"
SCRIPT = r"""
const fs=require('fs'), vm=require('vm'), assert=require('assert');
const later=()=>{let resolve;const promise=new Promise(r=>resolve=r);return {promise,resolve}};
let requests=[], route=()=>undefined;
const recipe=key=>({meta:{name:key},params:{},steps:[{kind:'key',args:{name:'home'}}]});
function net(method,path,body){
  const req={method,path,body};requests.push(req);
  const pending=route(req);if(pending!==undefined)return pending;
  if(path.includes('/recipe/'))return Promise.resolve(recipe(path.split('/').at(-1)));
  if(path.endsWith('/versions'))return Promise.resolve({version:'v-'+body.scenario_key});
  if(path.includes('/runs?'))return Promise.resolve([]);
  if(path==='/api/recorder/save')return Promise.resolve({ok:true});
  throw Error('unexpected request '+path);
}
const node={classList:{add(){},remove(){}},addEventListener(){},hidden:false};
const storage=new Map();
const ctx={console,confirm:()=>true,t:k=>k,toast(){},$:()=>node,
  localStorage:{getItem:k=>storage.get(k)||null,setItem:(k,v)=>storage.set(k,v)},
  document:{hidden:false,querySelector:()=>null,addEventListener(){}},window:{},
  setTimeout:()=>1,clearTimeout(){},S:{devices:[{serial:'phoneA',online:true},{serial:'phoneB',online:true}]},
  net,api:(path,options={})=>net(options.method||'GET',path,options.body?JSON.parse(options.body):undefined)};
vm.createContext(ctx);
vm.runInContext(fs.readFileSync(process.argv[1],'utf8')+`
  aiRender=()=>{};aiLive=()=>{};aiRefreshHead=()=>{};
  aiCall=(method,path,body)=>net(method,'/api/ai'+path,body);
  this.f={W,aiSave,aiLoad,aiRun,aiChange,aiOpenRun,aiSnapshot,aiRefreshRuns,aiTouch,aiDraft,aiClose,aiOpen,aiPollTick};`,ctx);
const f=ctx.f,W=f.W;
function reset(){storage.clear();requests=[];route=()=>undefined;Object.assign(W,{open:true,session:0,phoneSeq:0,stage:1,
  key:'A',name:'A',steps:recipe('A').steps,recipe:recipe('A'),saved:true,dirty:false,version:'v-A',
  editSeq:0,req:{},busy:{},serial:'phoneA',runs:[],run:null,runMsg:'',risky:null,poll:null,
  task:'открой приложение',questions:null,answers:[],analysis:null});}
async function main(){
  // A copy has a new scenario owner even when its step hash is unchanged.
  reset();W.run={run_id:'original',status:'passed',version:'v-A',is_current:true};W.poll=7;
  assert.equal(await f.aiSave(true),true);assert.notEqual(W.key,'A');
  assert.equal(W.run,null,'copy retained original run evidence');assert.equal(W.poll,null);

  // A server save may finish, but its response cannot replace the newly opened B.
  reset();W.dirty=true;let save=later();route=r=>r.path==='/api/recorder/save'?save.promise:undefined;
  let saving=f.aiSave(false);await f.aiLoad('B');save.resolve({ok:true});await saving;
  assert.equal(W.key,'B','late save A replaced B');assert.equal(W.version,'v-B');

  // Changing the selected phone during autosave withdraws the original run intent.
  reset();W.dirty=true;save=later();route=r=>r.path==='/api/recorder/save'?save.promise:undefined;
  let running=f.aiRun(false);f.aiChange({target:{dataset:{in:'serial'},value:'phoneB'}});
  save.resolve({ok:true});await running;
  assert(!requests.some(r=>r.path==='/api/ai/run'),'autosave launched a newly selected phone');

  // Repeated clicks enqueue only one request, even before the first response.
  reset();let run=later();route=r=>r.path==='/api/ai/run'?run.promise:undefined;
  let first=f.aiRun(false),second=f.aiRun(false);
  assert.equal(requests.filter(r=>r.path==='/api/ai/run').length,1,'duplicate run');
  run.resolve({run_id:'runA',job_id:'jobA'});await Promise.all([first,second]);
  assert.equal(W.run.run_id,'runA');assert.equal(W.busy.run,false);

  // Opening B wins over A regardless of reply ordering.
  reset();let a=later(),b=later();route=r=>r.path.endsWith('/runs/runA')?a.promise:r.path.endsWith('/runs/runB')?b.promise:undefined;
  first=f.aiOpenRun('runA');second=f.aiOpenRun('runB');b.resolve({run_id:'runB',status:'passed'});await second;
  a.resolve({run_id:'runA',status:'failed'});await first;assert.equal(W.run.run_id,'runB','late run A replaced B');

  // Close/reopen invalidates a pending draft and releases its old busy state.
  reset();let draft=later();route=r=>r.path==='/api/ai/draft'?draft.promise:undefined;
  first=f.aiDraft(false);f.aiClose();f.aiOpen();assert(!W.busy.draft);
  draft.resolve({status:'steps',steps:recipe('old').steps,version:'old'});await first;
  assert.equal(W.key,'A');assert.notEqual(W.version,'old');

  // A snapshot cannot attach a version to steps edited while it was in flight.
  reset();let snapshot=later();route=r=>r.path.endsWith('/versions')?snapshot.promise:undefined;
  first=f.aiSnapshot();f.aiTouch(true);snapshot.resolve({version:'old'});await first;
  assert.equal(W.version,null);assert(W.dirty);

  // Edits in the same scenario remain dirty even when its earlier save succeeds.
  reset();W.dirty=true;save=later();route=r=>r.path==='/api/recorder/save'?save.promise:undefined;
  first=f.aiSave(false);f.aiTouch(true);save.resolve({ok:true});assert.equal(await first,false);
  assert(W.saved&&W.dirty);assert.equal(W.key,'A');assert.equal(W.version,null);assert(!W.busy.save);

  // An old recipe and old run list never overwrite the newer selection.
  reset();a=later();route=r=>r.path.endsWith('/recipe/B')?a.promise:undefined;
  first=f.aiLoad('B');await f.aiLoad('C');a.resolve(recipe('B'));await first;assert.equal(W.key,'C');
  reset();a=later();route=r=>r.path.endsWith('/runs?scenario_key=A')?a.promise:undefined;
  first=f.aiRefreshRuns();await f.aiLoad('B');a.resolve([{run_id:'old',status:'passed',is_current:true}]);await first;
  assert.equal(W.runs.length,0,'old history marked a new scenario as checked');

  // The current load error remains visible even before its new key was applied.
  reset();W.stage=0;route=r=>r.path.endsWith('/recipe/B')?Promise.reject(Error('recipe unavailable')):undefined;
  await f.aiLoad('B');assert.equal(W.loadMsg,'recipe unavailable');assert(!W.busy.load);

  // An already submitted A run may finish server-side, but cannot attach to B.
  reset();run=later();route=r=>r.path==='/api/ai/run'?run.promise:undefined;
  first=f.aiRun(false);await f.aiLoad('B');run.resolve({run_id:'runA',job_id:'jobA'});await first;
  assert.equal(W.key,'B');assert.equal(W.run,null);

  // A new trial wins over an older, still pending history selection as well.
  reset();a=later();run=later();route=r=>r.path.endsWith('/runs/old')?a.promise:r.path==='/api/ai/run'?run.promise:undefined;
  first=f.aiOpenRun('old');second=f.aiRun(false);run.resolve({run_id:'new',job_id:'newJob'});await second;
  a.resolve({run_id:'old',status:'passed'});await first;assert.equal(W.run.run_id,'new');

  // Loading B must never retain A's version if creating B's snapshot fails.
  reset();route=r=>r.path.endsWith('/versions')?Promise.reject(Error('snapshot unavailable')):undefined;
  await f.aiLoad('B');assert.equal(W.key,'B');assert.equal(W.version,null);assert.equal(W.saveMsg,'snapshot unavailable');

  // Failed history navigation resumes the still-visible active run's polling.
  reset();W.run={run_id:'active',status:'running'};W.poll=7;
  route=r=>r.path.endsWith('/runs/history')?Promise.reject(Error('history unavailable')):undefined;
  await f.aiOpenRun('history');assert.equal(W.run.run_id,'active');assert.notEqual(W.poll,null);

  // A failed/reconfirmation start keeps the previous visible run live.
  for(const status of [500,409]){
    reset();W.run={run_id:'active',status:'running'};W.poll=7;
    route=r=>r.path==='/api/ai/run'?Promise.reject(Object.assign(Error('start rejected'),
      {status,body:status===409?{risky:[{index:0,reason:'confirm'}]}:{}})):undefined;
    await f.aiRun(false);assert.equal(W.run.run_id,'active');assert.notEqual(W.poll,null);
  }

  // A late old poll cannot replace the accepted new run.
  reset();W.stage=2;W.run={run_id:'active',status:'running'};a=later();run=later();
  route=r=>r.path.endsWith('/runs/active')?a.promise:r.path==='/api/ai/run'?run.promise:undefined;
  first=f.aiPollTick();second=f.aiRun(false);run.resolve({run_id:'new',job_id:'newJob'});await second;
  a.resolve({run_id:'active',status:'passed'});await first;assert.equal(W.run.run_id,'new');

  // A terminal status can arrive before the runner finalizes the screen proof.
  reset();W.stage=2;W.run={run_id:'settling',status:'running'};
  let detailReads=0;
  route=r=>r.path.endsWith('/runs/settling')?{
    run_id:'settling',status:'passed',trial_finalizing:detailReads++===0,
    expected_outcome:{scope:'screen',state:detailReads===1?'not_confirmed':'confirmed'}}:undefined;
  await f.aiPollTick();assert.notEqual(W.poll,null,'terminal response during finalization must be read again');
  await f.aiPollTick();assert.equal(W.poll,null,'settled proof stops polling');
  reset();W.stage=2;route=r=>r.path.endsWith('/runs/settling')?{
    run_id:'settling',status:'passed',trial_finalizing:true,expected_outcome:{scope:'screen',state:'not_confirmed'}}:undefined;
  await f.aiOpenRun('settling');assert.notEqual(W.poll,null,'opening an in-flight terminal result must continue reading');
}
main().catch(e=>{console.error(e);process.exitCode=1});
"""


def test_wizard_delayed_responses_stay_with_their_scenario():
    run = subprocess.run([require_node(), "-e", SCRIPT, str(JS)], capture_output=True, text=True)
    assert run.returncode == 0, run.stdout + run.stderr
