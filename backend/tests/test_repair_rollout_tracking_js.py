"""Ordinary selector repair follows the exact accepted trial, never launches it again."""
from pathlib import Path
import subprocess
import pytest
from _node import require_node

SOURCE = Path(__file__).resolve().parents[2] / 'frontend/js/repair-rollout.js'
HARNESS = r'''
const fs=require('fs'),vm=require('vm'),assert=require('assert');
let visible=true,launchOptions,opened=0,requests=[],timerId=0,timers=new Map(),observer;
const saved=new Map(),nodes={mTitle:{},mActs:{},rroPanel:{}};
nodes.modal={classList:{contains:()=>visible}};
nodes.mBody={insertAdjacentHTML(){}};
Object.defineProperty(nodes.mBody,'innerHTML',{get(){return this.html||''},set(v){this.html=v;nodes.rroPanel={};
 for(const name of ['rroTrialStatus','rroTrialReason','rroTrackingError','rroTrackingRetry','rroTrackingWait','rroTrackedTrial','rroManualTrial'])nodes[name]={textContent:'',hidden:true};}});
const candidate={id:'candidate',state:'staged',scenario_name:'Copy',representative:'source',step_index:0,
 copy:{key:'copy',revision:'rev',bundle:'bundle'},trial:{state:'unverified'},
 cases:[{job_id:'source',serial:'phone',name:'Phone',state:'compatible'}]};
const options={scenario:'copy',serials:['phone'],params:{message:'PRIVATE',n:1}};
const scope={...structuredClone(options),repeat:1,command_id:'command'};
const job={id:'exact-job',batch:'batch',scenario_key:'copy',serial:'phone',params:{n:1,message:'PRIVATE'},
 execution_revision:'rev',execution_bundle_revision:'bundle',status:'queued'};
const receipt={ok:true,command_id:'command',batch:'batch',jobs:[structuredClone(job)]};
let jobResponse=structuredClone(job),trialResponse={...structuredClone(candidate),trial:{state:'pending',status:'queued',job_id:'exact-job'}};
const c={console,window:{},S:{view:'jobs'},$:id=>nodes[id],esc:String,t:x=>x,
 store:{get:(k,d)=>saved.has(k)?structuredClone(saved.get(k)):d,set:(k,v)=>saved.set(k,structuredClone(v))},
 modalSheet(){},openModal(){visible=true;opened++},toast(){},loadScenarios:async()=>{},
 openRunDialog:o=>{launchOptions=o;nodes.rroPanel=null;},
 api:async(url,opts)=>{requests.push([url,opts?.method||'GET',opts?.body?JSON.parse(opts.body):null]);
  if(url.includes('/launch?'))return structuredClone(options);
  if(url.endsWith('/trial'))return structuredClone(trialResponse);
  if(url.startsWith('/api/jobs/'))return structuredClone(jobResponse);
  if(url==='/api/repair-rollouts/candidate')return structuredClone(trialResponse);
  throw Error('unexpected request '+url);},
 setTimeout:(f,ms)=>{assert(ms>=1000);timers.set(++timerId,f);return timerId},clearTimeout:id=>timers.delete(id),
 MutationObserver:class{constructor(f){this.f=f;observer=this}observe(){}disconnect(){}}};
c.window=c;vm.createContext(c);vm.runInContext(fs.readFileSync(process.argv[1],'utf8')+';this.rro=RRO;',c);
c.rro.data=structuredClone(candidate);c.repairRolloutPaint();
const flush=async()=>{for(let i=0;i<20;i++)await Promise.resolve()};
const tick=async()=>{const entries=[...timers.values()];timers.clear();for(const f of entries)f();await flush()};
async function launch(){await c.repairRolloutLaunch(false);assert.equal(typeof launchOptions.onAccepted,'function','missing accepted-trial handoff');}
async function accept(){await launch();assert.equal(await launchOptions.onAccepted(receipt,scope,{isCurrent:()=>true}),true);await flush();}
function noExecution(){assert(requests.every(([url])=>!url.startsWith('/api/run')&&!url.includes('/resume')),'tracker executed actions');}
'''


def run_js(script):
    result = subprocess.run([require_node(), '-e', HARNESS + script, str(SOURCE)], capture_output=True, text=True, timeout=10)
    assert result.returncode == 0, result.stdout + result.stderr


