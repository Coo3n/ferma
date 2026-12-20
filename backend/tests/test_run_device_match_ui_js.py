"""Isolated proposal UI: bounded reads, stale owners, exact acceptance, no dispatch."""
from pathlib import Path
import subprocess
from _node import require_node

JS = Path(__file__).resolve().parents[2] / 'frontend/js'
PRELUDE = r'''
const fs=require('fs'),vm=require('vm'),assert=require('assert');
let now=Date.parse('2026-12-01T10:00:00Z'),visible=true,refreshes=0,renders=0;
class Clock extends Date {static now(){return now;}}
const nodes={},requests=[];const node=id=>nodes[id]||=( {id,value:'',innerHTML:'',hidden:false,disabled:false,open:false,
 setAttribute(){},removeAttribute(){},focus(){this.focused=true},contains(){return false}} );
for(const id of ['rdScen','rdMatchResults','rdMatchPropose','rdMatchCount','rdRecipientsToggle','rdMatchDisclosure'])node(id);
nodes.rdScen.value='demo';nodes.modal={classList:{contains:()=>visible}};
const revision='a'.repeat(64),scenario={key:'demo',bundle_revision:revision,accounts_complete:true,needs_accounts:[],error:''};
const devices=[{serial:'a',name:'Alpha',online:true,enabled:true,group:'North'},
 {serial:'b',name:'Beta',online:true,enabled:true,group:'North',busy_job:'job'},
 {serial:'c',name:'Gamma',online:true,enabled:true,group:'South'}];
let observations={},catalog={blocks:[scenario]};
const c={console,window:{},Date:Clock,S:{devices,hidden:new Set(),scenarios:[{key:'demo',params:{}}]},
 RD:{mode:'devices',who:'group',group:'North',tag:'',picked:new Set(),submitting:false,recipientEditor:true},
 $:id=>nodes[id],rdScenario:()=>c.S.scenarios.find(s=>s.key===nodes.rdScen.value),rdParams:()=>({text:'same'}),
 document:{activeElement:null},esc:value=>String(value).replaceAll('&','&amp;').replaceAll('<','&lt;').replaceAll('"','&quot;'),
 rdRefresh:()=>refreshes++,rdRenderWho:()=>renders++,
 api:async url=>{requests.push({url});return catalog},
 post:async(url,data)=>{requests.push({url,data:JSON.parse(JSON.stringify(data))});
  if(url==='/api/run/preflight')return {devices:Object.fromEntries(data.serials.map(serial=>[serial,{status:serial==='b'?'busy':'ready'}]))};
  if(url==='/api/devices/readiness')return {requirements:data.requirements,requirements_revision:revision,devices:observations};
  throw Error('Forbidden request '+url);
 }};
vm.createContext(c);for(const file of ['run-device-match','run-device-match-ui'])vm.runInContext(fs.readFileSync(process.argv[1]+'/'+file+'.js','utf8'),c);
function state(){return vm.runInContext('RD_MATCH',c)}
function start(){c.rdMatchReset(nodes.rdScen);c.rdMatchInput('count','2');}
function observation(value=33,status='matched'){
 const stamp=new Date(now).toISOString();return {status:'measured',age_ms:0,checked_at:stamp,report:{checked_at:stamp},
 requirements_check:{status,requirements_revision:revision,checks:[{id:'min_api',expected:31,observed:value,status,observed_at:stamp}]}};
}
const tick=()=>new Promise(setImmediate);
'''


def run_js(body):
    script = PRELUDE + '\n(async()=>{' + body + '\nconsole.log("DONE")})().catch(error=>{console.error(error);process.exitCode=1});'
    result = subprocess.run([require_node(), '-e', script, str(JS)], capture_output=True, text=True, timeout=15)
    assert result.returncode == 0, result.stderr
    assert 'DONE' in result.stdout, 'asynchronous proposal checks did not finish'


