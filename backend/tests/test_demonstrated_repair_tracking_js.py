"""Exact accepted-run ownership and visibility-bound verification, without devices."""
import subprocess
from pathlib import Path
import pytest
from _node import require_node

ROOT = Path(__file__).resolve().parents[2]


def run_js(script):
    result = subprocess.run([require_node(), '-e', script, str(ROOT)], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr


RUN = r'''
const fs=require('fs'),vm=require('vm'),assert=require('assert');
let visible=true,resolve,values={text:'Saved'},callbacks=[],runs=[],toasts=[];
const nodes={},storage=new Map();let commandSeq=0;
const node=id=>({id,value:'',hidden:true,disabled:false,innerHTML:'',textContent:'',setAttribute(){},removeAttribute(){}});
for(const id of ['mTitle','mBody','mActs','rdScen','rdGo','rdRepeat','rdFormError','rdTrialRow'])nodes[id]=node(id);
nodes.modal={classList:{contains:()=>visible}};
const c={window:{},setTimeout,clearTimeout,navigator:{locks:{request:async(key,fn)=>fn()}},crypto:{randomUUID:()=>`ordinary-${++commandSeq}`},S:{scenarios:[{key:'copy',name:'Copy',params:{}}],devices:[{serial:'phone',online:true}],selected:new Set(),hidden:new Set()},
 FLEET:{},$:id=>nodes[id],t:x=>x,esc:String,store:{get:(k,d)=>storage.has(k)?JSON.parse(storage.get(k)):d,set:(k,v)=>storage.set(k,JSON.stringify(v))},
 modalSheet(){},openModal(){visible=true},closeModal(){visible=false},showRuns:b=>runs.push(b),toast:(...a)=>toasts.push(a),
 paramsRead:()=>values,post:(url,payload)=>new Promise(r=>resolve=data=>r({...data,command_id:payload.command_id}))};
vm.createContext(c);vm.runInContext(fs.readFileSync(process.argv[1]+'/frontend/js/rundialog.js','utf8'),c);
c.rdScenarioChanged=()=>{};c.rdRenderCheck=()=>{};
// These tests isolate accepted-run receipts after readiness; full gate is covered in test_run_readiness_js.
c.rdReadinessFor=()=>({loading:false,hasErrors:false});
function open(callback){nodes.rdScen=node('rdScen');nodes.rdGo=node('rdGo');nodes.rdRepeat=node('rdRepeat');nodes.rdRepeat.value='1';
 c.openRunDialog({scenario:'copy',serials:['phone'],params:values,onAccepted:callback});
 c.window.RD.check={devices:{phone:{status:'ready'}}};c.window.RD.checkKey=c.rdSelectionKey();}
const receipt={ok:true,batch:'batch',jobs:[{id:'job-exact',batch:'batch',scenario_key:'copy',serial:'phone',params:{text:'Saved'},status:'queued'}]};
'''


def test_accepted_callback_snapshots_owner_and_scope_and_keeps_default_navigation():
    run_js(RUN + r'''
(async()=>{
 open((res,scope)=>{callbacks.push([res,scope]);return false});
 const pending=c.rdGo();await new Promise(setImmediate);values.text='Changed while submitting';resolve(receipt);await pending;
 assert.equal(callbacks.length,1,'accepted run did not notify its caller');
 assert.equal(callbacks[0][1].params.text,'Saved','scope mutated after submission');
 assert.equal(callbacks[0][1].scenario,'copy');assert.deepEqual(Array.from(callbacks[0][1].serials),['phone']);
 assert.equal(callbacks[0][1].repeat,1);assert.deepEqual(runs,['batch']);
 values={text:'Saved'};open((res,scope,owner)=>{callbacks.push(['old',owner.isCurrent()]);return true});const old=c.rdGo();await new Promise(setImmediate);
 open(()=>{callbacks.push('new');return true});resolve(receipt);await old;
 assert.deepEqual(callbacks[1],['old',false],'stale receipt must reach its captured callback without UI ownership');assert.equal(visible,true);
 open((res,scope,owner)=>{callbacks.push(['closed',owner.isCurrent()])});const closed=c.rdGo();await new Promise(setImmediate);visible=false;resolve(receipt);await closed;
 assert.deepEqual(callbacks[2],['closed',false],'closed dialog lost accepted receipt');
})().catch(e=>{console.error(e);process.exit(1)});
''')


def test_callback_failure_cannot_turn_an_accepted_run_into_submission_failure():
    run_js(RUN + r'''
(async()=>{
 open(async()=>{throw Error('tracker failed')});const pending=c.rdGo();await new Promise(setImmediate);resolve(receipt);await pending;
 assert.deepEqual(runs,['batch']);assert.equal(visible,false);
 assert.equal(nodes.rdFormError.textContent,'','accepted run shown as submission error');
 assert(toasts.some(([s])=>s.includes('принят')),'must explain receipt tracking failure without offering run retry');
 open(()=>{callbacks.push('bad')});const invalid=c.rdGo();await new Promise(setImmediate);resolve({ok:true,batch:'batch',jobs:[]});await invalid;
 assert.equal(callbacks.length,0,'malformed receipt delivered as accepted');
})().catch(e=>{console.error(e);process.exit(1)});
''')


def test_waiting_callback_does_not_unlock_accepted_submission_for_second_click():
    run_js(RUN + r'''
(async()=>{
 let finish;open(()=>new Promise(r=>finish=r));const pending=c.rdGo();await new Promise(setImmediate);resolve(receipt);
 await new Promise(setImmediate);
 assert.equal(nodes.rdGo.disabled,true,'accepted submission unlocked during callback');
 assert.equal(c.window.RD.submitting,true);finish(false);await pending;
 assert.deepEqual(runs,['batch']);
})().catch(e=>{console.error(e);process.exit(1)});
''')


TRACK = r'''
const fs=require('fs'),vm=require('vm'),assert=require('assert');
let visible=true,launchOptions,reads=[],requests=[],timerId=0,timers=new Map(),observer;
const saved=new Map(),nodes={drPanel:{},mTitle:{},mActs:{},drReplayAck:{checked:true}};
function body(){const b={firstElementChild:nodes.drPanel,insertAdjacentHTML(){}};
 Object.defineProperty(b,'innerHTML',{get(){return this.html||''},set(v){this.html=v;nodes.drPanel={};this.firstElementChild=nodes.drPanel;
 for(const id of ['drTrialStatus','drTrialReason','drTrackingError','drTrackingRetry','drTrackedActions','drVerifiedCopy'])nodes[id]={textContent:'',hidden:false};}});return b;}
nodes.mBody=body();nodes.modal={classList:{contains:()=>visible}};
const candidate={id:'candidate',scenario_name:'Copy',step_index:0,source_serial:'phone',context:{package:'app'},expected:{text:'Saved'},
 replacement:[{kind:'key'}],copy:{key:'copy',revision:'revision',bundle:'bundle'},trial:{state:'unverified'}};
const options={scenario:'copy',serials:['phone'],params:{text:'Saved',n:1}};
let response={...candidate,trial:{state:'pending',status:'queued',job_id:'job-exact'}};
const c={console,S:{view:'jobs'},$:id=>nodes[id],esc:String,toast(){},modalSheet(){},openModal(){visible=true},
 store:{get:(k,d)=>saved.get(k)||d,set:(k,v)=>saved.set(k,structuredClone(v))},loadScenarios:async()=>{},
 openRunDialog:opts=>{launchOptions=opts;nodes.drPanel=undefined;nodes.mBody.firstElementChild={}},
 post:async(path,data)=>{requests.push([path,structuredClone(data)]);return path.endsWith('/launch')?structuredClone(options):structuredClone(response)},
 api:async path=>{reads.push(path);return structuredClone(candidate)},
 setTimeout:(f,ms)=>{assert(ms>=1000,'poll spins');timers.set(++timerId,f);return timerId},clearTimeout:id=>timers.delete(id),
 MutationObserver:class{constructor(f){this.f=f;observer=this}observe(){}disconnect(){this.disconnected=true}}};
vm.createContext(c);vm.runInContext(fs.readFileSync(process.argv[1]+'/frontend/js/demonstrated-repair.js','utf8')+';this.dr=DR;',c);
c.dr.candidate=structuredClone(candidate);c.dr.source=structuredClone(candidate);c.dr.payload={expected:{text:'Saved'},steps:[{}]};
const receipt={ok:true,batch:'batch',jobs:[{id:'job-exact',batch:'batch',scenario_key:'copy',serial:'phone',params:{n:1,text:'Saved'},status:'queued'}]};
const scope={scenario:'copy',serials:['phone'],params:{n:1,text:'Saved'},repeat:1};
const flush=async()=>{for(let i=0;i<8;i++)await Promise.resolve()};
const tick=async()=>{const entries=[...timers];timers.clear();for(const [,f]of entries)f();await flush()};
async function accept(){await c.demonstratedRepairLaunch();assert.equal(typeof launchOptions.onAccepted,'function','launch omitted receipt callback');
 assert.equal(await launchOptions.onAccepted(receipt,scope,{isCurrent:()=>true}),true);await flush();}
'''


def test_exact_receipt_polling_preserves_form_and_resumes_same_job_after_close():
    run_js(TRACK + r'''
(async()=>{
 await accept();assert.equal(c.dr.candidate.trial.job_id,'job-exact');
 const panel=nodes.drPanel,bodyHtml=nodes.mBody.innerHTML;
 assert(!bodyHtml.includes('Найти пробный запуск'),'normal receipt still asks for manual search');
 assert(!bodyHtml.includes('drReplayAck'),'pending trial offers another full replay');assert.equal(timers.size,1);
 response.trial={state:'pending',status:'held',job_id:'job-exact'};await tick();
 assert.equal(nodes.drPanel,panel,'poll replaced the form and focus');assert(nodes.drTrialStatus.textContent.includes('решения'));
 visible=false;observer.f();assert.equal(timers.size,0,'closing leaves scheduled polling');
 const count=requests.length;await tick();assert.equal(requests.length,count);
 visible=true;await c.demonstratedRepairResume();await flush();
 assert.equal(requests.length,count+1,'reopen must restart verification');assert.equal(requests.at(-1)[1].job_id,'job-exact','reopen selected unrelated job');
 response.trial={state:'clean',status:'passed',job_id:'job-exact'};await tick();
 assert(nodes.drTrialStatus.textContent.includes('Копия проверена'));assert.equal(timers.size,0);
 assert(requests.every(([path])=>!path.endsWith('/trial-options')));
 assert.equal(saved.get('farm.demonstrated-repair.last').tracking.job_id,'job-exact');
})().catch(e=>{console.error(e);process.exit(1)});
''')


@pytest.mark.parametrize('change', ['scenario', 'serials', 'repeat', 'params', 'response-job', 'candidate'])
def test_changed_scope_or_candidate_cannot_claim_trial(change):
    run_js(TRACK + r'''
(async()=>{
 await c.demonstratedRepairLaunch();assert.equal(typeof launchOptions.onAccepted,'function');const change=CHANGE;
 if(change==='scenario')scope.scenario='other';if(change==='serials')scope.serials=['phone','other'];
 if(change==='repeat')scope.repeat=2;if(change==='params')scope.params.text='other';
 if(change==='response-job')receipt.jobs[0].scenario_key='other';if(change==='candidate')c.dr.candidate={...candidate,id:'other'};
 assert.equal(await launchOptions.onAccepted(receipt,scope),false);
 assert.equal(requests.length,1,'scope mismatch must remain an ordinary run');
 assert.equal(timers.size,0);assert(!saved.get('farm.demonstrated-repair.last')?.tracking);
})().catch(e=>{console.error(e);process.exit(1)});
'''.replace('CHANGE', repr(change)))


def test_pending_response_after_close_or_candidate_switch_cannot_update_or_reopen():
    run_js(TRACK + r'''
(async()=>{
 let resolve;c.post=async(path,data)=>{requests.push([path,data]);if(path.endsWith('/launch'))return options;return new Promise(r=>resolve=r)};
 await accept();const original=c.dr.candidate;
 visible=false;observer.f();resolve(response);await flush();
 assert.equal(c.dr.candidate,original,'closed panel consumed late verification');assert.equal(visible,false);assert.equal(timers.size,0);
 visible=true;await c.demonstratedRepairResume();await flush();c.dr.candidate={...candidate,id:'other'};resolve(response);await flush();
 assert.equal(c.dr.candidate.id,'other','late result overwrote different candidate');assert.equal(timers.size,0);
})().catch(e=>{console.error(e);process.exit(1)});
''')


def test_verifier_error_and_failed_result_never_claim_clean_or_resubmit_run():
    run_js(TRACK + r'''
(async()=>{
 await accept();response.trial={state:'not_clean',status:'failed',job_id:'job-exact'};await tick();
 assert(nodes.drTrialStatus.textContent.includes('ошибкой'));assert.equal(timers.size,0);
 response.trial={state:'pending',status:'queued',job_id:'job-exact'};await c.demonstratedRepairResume();await flush();
 c.post=async(path,data)=>{requests.push([path,data]);throw Error('verification unavailable')};await tick();
 assert(!nodes.drTrackingError.hidden);assert(nodes.drTrackingError.textContent.includes('verification unavailable'));
 assert.equal(timers.size,0);assert(!nodes.drTrialStatus.textContent.includes('Копия проверена'));
 assert(requests.every(([path])=>path!=='/api/run'),'tracker must never launch again');
})().catch(e=>{console.error(e);process.exit(1)});
''')


def test_navigation_and_modal_replacement_stop_verification():
    run_js(TRACK + r'''
(async()=>{
 await accept();const count=requests.length;c.S.view='fleet';observer.f();
 assert.equal(timers.size,0,'navigation left polling active');await tick();assert.equal(requests.length,count);
 await c.demonstratedRepairResume();await flush();const afterResume=requests.length;
 nodes.drPanel=undefined;observer.f();await tick();assert.equal(requests.length,afterResume,'another modal kept polling');
})().catch(e=>{console.error(e);process.exit(1)});
''')


def test_closed_run_receipt_is_persisted_without_reopening_and_resumes_exact_job():
    run_js(TRACK + r'''
(async()=>{
 c.demonstratedRepairRemember();await c.demonstratedRepairLaunch();
 visible=false;const bodyBefore=nodes.mBody.innerHTML;
 // Resume may have loaded a new object for the same identity while POST was pending.
 c.dr.candidate=structuredClone(candidate);
 assert.equal(await launchOptions.onAccepted(receipt,scope,{isCurrent:()=>false}),false);
 assert.equal(visible,false);assert.equal(nodes.mBody.innerHTML,bodyBefore);assert.equal(requests.length,1);
 assert(saved.get('farm.demonstrated-repair.last').tracking,'accepted receipt lost after close');
 assert.equal(saved.get('farm.demonstrated-repair.last').tracking.job_id,'job-exact');
 visible=true;await c.demonstratedRepairResume();await flush();
 assert.equal(requests.at(-1)[1].job_id,'job-exact');assert.equal(c.dr.candidate.trial.state,'pending');
 assert(!nodes.mBody.innerHTML.includes('drReplayAck'),'reopen offered duplicate full run');
})().catch(e=>{console.error(e);process.exit(1)});
''')


def test_late_receipt_never_overwrites_a_newer_saved_candidate():
    run_js(TRACK + r'''
(async()=>{
 await c.demonstratedRepairLaunch();c.dr.candidate={...candidate,id:'newer'};c.demonstratedRepairRemember();
 assert.equal(await launchOptions.onAccepted(receipt,scope,{isCurrent:()=>false}),false);
 assert.equal(saved.get('farm.demonstrated-repair.last').candidate_id,'newer');assert(!c.dr.tracking);
 assert(!saved.get('farm.demonstrated-repair.last').tracking);assert.equal(requests.length,1);
})().catch(e=>{console.error(e);process.exit(1)});
''')


def test_navigation_during_submit_cannot_enable_accepted_form_for_resubmission():
    run_js(RUN + r'''
(async()=>{
 open(()=>false);c.rdRenderCheck=()=>{nodes.rdGo.disabled=false};const pending=c.rdGo();await new Promise(setImmediate);c.S.view='fleet';resolve(receipt);await pending;
 assert.equal(nodes.rdGo.disabled,true);const before=runs.length;
 let second=0;c.post=async()=>{second++;return receipt};await c.rdGo();
 assert.equal(second,0,'accepted form submitted again after navigation');assert.equal(runs.length,before);
})().catch(e=>{console.error(e);process.exit(1)});
''')


def test_receipt_arriving_after_resume_updates_status_without_focus_reset_or_new_trial():
    run_js(TRACK + r'''
(async()=>{
 c.demonstratedRepairRemember();await c.demonstratedRepairLaunch();
 c.dr.candidate=structuredClone(candidate);c.demonstratedRepairPaint();const panel=nodes.drPanel,bodyBefore=nodes.mBody.innerHTML;
 await launchOptions.onAccepted(receipt,scope,{isCurrent:()=>false});await flush();
 assert.equal(nodes.drPanel,panel);assert.equal(nodes.mBody.innerHTML,bodyBefore,'late receipt stole form focus');
 assert(nodes.drTrialStatus.textContent.includes('очереди'),'reopened same candidate lacks accepted status');
 const count=requests.filter(([path])=>path.endsWith('/launch')).length;
 await c.demonstratedRepairLaunch();await flush();
 assert.equal(requests.filter(([path])=>path.endsWith('/launch')).length,count,'reopened panel allowed duplicate trial');
})().catch(e=>{console.error(e);process.exit(1)});
''')


def test_manual_fallback_cannot_replace_exact_tracking_even_with_inflight_response():
    run_js(TRACK + r'''
(async()=>{
 c.demonstratedRepairRemember();await c.demonstratedRepairLaunch();c.demonstratedRepairPaint();
 let finishManual;c.post=async(path,data)=>{requests.push([path,data]);
   if(data.job_id==='other')return new Promise(r=>finishManual=r);return structuredClone(response)};
 const manual=c.demonstratedRepairAction('trial',{job_id:'other'});
 await launchOptions.onAccepted(receipt,scope,{isCurrent:()=>false});await flush();
 finishManual({...candidate,trial:{state:'clean',status:'passed',job_id:'other'}});await manual;await flush();
 assert.equal(c.dr.candidate.trial.job_id,'job-exact','late manual response replaced exact tracked job');
 nodes.drTrial={value:'other'};const count=requests.length;
 await c.demonstratedRepairTrials();await c.demonstratedRepairCheckTrial();
 assert.equal(requests.length,count,'manual picker still checked another job after receipt');
 c.dr.candidate.trial={state:'clean',status:'passed',job_id:'other'};c.demonstratedRepairPaint();
 assert(!nodes.mBody.innerHTML.includes('Копия проверена'),'foreign clean job was rendered as tracked proof');await flush();
 assert.equal(c.dr.candidate.trial.job_id,'job-exact');
})().catch(e=>{console.error(e);process.exit(1)});
''')
