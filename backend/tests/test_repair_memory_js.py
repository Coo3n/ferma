"""Remembered repair UI: explicit reuse, old-server fallback and async ownership."""
from pathlib import Path
import subprocess

from _node import require_node


SOURCE = Path(__file__).resolve().parents[2] / 'frontend/js/repair-rollout.js'
HARNESS = r'''
const fs = require('fs'), vm = require('vm'), assert = require('assert');
const source = fs.readFileSync(process.argv[1], 'utf8');
const group = (id = 'a') => ({id, scenario_key:'scenario_'+id, scenario_name:'Сценарий '+id,
 step_index:1, execution_revision:'rev', execution_bundle_revision:'bundle',
 representative:{job_id:'failed_'+id}, job_ids:['failed_'+id,'other_'+id]});
const suggestion = () => ({id:'origin_a', scenario_key:'scenario_a', step_index:1,
 trial_job_id:'trial_a', verified_at:1796112000, evidence:'local_clean_trial', remote_outcome:'not_checked'});
const candidate = () => ({id:'fresh', scenario_name:'Сценарий a', step_index:1, state:'candidate',
 representative:'failed_a', reused_from:{rollout_id:'origin_a',trial_job_id:'trial_a'},
 trial:{state:'unverified'}, copy:null, receipt:null,
 cases:[{job_id:'failed_a',name:'Телефон',state:'compatible'}]});
function harness() {
 let shown=false, panels={}, opens=0;
 const requests=[], repairs=[], launches=[], saved=[], toasts=[];
 const body={};
 Object.defineProperty(body,'innerHTML',{
  set(html) {
   this.html=html; panels={};
   for (const id of ['rroPanel','rroMemory']) if (html.includes('id="'+id+'"')) panels[id]={};
  }, get() { return this.html||''; }
 });
 const nodes={mBody:body,mTitle:{},mActs:{},modal:{classList:{contains:()=>shown}}};
 const ctx={console,Set,JSON,Date,encodeURIComponent,$:id=>panels[id]||nodes[id],
  esc:x=>String(x??''), t:k=>k,
  S:{job:'failed_a',jobs:[{id:'failed_a',status:'failed',scenario_key:'scenario_a',scenario_name:'Сценарий a',
    execution_revision:'rev',execution_bundle_revision:'bundle'}],deviations:[{id:'deviation_a',job_id:'failed_a',kind:'fail',
    scenario_key:'scenario_a',step_index:1,shot:'99_failure.jpg'}]},
  store:{get:()=>'',set:(...args)=>saved.push(args)}, modalSheet:()=>{},
  openModal:()=>{shown=true;opens++}, toast:(...args)=>toasts.push(args),
  deviationRepairFail:id=>repairs.push({manual:id}),
  repairOpen:async options=>{repairs.push(options);body.innerHTML='<div id="picker"></div>';shown=true},
  loadScenarios:async()=>{}, openRunDialog:options=>launches.push(options),
  FAILURE_CLUSTERS:{selected:'a',error:'',data:{groups:[group('a'),group('b')]}},
  api:(url,options)=>new Promise((resolve,reject)=>requests.push({url,options,resolve,reject}))};
 ctx.window=ctx; vm.createContext(ctx); vm.runInContext(source,ctx);
 return {ctx,body,nodes,requests,repairs,launches,saved,toasts,
  get opens(){return opens}, get shown(){return shown}, close:()=>{shown=false},
  replace:()=>{body.innerHTML='Другой диалог';shown=true}, state:expr=>vm.runInContext(expr,ctx)};
}
const reject = (request,status,message='Ошибка') => request.reject(Object.assign(new Error(message),{status}));
async function showSuggestion(h) {
 const pending=h.ctx.repairRolloutStart('a');
 h.requests[0].resolve({suggestions:[suggestion()]}); await pending;
}
'''


def run_js(body):
    script = HARNESS + r'''
const watchdog=setTimeout(()=>{throw Error('Async repair-memory scenario did not finish');},2000);
(async()=>{
''' + body + r'''
})().catch(error=>{console.error(error);process.exitCode=1;}).finally(()=>clearTimeout(watchdog));
'''
    result = subprocess.run([require_node(), '-e', script, str(SOURCE)],
                            capture_output=True, text=True, timeout=10)
    assert result.returncode == 0, result.stdout + result.stderr


