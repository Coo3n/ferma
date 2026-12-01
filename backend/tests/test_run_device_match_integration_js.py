"""Real run dialog keeps accepted recipient/condition authority through readiness and handoff."""
from pathlib import Path
import subprocess
from _node import require_node

JS = Path(__file__).resolve().parents[2] / 'frontend/js'
PRELUDE = r'''
const fs=require('fs'),vm=require('vm'),assert=require('assert');
let now=Date.parse('2026-12-01T10:00:00Z'),visible=true,values={text:'true'},closed=0;
class Clock extends Date {static now(){return now;}}
const storage=new Map();let commandSeq=0,lock=Promise.resolve();
const locks={request:(key,fn)=>{const next=lock.then(fn);lock=next.catch(()=>{});return next}};
const nodes={},requests=[],tables=[];const node=id=>({id,value:'',checked:true,hidden:false,disabled:false,innerHTML:'',textContent:'',
 contains:()=>false,getAttribute:()=>null,setAttribute(){},removeAttribute(){},querySelectorAll:()=>[],focus(){this.focused=true}});
for(const id of ['mTitle','mBody','mActs','rdScen','rdPresets','rdParams','rdWho','rdGo','rdCheck','rdRepeat','rdTrial','rdTrialRow','rdTrialHint','rdFormError','rdReadiness','rdRecipientsToggle','rdMatchResults','rdMatchPropose','rd_text'])nodes[id]=node(id);
nodes.modal={classList:{contains:()=>visible}};
Object.defineProperty(nodes.mBody,'innerHTML',{set(html){this.html=html;nodes.rdScen=node('rdScen');nodes.rdReadiness=node('rdReadiness');nodes.rdRepeat=node('rdRepeat');nodes.rdRepeat.value='1';nodes.rd_text.value='true'},get(){return this.html}});
const revision='a'.repeat(64),devices=[{serial:'a',name:'Alpha',online:true,enabled:true,group:'North'},
 {serial:'b',name:'Beta',online:true,enabled:true,group:'North'}];
let measuredApi=33,missing=false;
const c={console,window:{},navigator:{locks},crypto:{randomUUID:()=>`match-${++commandSeq}`},Date:Clock,S:{view:'fleet',devices,hidden:new Set(),selected:new Set(),scenarios:[{key:'demo',name:'Demo',params:{text:{default:''}}},{key:'other',name:'Other',params:{}}]},FLEET:{},
 $:id=>nodes[id],document:{activeElement:null,querySelectorAll:()=>[]},PLATFORM_NAMES:{vk:'VK'},
 t:k=>k,esc:v=>String(v).replaceAll('<','&lt;').replaceAll('"','&quot;'),store:{get:(k,d)=>storage.has(k)?JSON.parse(storage.get(k)):d,set:(k,v)=>storage.set(k,JSON.stringify(v))},
 paramsRead:()=>({...values}),paramsFormHtml:()=>'',setHTML:(el,s)=>el.innerHTML=s,disableWithReason:(el,d)=>el.disabled=d,
 toast(){},modalSheet(){},openModal(){visible=true},closeModal(){visible=false;closed++},showRuns(){},setTimeout:()=>1,clearTimeout(){},declOfNum:(n,words)=>words[2],
 api:async url=>{requests.push({url});return {blocks:[{key:'demo',bundle_revision:revision,accounts_complete:true,needs_accounts:[],error:''}]};},
 post:async(url,data)=>{requests.push({url,data:JSON.parse(JSON.stringify(data))});
  if(url==='/api/run/preflight')return {counts:{ready:data.serials.length},devices:Object.fromEntries(data.serials.map(serial=>[serial,{status:devices.find(d=>d.serial===serial)?.online?'ready':'offline'}]))};
  if(url==='/api/devices/readiness')return response(data);
  if(url==='/api/run')return {ok:true,command_id:data.command_id,batch:'batch',jobs:[{id:'job',batch:'batch'}]};
  throw Error('Forbidden '+url);
 }};
function response(data){return {requirements:data.requirements||null,requirements_revision:data.requirements?revision:null,
 devices:Object.fromEntries(data.serials.map(serial=>{
  if(missing && serial==='b')return [serial,{status:'error',error:{message:'unavailable'}}];
  const stamp=new Date(now).toISOString(),sdk=serial==='b'?measuredApi:33,rules=data.requirements;
  const checks=rules?.min_api?[{id:'min_api',expected:rules.min_api,observed:sdk,status:sdk>=rules.min_api?'matched':'mismatch',observed_at:stamp}]:[];
  return [serial,{status:'measured',checked_at:stamp,age_ms:0,report:{checked_at:stamp,status:'complete',os:{sdk},signals:[]},
    requirements_check:{status:!rules?'not_configured':checks.some(row=>row.status==='mismatch')?'mismatch':'matched',requirements_revision:rules?revision:null,checks}}];
 }))};}
vm.createContext(c);for(const file of ['rundialog','task-package-draft','task-package','run-device-match','run-device-match-ui'])vm.runInContext(fs.readFileSync(process.argv[1]+'/'+file+'.js','utf8'),c);
c.tpOpen=(key,options)=>tables.push({key,options});const rd=c.window.RD;
function open(){c.openRunDialog({scenario:'demo',serials:['a','b']});nodes.rdTrialRow.hidden=true;nodes.rdRepeat.value='1';}
async function propose(min=''){open();c.rdMatchInput('count','2');if(min)c.rdMatchInput('min_api',min);await c.rdMatchPropose();await c.rdMatchApply();}
async function ready(){await c.rdPreflight();await c.rdCheckReadiness();}
'''