def test_accepted_trial_binds_once_polls_read_only_then_verifies_terminal():
    run_js(r'''
(async()=>{
 await accept();assert.equal(c.rro.data.trial.job_id,'exact-job');
 assert.equal(requests.filter(([u])=>u.endsWith('/trial')).length,1);
 assert(!nodes.mBody.innerHTML.includes('Найти результат пробы'));
 const panel=nodes.rroPanel;await tick();await tick();
 assert.equal(nodes.rroPanel,panel,'pending poll replaced focused panel');
 assert.equal(requests.filter(([u])=>u.endsWith('/trial')).length,1,'pending polls write/fsync repeatedly');
 assert(requests.filter(([u])=>u.startsWith('/api/jobs/')).every(([u])=>u.endsWith('/exact-job')));
 jobResponse.status='passed';trialResponse.trial={state:'clean',status:'passed',job_id:'exact-job'};await tick();
 assert.equal(c.rro.data.trial.state,'clean');assert.equal(timers.size,0);
 assert.equal(requests.filter(([u])=>u.endsWith('/trial')).length,2);
 assert.equal(c.rro.selected.size,0,'successful trial silently selected a group');noExecution();
 assert(!JSON.stringify([...saved.values()]).includes('PRIVATE'),'tracking persisted scenario params');
})().catch(e=>{console.error(e);process.exit(1)});
''')


@pytest.mark.parametrize('change', ['scenario', 'serial', 'params', 'repeat', 'candidate', 'revision', 'bundle', 'job-scope'])
def test_changed_scope_declines_handoff_without_claiming_result(change):
    run_js(r'''
(async()=>{
 await launch();const change=CHANGE;
 if(change==='scenario')scope.scenario='other';if(change==='serial')scope.serials=['other'];
 if(change==='params')scope.params.message='other';if(change==='repeat')scope.repeat=2;
 if(change==='candidate')c.rro.data={...candidate,id:'other'};
 if(change==='revision')c.rro.data.copy={...candidate.copy,revision:'other'};
 if(change==='bundle')c.rro.data.copy={...candidate.copy,bundle:'other'};
 if(change==='job-scope')receipt.jobs[0].scenario_key='other';
 assert.equal(await launchOptions.onAccepted(receipt,scope,{isCurrent:()=>true}),false);
 assert.equal(requests.length,1);assert.equal(timers.size,0);noExecution();
})().catch(e=>{console.error(e);process.exit(1)});
'''.replace('CHANGE', repr(change)))


def test_closed_receipt_persists_exact_identity_without_reopening_and_resumes():
    run_js(r'''
(async()=>{
 await launch();visible=false;const before=opened;
 assert.equal(await launchOptions.onAccepted(receipt,scope,{isCurrent:()=>false}),false);await flush();
 assert.equal(opened,before);assert.equal(visible,false);assert.equal(requests.length,1);assert.equal(timers.size,0);
 trialResponse=structuredClone(candidate);await c.repairRolloutOpen(candidate.id);await flush();
 assert.equal(requests.at(-1)[2].job_id,'exact-job','reopen searched or chose another trial');
 noExecution();
})().catch(e=>{console.error(e);process.exit(1)});
''')


def test_late_verification_after_close_or_candidate_switch_cannot_overwrite_ui():
    run_js(r'''
(async()=>{
 const api=c.api;let finish;c.api=async(u,o)=>u.endsWith('/trial')?new Promise(r=>finish=r):api(u,o);
 await accept();const original=c.rro.data;visible=false;observer.f();finish(trialResponse);await flush();
 assert.equal(c.rro.data,original);assert.equal(visible,false);assert.equal(timers.size,0);
 visible=true;c.repairRolloutPaint();await flush();c.rro.data={...candidate,id:'other'};finish(trialResponse);await flush();
 assert.equal(c.rro.data.id,'other');assert.equal(timers.size,0);noExecution();
})().catch(e=>{console.error(e);process.exit(1)});
''')


def test_failed_trial_and_verification_errors_never_claim_clean_or_retry_execution():
    run_js(r'''
(async()=>{
 await accept();jobResponse.status='failed';trialResponse.trial={state:'not_clean',status:'failed',job_id:'exact-job'};await tick();
 assert.equal(c.rro.data.trial.state,'not_clean');assert.equal(timers.size,0);assert(!c.rro.data.receipt);
 noExecution();
 c.rro.data.trial={state:'pending',job_id:'exact-job'};c.api=async()=>{throw Error('offline')};c.repairRolloutPaint();await flush();
 assert.equal(timers.size,0);assert(!nodes.rroTrackingError.hidden);assert(!nodes.rroTrackingRetry.hidden);
 assert(!nodes.mBody.innerHTML.includes('Найти результат пробы'));noExecution();
})().catch(e=>{console.error(e);process.exit(1)});
''')


def test_pending_polling_is_bounded_and_stops_on_navigation():
    run_js(r'''
(async()=>{
 await accept();for(let i=0;i<45;i++)await tick();
 assert.equal(timers.size,0);assert(nodes.rroTrackingWait.textContent.includes('продолжается'));
 assert(!nodes.rroTrackingRetry.hidden);assert(nodes.rroTrackingError.hidden);
 c.repairRolloutTrack();await flush();const count=requests.length;c.S.view='fleet';observer.f();await tick();
 assert.equal(timers.size,0);assert.equal(requests.length,count);noExecution();
})().catch(e=>{console.error(e);process.exit(1)});
''')