def test_suggestions_show_source_and_scope_and_only_explicit_reuse_creates_candidate():
    run_js(r'''
const h=harness(), pending=h.ctx.repairRolloutStart('a');
assert.equal(h.requests.length,1);
assert.equal(h.requests[0].url,'/api/repair-rollouts/suggestions/failed_a');
assert.equal(h.requests[0].options,undefined,'history lookup must be read-only');
assert.equal(h.repairs.length,0);
h.requests[0].resolve({suggestions:[suggestion()],truncated:true}); await pending;
assert(h.body.innerHTML.includes('trial_a'),'show the source trial');
assert(!h.nodes.mActs.innerHTML.includes('Закрыть'),'modal already has a close icon');
assert(h.body.innerHTML.includes('Сценарий a') && h.body.innerHTML.includes('шаг 2'),'show the scope');
assert(h.body.innerHTML.includes('проверенной части истории'),'do not claim a complete scan');
assert.equal(h.requests.length,1,'listing must not create a candidate');
const reuse=h.ctx.repairRolloutReuse(0);
await h.ctx.repairRolloutReuse(0);
assert.equal(h.requests.length,2,'double click must send just one reuse');
assert.equal(h.requests[1].url,'/api/repair-rollouts/origin_a/reuse');
assert.equal(h.requests[1].options.method,'POST');
assert.deepEqual(JSON.parse(h.requests[1].options.body),{representative:'failed_a',job_ids:['failed_a','other_a']});
h.requests[1].resolve(candidate()); await reuse;
assert.equal(h.state('RRO.data.id'),'fresh');
assert.equal(h.state('RRO.data.trial.state'),'unverified');
assert.equal(h.state('RRO.data.copy'),null);
assert.equal(h.state('RRO.data.receipt'),null);
assert(h.body.innerHTML.includes('Создать копию для пробы'));
assert.equal(h.saved[0][1],'fresh');
assert.equal(h.requests.length,2,'reuse must not automatically stage/probe/apply/launch/run');
assert.equal(h.launches.length,0,'reuse must not open a run dialog');
''')


def test_single_failed_run_reuses_verified_memory_or_opens_manual_repair():
    run_js(r'''
const h=harness(), pending=h.ctx.repairRolloutStartForJob('failed_a','deviation_a');
assert.equal(h.requests.length,1);
assert.equal(h.requests[0].url,'/api/repair-rollouts/suggestions/failed_a');
assert.equal(h.requests[0].options,undefined,'single run lookup is read-only');
h.requests[0].resolve({suggestions:[suggestion()]});await pending;
assert(h.body.innerHTML.includes('Проба без ошибок'));
const reuse=h.ctx.repairRolloutReuse(0);
assert.deepEqual(JSON.parse(h.requests[1].options.body),{representative:'failed_a',job_ids:['failed_a']});
h.requests[1].resolve(candidate());await reuse;
assert.equal(h.state('RRO.data.trial.state'),'unverified','reuse prepares another trial, never runs it');
assert.equal(h.launches.length,0);
const empty=harness(), find=empty.ctx.repairRolloutStartForJob('failed_a','deviation_a');
empty.requests[0].resolve({suggestions:[]});await find;
assert.deepEqual(empty.repairs,[{manual:'deviation_a'}]);
const failed=harness(), search=failed.ctx.repairRolloutStartForJob('failed_a','deviation_a');
reject(failed.requests[0],503,'Журнал недоступен');await search;
assert(failed.nodes.mActs.innerHTML.includes('Выбрать цель вручную'));
await failed.ctx.repairRolloutManual();
assert.deepEqual(failed.repairs,[{manual:'deviation_a'}],'lookup failure still offers manual repair');
''')


def test_single_run_memory_rejects_changed_scope_and_external_uncertainty():
    run_js(r'''
const h=harness(), pending=h.ctx.repairRolloutStartForJob('failed_a','deviation_a');
h.requests[0].resolve({suggestions:[suggestion()]});await pending;
h.ctx.S.jobs[0].execution_revision='changed';
await h.ctx.repairRolloutReuse(0);
assert.equal(h.requests.length,1,'changed source revision blocks reuse before POST');
const unknown=harness();unknown.ctx.S.jobs[0].error_info={kind:'operation_uncertain'};
await unknown.ctx.repairRolloutStartForJob('failed_a','deviation_a');
assert.equal(unknown.requests.length,0);
assert.equal(unknown.repairs.length,0,'unknown external outcome cannot offer repair');
''')


def test_empty_history_and_old_server_fall_back_to_existing_manual_picker():
    run_js(r'''
for (const outcome of ['empty','lookup404','reuse404']) {
 const h=harness(), pending=h.ctx.repairRolloutStart('a');
 if (outcome==='lookup404') reject(h.requests[0],404);
 else h.requests[0].resolve({suggestions:outcome==='empty'?[]:[suggestion()],truncated:true});
 await pending;
 if (outcome==='reuse404') {
  const reuse=h.ctx.repairRolloutReuse(0);reject(h.requests[1],404);await reuse;
 }
 assert.equal(h.repairs.length,1,outcome+' must preserve the manual path');
 const options=h.repairs[0];
 assert.equal(options.mode,'fail');assert.equal(options.jobId,'failed_a');
 assert.equal(options.scenarioKey,'scenario_a');assert.equal(options.stepIndex,1);
 assert.equal(options.dumpUrl,'/api/repair-rollouts/snapshot/failed_a');
 assert.deepEqual(Array.from(options.rolloutGroup.job_ids),['failed_a','other_a']);
 assert.equal(h.state('RRO.data'),null);
}
''')