def run_js(body):
    result = subprocess.run([require_node(), '-e', PRELUDE + '\n(async()=>{' + body + '\nconsole.log("DONE")})().catch(error=>{console.error(error);process.exitCode=1});', str(JS)], capture_output=True, text=True, timeout=15)
    assert result.returncode == 0, result.stderr
    assert 'DONE' in result.stdout


def test_accepted_exact_members_cannot_be_silently_skipped_or_replaced():
    run_js(r'''
await propose();assert.ok(c.rdMatchAccepted(),'openRunDialog did not initialize proposal owner');await ready();
devices[1].online=false;devices.push({serial:'better',online:true,enabled:true,group:'North'});await ready();
assert.deepEqual(requests.filter(r=>r.url==='/api/run/preflight').at(-1).data.serials,['a','b']);
assert.deepEqual(Array.from(rd.picked),['a','b']);assert.equal(nodes.rdGo.disabled,true);
nodes.rdGo.disabled=false;nodes.rdReadiness._readiness.acknowledged=true;await c.rdGo();
assert.equal(requests.filter(r=>r.url==='/api/run').length,0,'accepted recipient disappeared from run silently');
assert.ok(nodes.rdFormError.textContent.includes('состав') || nodes.rdReadiness.innerHTML.includes('состав'));
c.rdPick('b');assert.equal(c.rdMatchAccepted(),null);await ready();await c.rdGo();
assert.deepEqual(requests.filter(r=>r.url==='/api/run').at(-1).data.serials,['a'],'explicit manual membership may release exact guard');
assert.equal(closed,1,'accepted command must complete the run dialog');
''')


def test_conditions_survive_parameter_repeat_trial_edits_and_cannot_be_acknowledged_away():
    run_js(r'''
await propose('31');assert.equal(c.rdMatchAcceptedRequirements().min_api,31);await ready();
assert.equal(requests.filter(r=>r.url==='/api/devices/readiness').at(-1).data.requirements.min_api,31);
const oldKey=c.rdReadinessScope().key;values.text='changed';nodes.rdRepeat.value='2';c.rdReadinessChanged();
assert.equal(c.rdMatchAcceptedRequirements().min_api,31,'parameter edit removed explicit conditions');assert.notEqual(c.rdReadinessScope().key,oldKey);
measuredApi=29;await c.rdCheckReadiness();assert.equal(nodes.rdGo.disabled,true);
assert.equal(requests.filter(r=>r.url==='/api/devices/readiness').at(-1).data.requirements.min_api,31);
assert.ok(nodes.rdReadiness._readiness.raw.requirements,'readiness lost its response/condition relation');
nodes.rdGo.disabled=false;c.rdReadinessAcknowledge(true);nodes.rdGo.disabled=false;await c.rdGo();
assert.equal(requests.filter(r=>r.url==='/api/run').length,0,'ack bypassed mismatch gate');
missing=true;await c.rdCheckReadiness(true);c.rdReadinessAcknowledge(true);nodes.rdGo.disabled=false;await c.rdGo();
assert.equal(requests.filter(r=>r.url==='/api/run').length,0,'ack bypassed unknown condition gate');
missing=false;measuredApi=33;await c.rdCheckReadiness(true);await c.rdGo();
const submitted=requests.filter(r=>r.url==='/api/run').at(-1).data;assert.deepEqual(submitted.serials,['a','b']);
assert.ok(!('requirements' in submitted),'ordinary backend has no atomic requirement enforcement contract');
assert.equal(closed,1,'accepted command must complete the run dialog');
''')


def test_exact_table_handoff_keeps_conditions_without_transferring_readiness_authority():
    run_js(r'''
await propose('31');devices[1].online=false;nodes.rdRepeat.value='2';c.rdOpenTable();
const handoff=tables[0].options.handoff;assert.deepEqual(Array.from(handoff.serials),['a','b']);assert.equal(handoff.requirements.min_api,31);
assert.equal(handoff.values.text,'true');assert.equal(handoff.repeat,2);
const prepared=c.tpDraftPrepare(null,'demo',{handoff,fresh:true},null);
assert.deepEqual(Array.from(prepared.grid.rows,row=>row.serial),['a','a','b','b']);assert.equal(prepared.requirements.min_api,'31');
handoff.requirements.min_api=1;assert.equal(prepared.requirements.min_api,'31');assert.ok(!prepared.readiness && !prepared.preview);
''')


def test_manual_changes_reset_provenance_but_disclosure_and_poll_do_not():
    run_js(r'''
await propose('31');c.rdToggleRecipients();assert.ok(nodes.rdWho.innerHTML.includes('rdMatchDisclosure'));
assert.equal(c.rdMatchAcceptedRequirements().min_api,31);c.rdRenderWho();assert.equal(c.rdMatchAcceptedRequirements().min_api,31);
c.rdPick('a');assert.equal(c.rdMatchAcceptedRequirements(),null);
await propose('31');nodes.rdScen.value='other';c.rdScenarioChanged();assert.equal(c.rdMatchAccepted(),null);
open();assert.equal(c.rdMatchAccepted(),null);c.rdToggleRecipients();assert.ok(nodes.rdWho.innerHTML.includes('Условия приложения'));
''')