def test_neutral_proposal_and_explicit_conditions_use_only_bounded_reads():
    run_js(r'''
start();const html=c.rdMatchHtml();assert.ok(html.includes('rdMatchDisclosure'));assert.ok(html.includes('Из группы'));
assert.equal((html.match(/<details/g)||[]).length,1,'application filters should be one disclosure deep');
for (const field of ['rdMatchApi','rdMatchPackage','rdMatchVersion'])
  assert(html.indexOf('id="'+field+'"') > 0 && html.indexOf('id="'+field+'"') < html.indexOf('id="rdMatchPropose"'));
await c.rdMatchPropose();assert.deepEqual(Array.from(c.RD.picked),[],'proposal changed manual selection');
assert.deepEqual(Array.from(state().proposal.serials),['a','b']);
assert.equal(requests.filter(r=>r.url==='/api/devices/readiness').length,0,'neutral shortlist probed devices');
assert.ok(nodes.rdMatchResults.innerHTML.includes('Условия API и версии не заданы'));
c.rdMatchInput('min_api','31');observations={a:observation(),b:{...observation(),requirements_check:{status:'unknown',requirements_revision:revision,checks:[]}}};
await c.rdMatchPropose();const scans=requests.filter(r=>r.url==='/api/devices/readiness');assert.equal(scans.length,1);
assert.deepEqual(scans[0].data.serials,['a','b']);assert.equal(scans[0].data.requirements.min_api,31);
assert.deepEqual(Array.from(state().proposal.serials),['a']);assert.deepEqual(Array.from(state().proposal.unknown,x=>x.serial),['b']);
assert.ok(nodes.rdMatchResults.innerHTML.includes('1 из 2'));assert.ok(nodes.rdMatchResults.innerHTML.includes('Не хватает данных'));
assert.ok(nodes.rdMatchResults.innerHTML.includes('Применить 1'));
for(let i=0;i<5;i++)c.rdMatchHtml();assert.equal(requests.filter(r=>r.url==='/api/devices/readiness').length,1,'render repeated probes');
assert.ok(requests.every(r=>['/api/scenarios/blocks','/api/run/preflight','/api/devices/readiness'].includes(r.url)));
''')


def test_late_scope_owner_and_input_responses_never_apply():
    run_js(r'''
start();let finish;c.api=url=>{requests.push({url});return new Promise(resolve=>finish=resolve)};
let task=c.rdMatchPropose();c.RD.group='South';finish(catalog);await task;
assert.equal(state().proposal,null);assert.equal(state().busy,false);assert.equal(requests.filter(r=>r.url==='/api/run/preflight').length,0);
c.RD.group='North';task=c.rdMatchPropose();c.rdMatchInput('count','1');finish(catalog);await task;assert.equal(state().proposal,null);
task=c.rdMatchPropose();const old=state();nodes.rdScen={...node('replacement'),value:'demo'};c.rdMatchReset(nodes.rdScen);finish(catalog);await task;
assert.notEqual(state(),old);assert.equal(state().proposal,null);assert.equal(state().busy,false);
task=c.rdMatchPropose();visible=false;finish(catalog);await task;assert.equal(state().proposal,null);
''')


def test_delayed_readiness_reply_is_not_a_fresh_matching_proposal():
    run_js(r'''
start();c.rdMatchInput('min_api','31');observations={a:observation(),b:observation()};
const original=c.post;let deliver;
c.post=(url,data)=>url==='/api/devices/readiness'?new Promise(resolve=>deliver=()=>resolve({elapsed_ms:100,requirements:data.requirements,requirements_revision:revision,devices:observations})):original(url,data);
const pending=c.rdMatchPropose();await tick();now+=31000;deliver();await pending;
assert.equal(state().proposal.serials.length,0);
assert.equal(state().proposal.unknown.length,2,'late facts must not prove task fitness');
await c.rdMatchApply();assert.equal(c.RD.picked.size,0);
assert.ok(requests.every(r=>['/api/scenarios/blocks','/api/run/preflight'].includes(r.url)));
''')


def test_acceptance_freezes_displayed_ids_and_conditions_without_replacements():
    run_js(r'''
start();await c.rdMatchPropose();c.S.devices[0].online=false;await c.rdMatchApply();assert.equal(c.RD.who,'group');assert.equal(c.RD.picked.size,0);
c.S.devices[0].online=true;await c.rdMatchPropose();await c.rdMatchApply();
assert.equal(c.RD.who,'phones');assert.deepEqual(Array.from(c.RD.picked),['a','b']);assert.equal(c.RD.recipientEditor,false);assert.equal(refreshes,1);
c.S.devices.push({serial:'better',online:true,group:'North'});c.S.devices[0].online=false;c.rdMatchHtml();
assert.deepEqual(Array.from(c.RD.picked),['a','b'],'poll replaced an accepted device');
c.S.devices[0].online=true;c.rdMatchInput('min_api','31');observations={a:observation(),b:observation()};
await c.rdMatchPropose();await c.rdMatchApply();const rules=c.rdMatchAcceptedRequirements();assert.equal(rules.min_api,31);
rules.min_api=1;assert.equal(c.rdMatchAcceptedRequirements().min_api,31,'handoff mutated conditions');
const accepted=c.rdMatchAccepted();assert.deepEqual(Array.from(accepted.serials),['a','b']);
assert.ok(c.rdMatchAcceptedIssue({receivedAt:now,data:{requirements:c.rdMatchAcceptedRequirements(),requirements_revision:revision,devices:{a:observation(29,'mismatch'),b:observation()}}}));
c.RD.picked.delete('a');assert.equal(c.rdMatchAcceptedRequirements(),null,'manual membership edit retained proposal conditions');
''')