def test_history_and_stale_reuse_errors_are_visible_and_offer_manual_recovery():
    run_js(r'''
for (const status of [503,409]) {
 const h=harness(), pending=h.ctx.repairRolloutStart('a');
 reject(h.requests[0],status,'История недоступна');await pending;
 assert.equal(h.repairs.length,0,'an error must not look like an empty successful scan');
 assert(h.body.innerHTML.includes('История недоступна'));
 assert(h.nodes.mActs.innerHTML.includes('Повторить поиск'));
 assert(h.nodes.mActs.innerHTML.includes('Выбрать цель вручную'));
 await h.ctx.repairRolloutManual();assert.equal(h.repairs.length,1);
}
const h=harness();await showSuggestion(h);
const reuse=h.ctx.repairRolloutReuse(0);reject(h.requests[1],409,'Экран изменился');await reuse;
assert(h.body.innerHTML.includes('Экран изменился'));
assert.equal(h.state('RRO.data'),null);
assert(h.nodes.mActs.innerHTML.includes('Выбрать цель вручную'));
await h.ctx.repairRolloutManual();assert.equal(h.repairs.length,1);
''')


def test_pending_history_does_not_replace_closed_or_changed_dialog_or_manual_choice():
    run_js(r'''
for (const action of ['close','replace','manual']) {
 const h=harness(), pending=h.ctx.repairRolloutStart('a');
 if (action==='manual') await h.ctx.repairRolloutManual();else h[action]();
 h.requests[0].resolve({suggestions:action==='close'?[suggestion()]:[]});await pending;
 if (action==='close') {assert.equal(h.shown,false);assert.equal(h.opens,1);}
 if (action==='replace') assert.equal(h.body.innerHTML,'Другой диалог');
 assert.equal(h.repairs.length,action==='manual'?1:0,'late history cannot reopen or replace the active workflow');
}
''')


def test_history_response_belongs_to_latest_group_and_current_representative():
    run_js(r'''
let h=harness(), old=h.ctx.repairRolloutStart('a');
h.ctx.FAILURE_CLUSTERS.selected='b';const current=h.ctx.repairRolloutStart('b');
h.requests[1].resolve({suggestions:[]});await current;
h.requests[0].resolve({suggestions:[suggestion()]});await old;
assert.equal(h.repairs.length,1);assert.equal(h.repairs[0].jobId,'failed_b');
assert(h.body.innerHTML.includes('picker'),'old result cannot replace the latest picker');
h=harness();old=h.ctx.repairRolloutStart('a');
h.ctx.FAILURE_CLUSTERS.data.groups[0].representative.job_id='changed';
h.requests[0].resolve({suggestions:[]});await old;
assert.equal(h.repairs.length,0,'changed representative invalidates even the fallback');
assert(h.body.innerHTML.includes('Группа обновилась'));
''')


def test_reuse_rejects_changed_scope_and_keeps_closed_candidate_resumable():
    run_js(r'''
for (const field of ['step_index','execution_revision','execution_bundle_revision']) {
 const h=harness();await showSuggestion(h);
 h.ctx.FAILURE_CLUSTERS.data.groups[0][field]=field==='step_index'?2:'new_revision';
 await h.ctx.repairRolloutReuse(0);
 assert.equal(h.requests.length,1,'changed '+field+' must block reuse before POST');
}
const h=harness();await showSuggestion(h);
const reuse=h.ctx.repairRolloutReuse(0), opens=h.opens;h.close();
h.requests[1].resolve(candidate());await reuse;
assert.equal(h.shown,false);assert.equal(h.opens,opens,'late reuse must not reopen the modal');
assert.equal(h.saved[0][1],'fresh','explicitly created candidate must remain resumable');
''')


def test_late_reuse_does_not_overwrite_newer_candidate_or_resume_pointer():
    run_js(r'''
const h=harness();await showSuggestion(h);
const oldReuse=h.ctx.repairRolloutReuse(0), current=h.ctx.repairRolloutOpen('newer');
h.requests[2].resolve({...candidate(),id:'newer'});await current;
h.requests[1].resolve(candidate());await oldReuse;
assert.equal(h.state('RRO.data.id'),'newer','late reuse cannot replace the current candidate');
assert.equal(h.saved.length,0,'late reuse cannot overwrite the resume pointer from another flow');
assert.equal(h.requests.length,3);
''')
