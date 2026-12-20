"""Lost ordinary-run responses cannot become independent submissions."""
from pathlib import Path
import subprocess
from _node import require_node

JS = Path(__file__).resolve().parents[2] / 'frontend/js'


def run_js(body):
    setup = r'''
const fs=require('fs'),vm=require('vm'),assert=require('assert');
const storage=new Map(),requests=[],gets=[],toasts=[];let uid=0,lock=Promise.resolve();
const locks={request:(key,fn)=>{const next=lock.then(fn);lock=next.catch(()=>{});return next}};
function make(){
 let visible=true,shown=[],closed=0,values={password:'PRIVATE-PASSWORD',text:'PRIVATE-TEXT'};
 const nodes={};function node(id){return {id,value:'',checked:true,hidden:false,disabled:false,dataset:{},textContent:'',innerHTML:'',contains:()=>false,querySelectorAll:()=>[],getAttribute:()=>null,setAttribute(){},removeAttribute(){},focus(){}};}
 for(const id of ['mTitle','mBody','mActs','rdScen','rdPresets','rdParams','rdWho','rdGo','rdCheck','rdRepeat','rdTrial','rdTrialRow','rdTrialHint','rdFormError','rdReadiness'])nodes[id]=node(id);
 Object.defineProperty(nodes.mBody,'innerHTML',{set(html){this.html=html;nodes.rdScen=node('rdScen');nodes.rdRepeat=node('rdRepeat');nodes.rdRepeat.value='1';},get(){return this.html;}});
 nodes.modal={classList:{contains:()=>visible}};
 const c={console,window:{},navigator:{locks},crypto:{randomUUID:()=>`00000000-0000-4000-8000-${String(++uid).padStart(12,'0')}`},S:{view:'fleet',scenarios:[{key:'demo',name:'Demo',params:{}}],devices:[{serial:'a',online:true}],hidden:new Set(),selected:new Set()},FLEET:{},
 $:id=>nodes[id],document:{activeElement:null,querySelectorAll:()=>[]},t:k=>k,esc:String,
 store:{get:(k,d)=>storage.has(k)?JSON.parse(storage.get(k)):d,set:(k,v)=>storage.set(k,JSON.stringify(v))},
 paramsRead:()=>({...values}),paramsFormHtml:()=>'',setHTML:(el,s)=>{if(el)el.innerHTML=s},disableWithReason:(el,d)=>el.disabled=d,
 toast:(...args)=>toasts.push(args),modalSheet(){},openModal(){visible=true},closeModal(){visible=false;closed++},showRuns:b=>shown.push(b),setTimeout(){},clearTimeout(){},
 post:(url,data)=>new Promise((resolve,reject)=>requests.push({url,data:JSON.parse(JSON.stringify(data)),resolve,reject})),
 api:url=>new Promise((resolve,reject)=>gets.push({url,resolve,reject}))};
 vm.createContext(c);vm.runInContext(fs.readFileSync(process.argv[1]+'/rundialog.js','utf8'),c);
 const renderReadiness=c.rdReadinessRender;
 c.rdReadinessRender=()=>{};c.rdReadinessFor=()=>({loading:false,hasErrors:false});
 c.rdRefresh=()=>{c.window.RD.check={counts:{ready:1},devices:{a:{status:'ready'}}};c.window.RD.checkKey=c.rdSelectionKey();nodes.rdTrialRow.hidden=true;c.rdRenderCheck()};
 function open(callback){c.openRunDialog({scenario:'demo',serials:['a'],onAccepted:callback});}
 return {c,nodes,open,values,shown,renderReadiness,closed:()=>closed,hide:()=>visible=false};
}
const tick=()=>new Promise(setImmediate);
const receipt=id=>({ok:true,command_id:id,batch:'batch-one',jobs:[{id:'job-one',batch:'batch-one',serial:'a'}]});
const fail=status=>Object.assign(Error(status===400?JSON.stringify({code:'run_command_rejected',message:'Rejected before enqueue'}):'failure'),{status});
'''
    result = subprocess.run([require_node(), '-e', setup + body, str(JS)], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    assert 'DONE' in result.stdout


def test_lost_response_recovers_original_receipt_and_callback():
    run_js(r'''
(async()=>{const a=make();let accepted=0;a.open((res,payload)=>{accepted++;assert.equal(payload.params.password,'PRIVATE-PASSWORD');return true});
 const first=a.c.rdGo();await tick();assert.equal(requests.length,1);const id=requests[0].data.command_id;
 assert.ok(id,'ordinary run lacks command identity');assert.ok([...storage.values()].some(s=>s.includes(id)),'identity was not durable before submission');
 assert.ok(![...storage.values()].join('').includes('PRIVATE'),'secret params persisted');
 requests[0].reject(Error('response lost'));await first;
 const recovery=a.c.rdGo();await tick();assert.equal(requests.length,1,'lost response was submitted twice');assert.equal(gets.length,1);assert.ok(gets[0].url.endsWith(id));
 gets[0].resolve(receipt(id));await tick();assert.equal(gets[1].url,'/api/jobs/job-one');gets[1].resolve({...receipt(id).jobs[0],scenario_key:'demo',params:{password:'PRIVATE-PASSWORD',text:'PRIVATE-TEXT'}});await recovery;assert.equal(accepted,1);assert.equal(a.closed(),0);
 await a.c.rdGo();assert.equal(requests.length,1);console.log('DONE');})().catch(e=>{console.error(e);process.exitCode=1});
''')


def test_reload_unknown_and_absent_never_create_new_identity():
    run_js(r'''
(async()=>{const a=make();a.open();const first=a.c.rdGo();await tick();requests[0].reject(Error('lost'));await first;const id=requests[0].data.command_id;
 const b=make();b.open();for(const status of [409,503,undefined]){const check=b.c.rdGo();await tick();gets.at(-1).reject(fail(status));await check;assert.equal(requests.length,1);}
 let check=b.c.rdGo();await tick();gets.at(-1).reject(fail(404));await check;assert.equal(requests.length,1);assert.ok([...storage.values()].some(s=>s.includes(id)),'404 discarded late-request identity');
 b.values.text='changed-after-reload';const retry=b.c.rdGo();await tick();assert.equal(requests.length,2);assert.equal(requests[1].data.command_id,id);requests[1].reject(fail(409));await retry;
 check=b.c.rdGo();await tick();assert.equal(requests.length,2,'conflict spawned a fresh command');gets.at(-1).resolve(receipt(id));await check;assert.deepEqual(b.shown,['batch-one']);console.log('DONE');})().catch(e=>{console.error(e);process.exitCode=1});
''')


def test_tabs_serialize_reservation_and_old_owner_cannot_navigate():
    run_js(r'''
(async()=>{const a=make(),b=make();let callback=0;a.open(()=>{callback++;return true});b.open();
 const first=a.c.rdGo(),second=b.c.rdGo();await tick();assert.equal(requests.length,1,'two tabs dispatched independent commands');assert.equal(gets.length,1);gets[0].reject(fail(409));await second;
 a.open();const id=requests[0].data.command_id;requests[0].resolve(receipt(id));await first;assert.equal(a.closed(),0);assert.deepEqual(a.shown,[]);
 assert.equal(callback,1,'captured receipt consumer should retain its original owner guard');console.log('DONE');})().catch(e=>{console.error(e);process.exitCode=1});
''')


def test_storage_or_lock_unavailable_blocks_submission_and_accounts_skip_recovery():
    run_js(r'''
(async()=>{const a=make();a.open();a.c.store.set=()=>{};await a.c.rdGo();assert.equal(requests.length,0);assert.equal(a.nodes.rdFormError.hidden,false);
 const b=make();b.open();b.c.navigator={};await b.c.rdGo();assert.equal(requests.length,0);assert.equal(b.nodes.rdFormError.hidden,false);
 const d=make();d.open();d.c.window.RD.mode='accounts';await d.c.rdGo();assert.equal(gets.length,0);console.log('DONE');})().catch(e=>{console.error(e);process.exitCode=1});
''')


def test_rejected_receipt_allows_correction_and_invalid_success_stays_pending():
    run_js(r'''
(async()=>{const a=make();a.open();let run=a.c.rdGo();await tick();requests[0].resolve({});await run;
 let check=a.c.rdGo();await tick();assert.equal(requests.length,1);gets[0].reject(fail(400));await check;
 run=a.c.rdGo();await tick();assert.equal(requests.length,2);assert.notEqual(requests[1].data.command_id,requests[0].data.command_id);requests[1].resolve(receipt(requests[1].data.command_id));await run;console.log('DONE');})().catch(e=>{console.error(e);process.exitCode=1});
''')


def test_capacity_refusal_preserves_form_and_allows_only_explicit_new_command():
    run_js(r'''
(async()=>{const a=make();a.open();const before={...a.values};
 let run=a.c.rdGo();await tick();const first=requests[0].data.command_id;
 const refusal=()=>Object.assign(Error(JSON.stringify({code:'queue_capacity_exceeded',submission_state:'not_enqueued',message:'Очередь заполнена. Повторите позже.'})),{status:429});
 requests[0].reject(refusal());await run;
 assert.equal(a.c.rdPendingCommand(),null,'confirmed refusal must not keep an unknown send');
 assert.deepEqual(a.values,before);assert.equal(requests.length,1);assert.equal(a.closed(),0);
 assert.ok(a.nodes.rdFormError.textContent.includes('Очередь заполнена'));
 run=a.c.rdGo();await tick();assert.equal(requests.length,2);assert.notEqual(requests[1].data.command_id,first);
 requests[1].reject(Error('lost'));await run;
 const check=a.c.rdGo();await tick();gets.at(-1).reject(refusal());await check;
 assert.equal(a.c.rdPendingCommand(),null);assert.equal(requests.length,2);
 console.log('DONE');})().catch(e=>{console.error(e);process.exitCode=1});
''')


def test_untyped_rate_limit_keeps_pending_and_power_unknown_renders_safely():
    run_js(r'''
(async()=>{const a=make();a.open();let run=a.c.rdGo();await tick();requests[0].reject(Object.assign(Error('limited'),{status:429}));await run;
 assert.ok(a.c.rdPendingCommand(),'HTTP status alone cannot prove non-dispatch');
 await a.c.rdCommandClear(a.c.rdPendingCommand().command_id);a.nodes.rdScen._rdCommandId=null;
 for(const status of ['power_unknown','future_unknown']){
 a.c.window.RD.check={counts:{[status]:1},devices:{a:{status,reason:'Не удалось проверить заряд и температуру'}}};
 a.c.rdRenderCheck();assert.ok(a.nodes.rdCheck.innerHTML.includes('Не удалось проверить заряд'));
 assert.equal(a.nodes.rdGo.disabled,true);
 }
 console.log('DONE');})().catch(e=>{console.error(e);process.exitCode=1});
''')


def test_another_tab_receipt_does_not_make_old_owner_create_new_command():
    run_js(r'''
(async()=>{const a=make();a.open();const first=a.c.rdGo();await tick();const id=requests[0].data.command_id;requests[0].reject(Error('lost'));await first;
 const b=make();b.open();const recovered=b.c.rdGo();await tick();gets.at(-1).resolve(receipt(id));await recovered;
 const original=a.c.rdGo();await tick();assert.equal(requests.length,1,'confirmed other tab unlocked original owner for a new command');assert.ok(gets.at(-1).url.endsWith(id));gets.at(-1).resolve(receipt(id));await original;console.log('DONE');})().catch(e=>{console.error(e);process.exitCode=1});
''')


def test_arbitrary_bad_request_and_corrupt_marker_fail_closed():
    run_js(r'''
(async()=>{const a=make();a.open();let run=a.c.rdGo();await tick();requests[0].reject(Error('lost'));await run;
 const id=requests[0].data.command_id;let check=a.c.rdGo();await tick();gets.at(-1).reject(Object.assign(Error('invalid command'),{status:400}));await check;
 check=a.c.rdGo();await tick();assert.equal(requests.length,1);gets.at(-1).resolve(receipt(id));await check;
 const b=make();storage.set('farm.run.pending-command.v1','{}');b.open();await b.c.rdGo();assert.equal(requests.length,1,'corrupt marker silently discarded');console.log('DONE');})().catch(e=>{console.error(e);process.exitCode=1});
''')


def test_reloaded_absent_retry_keeps_identity_after_another_tab_confirms():
    run_js(r'''
(async()=>{const a=make();a.open();const first=a.c.rdGo();await tick();const id=requests[0].data.command_id;requests[0].reject(Error('lost'));await first;
 const b=make();b.open();const absent=b.c.rdGo();await tick();gets.at(-1).reject(fail(404));await absent;
 const recovered=a.c.rdGo();await tick();gets.at(-1).resolve(receipt(id));await recovered;
 const retry=b.c.rdGo();await tick();assert.equal(requests.length,2);assert.equal(requests[1].data.command_id,id,'another tab clearing the marker changed retry identity');requests[1].resolve(receipt(id));await retry;console.log('DONE');})().catch(e=>{console.error(e);process.exitCode=1});
''')


def test_changed_404_retry_cannot_replace_original_callback_scope():
    run_js(r'''
(async()=>{const a=make();let received=[];a.open((res,scope)=>{received.push([scope.params.text,res.jobs[0].params.text]);return true});
 let run=a.c.rdGo();await tick();const id=requests[0].data.command_id;requests[0].reject(Error('lost'));await run;
 let check=a.c.rdGo();await tick();gets.at(-1).reject(fail(404));await check;
 a.values.text='CHANGED-RETRY';run=a.c.rdGo();await tick();requests[1].reject(fail(409));await run;
 check=a.c.rdGo();await tick();gets.at(-1).resolve(receipt(id));await tick();
 assert.equal(gets.at(-1).url,'/api/jobs/job-one','recovered receipt lacks authoritative job metadata');
 gets.at(-1).resolve({...receipt(id).jobs[0],scenario_key:'demo',params:{password:'PRIVATE-PASSWORD',text:'PRIVATE-TEXT'}});await check;
 assert.deepEqual(received,[['PRIVATE-TEXT','PRIVATE-TEXT']],'retry replaced original callback snapshot');
 assert.equal(requests.length,2);console.log('DONE');})().catch(e=>{console.error(e);process.exitCode=1});
''')


def test_recovery_missing_or_mismatched_job_uses_neutral_batch_navigation():
    run_js(r'''
(async()=>{for(const mismatch of [false,true]){storage.clear();const a=make();let accepted=0;a.open(()=>{accepted++;return true});
 let run=a.c.rdGo();await tick();const request=requests.at(-1),id=request.data.command_id;request.reject(Error('lost'));await run;
 const check=a.c.rdGo();await tick();gets.at(-1).resolve(receipt(id));await tick();assert.equal(gets.at(-1).url,'/api/jobs/job-one');
 if(mismatch)gets.at(-1).resolve({id:'job-other',batch:'batch-one',serial:'a',scenario_key:'demo',params:{text:'PRIVATE-TEXT'}});else gets.at(-1).reject(fail(404));
 await check;assert.equal(accepted,0);assert.deepEqual(a.shown,['batch-one']);}
 console.log('DONE');})().catch(e=>{console.error(e);process.exitCode=1});
''')


def test_rejected_owner_callback_cannot_follow_another_tabs_command():
    run_js(r'''
(async()=>{const a=make();let accepted=0;a.open(()=>{accepted++;return true});
 let run=a.c.rdGo();await tick();requests[0].reject(Error('lost A'));await run;
 let check=a.c.rdGo();await tick();gets.at(-1).reject(fail(400));await check;
 const b=make();b.open();run=b.c.rdGo();await tick();const other=requests.at(-1),id=other.data.command_id;other.reject(Error('lost B'));await run;
 check=a.c.rdGo();await tick();gets.at(-1).reject(fail(404));await check;
 run=a.c.rdGo();await tick();const retry=requests.at(-1);assert.equal(retry.data.command_id,id);const getCount=gets.length;retry.resolve(receipt(id));await tick();
 assert.equal(gets.length,getCount,'unrelated callback requested metadata for another command');await run;
 assert.equal(accepted,0,'callback A accepted command B');assert.deepEqual(a.shown,['batch-one']);console.log('DONE');})().catch(e=>{console.error(e);process.exitCode=1});
''')


def test_data_mode_ignores_pending_ordinary_command_without_dispatch():
    run_js(r'''
(async()=>{const a=make();a.open();const run=a.c.rdGo();await tick();requests[0].reject(Error('lost'));await run;
 a.c.openRunDialog({scenario:'demo',serials:['a'],dataMode:true});
 assert.ok(a.nodes.mActs.innerHTML.includes('rdOpenTable()'));assert.ok(!a.nodes.mActs.innerHTML.includes('rdGo()'));
 assert.equal(a.c.rdReadinessScope(),null);assert.equal(a.c.rdCommandRender(),false);
 await a.c.rdGo();await a.c.rdRecoverCommand({command_id:requests[0].data.command_id});
 assert.equal(requests.length,1);assert.equal(gets.length,0,'preparation queried ordinary recovery');
 a.open();const recovery=a.c.rdGo();await tick();assert.equal(gets.length,1);gets[0].reject(fail(409));await recovery;
 assert.equal(requests.length,1);console.log('DONE');})().catch(e=>{console.error(e);process.exitCode=1});
''')


def test_late_submission_failure_does_not_report_into_replacement_dialog():
    run_js(r'''
(async()=>{const a=make();a.open();const first=a.c.rdGo();await tick();
 const id=requests[0].data.command_id;a.open();
 a.nodes.rdFormError.hidden=false;a.nodes.rdFormError.textContent='Replacement form message';
 requests[0].reject(Error('Old request lost'));await first;
 assert.equal(toasts.length,0,'old submission reported an error into the replacement flow');
 assert.equal(a.nodes.rdFormError.textContent,'Replacement form message');
 assert.equal(a.closed(),0);assert.deepEqual(a.shown,[]);
 const recovery=a.c.rdGo();await tick();assert.equal(requests.length,1,'old failure cleared durable identity');
 assert.ok(gets.at(-1).url.endsWith(id));gets.at(-1).resolve(receipt(id));await recovery;
 assert.deepEqual(a.shown,['batch-one']);console.log('DONE');})().catch(e=>{console.error(e);process.exitCode=1});
''')


def test_trial_handoff_keeps_revision_and_blocks_scenario_replacement():
    run_js(r'''
(async()=>{const a=make();a.c.openRunDialog({scenario:'demo',serials:['a'],expected_revision:'a'.repeat(64)});
 assert(a.nodes.rdScen.disabled,'tested scenario can be silently replaced');
 const first=a.c.rdGo();await tick();assert.equal(requests[0].data.expected_revision,'a'.repeat(64));
 requests[0].resolve(receipt(requests[0].data.command_id));await first;
 a.c.S.scenarios.push({key:'other',name:'Other',params:{}});
 a.c.openRunDialog({scenario:'demo',serials:['a'],expected_revision:'a'.repeat(64)});
 a.nodes.rdScen.value='other';a.c.rdScenarioChanged();await a.c.rdGo();
 assert.equal(requests.length,1,'different scenario reused original evidence');assert(!a.nodes.rdFormError.hidden);
 console.log('DONE');})().catch(e=>{console.error(e);process.exitCode=1});
''')


def test_revision_rejection_receipt_can_be_cleared_without_enqueuing():
    run_js(r'''
(async()=>{const a=make();a.open();const first=a.c.rdGo();await tick();requests[0].reject(fail(409));await first;
 const check=a.c.rdGo();await tick();gets[0].reject(Object.assign(Error(JSON.stringify({code:'run_command_rejected'})),{status:409}));await check;
 assert.equal(a.c.rdPendingCommand(),null);assert.equal(requests.length,1);
 console.log('DONE');})().catch(e=>{console.error(e);process.exitCode=1});
''')


def test_step_shots_opt_in_preserves_request_fingerprint_on_recovery():
    run_js(r'''
(async()=>{
 for(const wanted of [false,true]){
   storage.clear();
   const a=make(),shots=a.nodes.rdStepShots={checked:wanted,focus(){}};
   a.open();const html=a.nodes.mBody.innerHTML;
   assert(html.indexOf('id="rdStepShots"')>html.indexOf('id="rdFlowPanel2"'));
   assert(!html.match(/<input[^>]*id="rdStepShots"[^>]*checked/));
   const run=a.c.rdGo();await tick();
   const original=requests.at(-1),id=original.data.command_id;
   assert.equal(original.url,'/api/run');
   assert.equal(original.data.step_shots,wanted?true:undefined);
   assert(shots.disabled);
   original.reject(Error('lost'));await run;
   assert.equal(a.c.rdPendingCommand().step_shots,wanted?true:undefined);
   assert(shots.disabled);
   const b=make();b.nodes.rdStepShots={checked:!wanted,focus(){}};b.open();
   assert(b.nodes.rdStepShots.disabled);
   const check=b.c.rdGo();await tick();gets.at(-1).reject(fail(404));await check;
   assert(!b.nodes.rdStepShots.disabled);
   await b.c.rdGo();assert.strictEqual(requests.at(-1),original,'changed capture flag must block retry');
   b.nodes.rdStepShots.checked=wanted;
   const retry=b.c.rdGo();await tick();const request=requests.at(-1);
   assert.notStrictEqual(request,original);assert.deepEqual(request.data,original.data);
   request.resolve(receipt(id));await retry;
 }
 const a=make();a.open();const input=a.nodes.rdStepShots={checked:true};
 a.nodes.rdTrialRow.hidden=false;a.nodes.rdTrial.checked=true;
 a.c.rdRenderShots();assert(input.disabled);assert(!input.checked);
 a.nodes.rdTrial.checked=false;a.c.rdRenderShots();assert(!input.disabled);assert(!input.checked);
 console.log('DONE');
})().catch(e=>{console.error(e);process.exitCode=1});
''')