def test_server_response_with_foreign_proof_cannot_unlock_group():
    run_js(r'''
(async()=>{
 trialResponse.trial={state:'clean',status:'passed',job_id:'foreign'};await accept();
 assert.notEqual(c.rro.data.trial.state,'clean');assert.equal(timers.size,0);
 assert(!nodes.rroTrackingError.hidden);noExecution();
})().catch(e=>{console.error(e);process.exit(1)});
''')


def test_closed_reopened_same_candidate_keeps_late_receipt_without_taking_over_panel():
    run_js(r'''
(async()=>{
 await launch();const accepted=launchOptions.onAccepted;visible=false;
 trialResponse=structuredClone(candidate);await c.repairRolloutOpen(candidate.id);const before=opened,panel=nodes.rroPanel;
 assert.equal(await accepted(receipt,scope,{isCurrent:()=>false}),false);await flush();
 assert.equal(opened,before);assert.equal(nodes.rroPanel,panel);assert.equal(timers.size,0);
 assert.equal(c.rro.tracking.job_id,'exact-job');assert(saved.get('farm.repair-rollout.trial.candidate'));
 let notice='';c.toast=message=>{notice=message};const count=requests.length;await c.repairRolloutLaunch(false);
 assert(notice.includes('уже принята'));assert.equal(requests.length,count);
 noExecution();
})().catch(e=>{console.error(e);process.exit(1)});
''')


def test_recovered_compact_receipt_checks_exact_job_and_cancelled_hydration_cannot_bind():
    run_js(r'''
(async()=>{
 await launch();receipt.jobs=[{id:job.id,batch:job.batch,serial:job.serial}];
 const api=c.api;let finish;c.api=async(u,o)=>u.startsWith('/api/jobs/')?new Promise(r=>finish=r):api(u,o);
 const accepted=launchOptions.onAccepted(receipt,scope,{isCurrent:()=>true});await flush();
 c.rro.data.state='cancelled';const before=opened;finish(job);assert.equal(await accepted,false);
 assert.equal(opened,before);assert.equal(c.rro.tracking,null);noExecution();
 c.rro.data.state='staged';c.api=api;
 assert.equal(await launchOptions.onAccepted(receipt,scope,{isCurrent:()=>true}),true);await flush();
 assert(requests.some(([u])=>u==='/api/jobs/exact-job'));assert.equal(c.rro.data.trial.job_id,'exact-job');noExecution();
})().catch(e=>{console.error(e);process.exit(1)});
''')


def test_explicit_new_trial_replaces_failed_proof_only_after_matching_acceptance():
    run_js(r'''
(async()=>{
 await accept();jobResponse.status='failed';trialResponse.trial={state:'not_clean',status:'failed',job_id:'exact-job'};await tick();
 await launch();assert.equal(c.rro.tracking.job_id,'exact-job');assert.equal(c.rro.data.trial.state,'not_clean');
 const next=structuredClone(receipt);next.jobs[0].id='next-job';next.command_id='next-command';
 const submitted={...scope,command_id:'next-command'};
 trialResponse.trial={state:'pending',status:'queued',job_id:'next-job'};
 assert.equal(await launchOptions.onAccepted(next,submitted,{isCurrent:()=>true}),true);await flush();
 assert.equal(c.rro.tracking.job_id,'next-job');assert.equal(c.rro.data.trial.job_id,'next-job');noExecution();
})().catch(e=>{console.error(e);process.exit(1)});
''')


def test_slow_reads_do_not_extend_polling_beyond_two_minutes():
    run_js(r'''
(async()=>{
 let now=0;c.Date={now:()=>now};await accept();now=121000;const count=requests.length;await tick();
 assert.equal(requests.length,count);assert.equal(timers.size,0);assert(!nodes.rroTrackingWait.hidden);noExecution();
})().catch(e=>{console.error(e);process.exit(1)});
''')


def test_lost_verifier_reply_recovers_durable_binding_with_read_only_poll():
    run_js(r'''
(async()=>{
 const api=c.api;c.api=async(u,o)=>{
   if(u.endsWith('/trial')){requests.push([u,o.method,JSON.parse(o.body)]);throw Error('response lost')}
   return api(u,o);
 };
 await accept();assert(!nodes.rroTrackingError.hidden);assert(saved.get('farm.repair-rollout.trial.candidate'));
 visible=false;c.api=api;c.rro.tracking=null;const before=requests.filter(([u])=>u.endsWith('/trial')).length;
 await c.repairRolloutOpen(candidate.id);await flush();
 assert.equal(requests.filter(([u])=>u.endsWith('/trial')).length,before,'durable pending binding was rewritten');
 assert.equal(requests.at(-1)[0],'/api/jobs/exact-job');assert.equal(c.rro.tracking.job_id,'exact-job');
 assert(!saved.get('farm.repair-rollout.trial.candidate'));noExecution();
})().catch(e=>{console.error(e);process.exit(1)});
''')