def test_unknown_account_metadata_read_errors_and_expiry_keep_manual_path():
    run_js(r'''
start();catalog={blocks:[{...scenario,accounts_complete:false}]};await c.rdMatchPropose();
assert.ok(nodes.rdMatchResults.innerHTML.includes('вручную'));assert.equal(requests.filter(r=>r.url==='/api/run/preflight').length,0);
catalog={blocks:[{...scenario,needs_accounts:['vk']}]};for(const d of devices)d.accounts=[{platform:'vk',status:'active'}];
await c.rdMatchPropose();assert.equal(state().proposal.serials.length,2);assert.ok(nodes.rdMatchResults.innerHTML.includes('сессия не проверена'));
const original=c.post;c.rdMatchInput('min_api','31');c.post=async(url,data)=>{if(url==='/api/devices/readiness')throw Error('timeout');return original(url,data)};
await c.rdMatchPropose();assert.equal(state().proposal.serials.length,0);assert.equal(state().proposal.unknown.length,2);assert.ok(nodes.rdMatchResults.innerHTML.includes('timeout'));
c.post=original;c.rdMatchInput('min_api','');await c.rdMatchPropose();now+=30000;await c.rdMatchApply();assert.equal(c.RD.picked.size,0,'expired preflight accepted');
const count=requests.length;c.rdMatchInput('count','0');await c.rdMatchPropose();assert.equal(requests.length,count);
''')


def test_editing_unaccepted_proposal_does_not_remove_accepted_conditions():
    run_js(r'''
start();c.rdMatchInput('min_api','31');observations={a:observation(),b:observation()};await c.rdMatchPropose();await c.rdMatchApply();
c.rdMatchInput('min_api','29');c.rdMatchInput('count','1');
assert.equal(c.rdMatchAcceptedRequirements().min_api,31,'unaccepted conditions changed the current selection');
assert.deepEqual(Array.from(c.RD.picked),['a','b']);
c.rdMatchChanged('selection');assert.equal(c.rdMatchAcceptedRequirements(),null,'explicit manual changes should clear proposal provenance');
''')


def test_accept_rechecks_bundle_revision_and_late_acceptance_cannot_overwrite_edits():
    run_js(r'''
start();await c.rdMatchPropose();catalog={blocks:[{...scenario,bundle_revision:'b'.repeat(64)}]};
await c.rdMatchApply();assert.equal(c.RD.picked.size,0,'changed scenario accepted an old proposal');
assert.ok(nodes.rdMatchResults.innerHTML.includes('Сценарий изменился'));
catalog={blocks:[scenario]};await c.rdMatchPropose();let finish;c.api=()=>new Promise(resolve=>finish=resolve);
const acceptance=c.rdMatchApply();c.rdMatchInput('count','1');finish(catalog);await acceptance;
assert.equal(c.RD.picked.size,0,'late catalog acceptance overwrote an explicit proposal edit');
''')


def test_prepared_build_checked_again_on_every_current_target():
    run_js(r"""
c.t=k=>k;
const app={package:'example.dev',version:'102',serials:['a']};
c.rdMatchReset(nodes.rdScen,app);
let targets=['a'];c.rdTargets=()=>targets;
const rules=c.rdMatchAcceptedRequirements();
assert.equal(rules.apps[0].version_code,'102');
const sample=observation();
const detail=sample.requirements_check.checks[0];
Object.assign(detail,{id:'app:example.dev',expected:'102',observed:'102'});
const current={receivedAt:now,data:{requirements:rules,requirements_revision:revision,devices:{a:sample}}};
assert.equal(c.rdMatchAcceptedIssue(current),'');
c.rdMatchChanged('scenario');
targets=['a','b'];node('rdPrepNote');c.rdPreparedNote(targets);
assert.equal(nodes.rdPrepNote.textContent,'runflow.changed');
assert.equal(c.rdMatchAcceptedIssue(current),'runflow.version_unknown');
targets=['a'];detail.observed='103';detail.status='mismatch';
assert.equal(c.rdMatchAcceptedIssue(current),'runflow.version_mismatch');
detail.observed='102';detail.status='matched';now+=30001;
assert.equal(c.rdMatchAcceptedIssue(current),'runflow.version_unknown');
c.rdMatchReset(nodes.rdScen,{...app,version:null});
assert.equal(c.rdMatchAcceptedIssue(current),'runflow.version_missing');
c.rdMatchReset(nodes.rdScen);
assert.equal(c.rdMatchAcceptedRequirements(),null);
assert.equal(c.rdMatchAcceptedIssue(current),'');
""")
