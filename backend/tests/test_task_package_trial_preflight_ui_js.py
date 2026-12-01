"""Explicit preview prepares a trial without ever dispatching it."""
from pathlib import Path
import subprocess
from _node import require_node

SOURCE = Path(__file__).resolve().parents[2] / 'frontend/js/task-package.js'

# Real render replaces focused DOM descendants. Only network, clock and DOM
# platform boundaries are faked; preview, draft, readiness and command code run.
HARNESS = r'''

const fs=require('fs'),vm=require('vm'),assert=require('assert');
// Small DOM double: replacing innerHTML detaches focused descendants, as a
// browser does. Network/time are controlled; the real package renderer runs.
let document;
class Node {
 constructor(tag,attrs={},parent=null){this.tagName=tag.toUpperCase();this.attrs=attrs;this.parentElement=parent;this.children=[];this.scrollTop=0;this.scrollLeft=0;this.open='open' in attrs;}
 get id(){return this.attrs.id || ''} get className(){return this.attrs.class || ''}
 get disabled(){return 'disabled' in this.attrs} set disabled(value){if(value)this.attrs.disabled='';else delete this.attrs.disabled} get isConnected(){return document.body.contains(this)}
 get classList(){return {contains:name=>this.className.split(' ').includes(name),add:name=>this.attrs.class=this.className+' '+name}}
 getAttribute(name){return this.attrs[name] ?? null}
 matches(selector){return selector.split(',').some(s=>{s=s.trim();return s[0]==='.'?this.className.split(' ').includes(s.slice(1)):s[0]==='['?this.getAttribute(s.slice(1,-1))!==null:this.tagName.toLowerCase()===s;})}
 contains(node){for(;node;node=node.parentElement)if(node===this)return true;return false}
 closest(selector){for(let node=this;node;node=node.parentElement)if(node.matches(selector))return node;return null}
 querySelectorAll(selector){return this.children.flatMap(n=>[...(n.matches(selector)?[n]:[]),...n.querySelectorAll(selector)])}
 querySelector(selector){return this.querySelectorAll(selector)[0] || null}
 focus(){if(this.isConnected && !this.disabled)document.activeElement=this}
 set innerHTML(html){
  if(this.contains(document.activeElement))document.activeElement=document.body;
  for(const node of this.children)node.parentElement=null;
  this.children=[];this.html=html;const stack=[this];
  for(const token of html.matchAll(/<\/?([a-z][\w-]*)([^>]*)>/gi)){
   const tag=token[1].toLowerCase();
   if(token[0][1]==='/'){while(stack.length>1){if(stack.pop().tagName.toLowerCase()===tag)break;}continue;}
   const attrs={};for(const a of token[2].matchAll(/([\w:-]+)(?:="([^"]*)"|'([^']*)'|=([^\s>]+))?/g))attrs[a[1]]=a[2] ?? a[3] ?? a[4] ?? '';
   const parent=stack.at(-1),node=new Node(tag,attrs,parent);parent.children.push(node);
   if(!['input','img','br','hr','use'].includes(tag))stack.push(node);
  }
 }
 get innerHTML(){return this.html || ''}
}
const body=new Node('body');document={body,activeElement:body,hidden:false,addEventListener(){},removeEventListener(){}};
body.innerHTML='<div id="modal" class="on"><div id="mTitle"></div><div id="mBody"></div><div id="mActs"></div></div><button id="outside"></button>';
const $=id=>body.querySelectorAll('[id]').find(n=>n.id===id);

const calls=[],pending=[],storage=new Map();let now=Date.now(),uuid=0;
class Clock extends Date{static now(){return now}}
const c={window:{addEventListener(){},removeEventListener(){}},document,$,esc:String,console,Date:Clock,
 S:{view:'work',scenarios:[{key:'demo',name:'Demo',params:{message:{type:'string'}}}],devices:[{serial:'UNRELATED'}]},modalSheet(){},openModal(){},declOfNum:()=> 'задания',
 sessionStorage:{getItem:k=>storage.get(k)||null,setItem:(k,v)=>storage.set(k,v),removeItem:k=>storage.delete(k)},crypto:{randomUUID:()=>String(++uuid)},
 api:async url=>url==='/api/task-assets'?[]:{package_id:'a'.repeat(32),manifest_revision:'r',scenario:'demo',rows:[]},
 post:(url,data)=>{calls.push({url,data:JSON.parse(JSON.stringify(data))});return new Promise((resolve,reject)=>pending.push({url,resolve,reject}))}};
vm.createContext(c);vm.runInContext(fs.readFileSync(process.argv[1],'utf8'),c);
vm.runInContext(fs.readFileSync(require('path').join(require('path').dirname(process.argv[1]),'task-package-draft.js'),'utf8'),c);
const flush=async()=>{for(let i=0;i<12;i++)await Promise.resolve()};
async function open(options={}){c.tpOpen('demo',{fresh:true,...options});await flush();const state=c.window.TP;if(!state.grid){c.tpChange('csv','serial,message\nA,hello\nA,again\nB,world');state.mapping={serial:'serial',message:'param:message'};}return state}
function preview(valid=true){return {preview_id:'p',preview_revision:'v',valid,headers:['serial','message'],errors:valid?[]:['bad CSV'],rows:[{row_id:'1',line:2,serial:'A',params_preview:{}},{row_id:'2',line:3,serial:'A',params_preview:{}},{row_id:'3',line:4,serial:'B',params_preview:{}}]}}
function measured(status='measured'){return {status,age_ms:0,checked_at:new Date(now).toISOString(),report:{os:{sdk:34},play_integrity:{status:'unknown'}},history:{saved:true}}}
function readiness(){return {receipt_id:'receipt',receipt_saved:true,devices:{A:measured(),B:measured('partial')}}}
function plan(policy='representative'){return {wave_selection:policy,trial_row_id:'1',first_wave_row_ids:['2','3'],known_total:1,known_selected:1,unknown_rows:1,observed_at:now/1000,plan_revision:'plan1',warnings:[]}}
function take(url){const index=pending.findIndex(p=>p.url===url);assert.ok(index>=0,'missing request '+url);return pending.splice(index,1)[0]}
function readCount(){return calls.filter(r=>r.url==='/api/devices/readiness').length}
function onlyReads(){assert.ok(calls.every(r=>['/api/task-packages/preview','/api/task-packages/plan','/api/devices/readiness'].includes(r.url)),'preflight dispatched work');assert.equal(storage.size,0,'read-only transition persisted a command')}

'''


def run_js(script):
    result = subprocess.run([require_node(), '-e', HARNESS + '\n(async()=>{\n' + script + "\nconsole.log('DONE');})().catch(e=>{console.error(e);process.exitCode=1});", str(SOURCE)], capture_output=True, text=True, timeout=15)
    assert result.returncode == 0, result.stderr
    assert 'DONE' in result.stdout, 'script exited before async assertions completed'


def test_preview_checks_all_phones_once_and_next_click_launches():
    # Removing the preview continuation loses readiness and one-click launch.
    run_js(r'''
let state=await open();state.requirements.min_api='33';
$('mBody').scrollTop=420;const request=c.tpPreview();await c.tpPreview();
assert.equal(calls.length,1,'in-flight preview duplicated');take('/api/task-packages/preview').resolve(preview());await flush();
assert.equal(readCount(),1,'valid explicit preview must prepare readiness automatically');
assert.deepEqual(calls.at(-1).data,{serials:['A','B'],force:false,requirements:{schema:1,min_api:33,apps:[],emulator_policy:'unspecified'}});
assert.equal($('mBody').scrollTop,0);assert.equal(document.activeElement,$('tpPreview'),'loading stole preview focus');
await c.tpPrepareCommand('accept');await c.tpPreview();c.tpRender();assert.equal(readCount(),1,'busy interaction duplicated probe');
$('tpPreview').focus();$('mBody').scrollTop=230;$('tpRoot').querySelector('.tp-table').scrollLeft=35;
take('/api/devices/readiness').resolve(readiness());await request;
assert.equal(state.busy,false);assert.equal(state.readiness.receipt_id,'receipt');
assert.equal(document.activeElement,$('tpPreview'));assert.equal($('mBody').scrollTop,230);assert.equal($('tpRoot').querySelector('.tp-table').scrollLeft,35);
assert.ok($('tpRoot').innerHTML.includes('Данные получены частично'));assert.ok($('tpRoot').innerHTML.includes('Play Integrity'));
assert.ok(!$('tpAccept').disabled);assert.ok($('mActs').innerHTML.includes('Запустить пробу'));
c.tpRender();c.tpRender();assert.equal(readCount(),1);onlyReads();
const launch=c.tpPrepareCommand('accept');assert.equal(calls.at(-1).url,'/api/task-packages');assert.equal(calls.at(-1).data.readiness_receipt_id,'receipt');
take('/api/task-packages').resolve({package_id:'a'.repeat(32)});await launch;
''')


def test_mapping_import_invalid_data_and_errors_have_no_hidden_retries():
    # Provisional mappings and failed reads must never spawn hidden probes.
    run_js(r'''
let state=await open();state.mapping={};
const imported=c.tpFile({name:'tasks.csv',size:20,text:async()=> 'serial,message\nA,hello'});await flush();
take('/api/task-packages/preview').resolve(preview());await flush();assert.equal(readCount(),0,'provisional mapping checked phones');
take('/api/task-packages/preview').resolve(preview());await flush();assert.equal(readCount(),1);
take('/api/devices/readiness').reject(Error('diagnostics unavailable'));await imported;
assert.equal(state.readiness.hasErrors,true);assert.ok($('tpRoot').innerHTML.includes('diagnostics unavailable'));assert.ok($('tpAccept').disabled);
c.tpRender();await flush();assert.equal(readCount(),1);onlyReads();
const retry=c.tpCheckReadiness('accept',true);assert.equal(calls.at(-1).data.force,true);take('/api/devices/readiness').resolve(readiness());await retry;
now+=30001;const expired=c.tpPrepareCommand('accept');assert.equal(readCount(),3);take('/api/devices/readiness').resolve(readiness());await expired;onlyReads();
state=await open();const before=calls.length;c.tpChange('csv','  ',false);await c.tpPreview();assert.equal(calls.length,before);
for(const mode of ['invalid','failed','mapping-failed']){
 state=await open();if(mode==='mapping-failed')state.mapping={};const p=c.tpPreview(),count=readCount();
 if(mode==='failed')take('/api/task-packages/preview').reject(Error('preview unavailable'));
 else {take('/api/task-packages/preview').resolve(preview(mode==='mapping-failed'));if(mode==='mapping-failed'){await flush();take('/api/task-packages/preview').reject(Error('mapping unavailable'));}}
 await p;assert.equal(readCount(),count,'invalid or failed preview checked phones');assert.equal(state.busy,false);
}
state=await open();state.requirements.min_api='invalid';const invalidRules=c.tpPreview();take('/api/task-packages/preview').resolve(preview());await invalidRules;assert.equal(readCount(),3);
state=await open();const count=calls.length;c.tpRender();c.tpChange('csv','serial\nOTHER',false);await flush();assert.equal(calls.length,count,'typing/render checked phones');onlyReads();
''')


def test_stale_preview_and_readiness_cannot_cross_owner_or_input_scope():
    # Ownership alone is insufficient if inputs change within an owner.
    run_js(r'''
const mutations=[s=>s.seq++,s=>s.scenario='other',s=>s.csv+='\nC,new',s=>s.mapping.message='',s=>s.assets.push({id:'asset',name:'f.mp4'}),s=>s.requirements.min_api='35',s=>s.rollout_mode='waves',s=>s.wave_selection='representative',s=>s.grid=c.tpDraftBuild({schema:c.S.scenarios[0].params,serials:['OTHER'],values:{}}),s=>c.S.scenarios[0].params.extra={type:'string'}];
for(const mutate of mutations){
 const state=await open(),p=c.tpPreview(),count=readCount(),seq=state.seq;mutate(state);take('/api/task-packages/preview').resolve(preview());await p;
 assert.equal(readCount(),count,'changed preview scope checked phones');if(state.seq===seq){assert.equal(state.busy,false,'stale preview left owner busy');assert.equal(state.preview,null);}delete c.S.scenarios[0].params.extra;
}
let state=await open(),p=c.tpPreview();const old=take('/api/task-packages/preview');state=await open();old.resolve(preview());await p;assert.equal(state.preview,null);
for(const mutate of mutations){
 state=await open();p=c.tpPreview();take('/api/task-packages/preview').resolve(preview());await flush();const late=take('/api/devices/readiness'),count=readCount(),seq=state.seq;mutate(state);late.resolve(readiness());await p;
 assert.ok(!state.readiness?.receipt_id,'changed scope adopted readiness');if(state.seq===seq){assert.equal(state.busy,false,'stale readiness left owner busy');assert.equal(state.preview,null);}assert.equal(readCount(),count,'changed scope silently rechecked');delete c.S.scenarios[0].params.extra;
}
state=await open();p=c.tpPreview();take('/api/task-packages/preview').resolve(preview());await flush();const late=take('/api/devices/readiness');state=await open();$('outside').focus();late.resolve(readiness());await p;
assert.equal(state.readiness,null);assert.equal(document.activeElement,$('outside'));onlyReads();
''')


def test_wave_plan_and_readiness_overlap_in_both_completion_orders():
    # Starting readiness before the plan silently skips plan loading (busy).
    run_js(r'''
for(const first of ['plan','readiness']){
 const state=await open();state.rollout_mode='waves';state.wave_selection='representative';const p=c.tpPreview();
 take('/api/task-packages/preview').resolve(preview());await flush();
 assert.ok(state.wavePlan?.loading,'wave plan was skipped by busy readiness');assert.ok(state.readiness?.loading);
 const wave=take('/api/task-packages/plan'),check=take('/api/devices/readiness');
 $('tpPreview').focus();$('mBody').scrollTop=180;
 if(first==='plan'){wave.resolve(plan());await flush();check.resolve(readiness());}else{check.resolve(readiness());await flush();assert.ok($('tpAccept').disabled,'representative plan still pending');$('tpRoot').querySelectorAll('input').find(n=>n.getAttribute('name')==='tpTrial' && n.getAttribute('value')==='2').focus();wave.resolve(plan());}
 await p;await flush();assert.ok(c.tpWavePlanFor(state));assert.ok(!$('tpAccept').disabled);assert.equal($('mBody').scrollTop,180);if(first==='readiness')assert.equal(document.activeElement.getAttribute('value'),'2','late plan stole the selected trial control focus');else assert.equal(document.activeElement,$('tpPreview'));
 const count=calls.length;c.tpRender();await flush();assert.equal(calls.length,count,'render reprobed plan or readiness');
}
onlyReads();
''')


def test_grid_preview_checks_exact_grid_serials_and_keeps_grid_focus():
    # Selection handoff uses table phones, never S.devices or stale CSV.
    run_js(r'''
const state=await open({handoff:{scenario:'demo',serials:['GRID-A','GRID-B'],schema:{message:{type:'string'}},repeat:1,values:{message:'hello'}}});
const p=c.tpPreview();const rows=preview();rows.rows=[{row_id:'1',line:2,serial:'GRID-A'},{row_id:'2',line:3,serial:'GRID-B'}];
take('/api/task-packages/preview').resolve(rows);await flush();assert.deepEqual(calls.at(-1).data.serials,['GRID-A','GRID-B']);
assert.equal(document.activeElement,$('tpDraftTable'));$('mBody').scrollTop=190;$('tpDraftTable').scrollLeft=39;
take('/api/devices/readiness').resolve({devices:{'GRID-A':measured(),'GRID-B':measured()}});await p;
assert.equal(document.activeElement,$('tpDraftTable'));assert.equal($('mBody').scrollTop,190);assert.equal($('tpDraftTable').scrollLeft,39);onlyReads();
''')


def test_failed_evidence_and_late_wave_results_remain_read_only():
    # Missing/offline data requires explicit consent; a late plan cannot replace
    # the operator's new trial plan or trigger another diagnostic request.
    run_js(r'''
for(const missing of [true,false]){
 const state=await open(),p=c.tpPreview();take('/api/task-packages/preview').resolve(preview());await flush();
 take('/api/devices/readiness').resolve({devices:{A:measured(),...(missing?{}:{B:{status:'offline',error:{message:'Offline phone'}}})}});await p;
 assert.equal(state.readiness.hasErrors,true);assert.ok($('tpAccept').disabled);const count=calls.length;
 await c.tpPrepareCommand('accept');c.tpRender();await flush();assert.equal(calls.length,count);assert.ok($('tpReadinessConsent'));
}
const state=await open();state.rollout_mode='waves';state.wave_selection='representative';const p=c.tpPreview();
take('/api/task-packages/preview').resolve(preview());await flush();const old=take('/api/task-packages/plan');
take('/api/devices/readiness').resolve(readiness());await p;const count=readCount();
c.tpTrial('2');assert.equal(calls.at(-1).data.trial_row_id,'2');old.resolve(plan());await flush();assert.equal(c.tpWavePlanFor(state),null);
take('/api/task-packages/plan').reject(Error('new plan failed'));await flush();assert.equal(c.tpWavePlanFor(state),null);assert.ok($('tpAccept').disabled);
c.tpRender();await flush();assert.equal(readCount(),count);assert.ok($('tpRoot').innerHTML.includes('new plan failed'));onlyReads();
''')


def test_hidden_completion_and_wave_only_schema_drift_remain_recoverable():
    # Preparation has no package visibility observer: rendering must finish even
    # when the response arrives hidden. Polling may also replace scenario schema.
    run_js(r'''
let state=await open();state.rollout_mode='waves';state.wave_selection='representative';let p=c.tpPreview();
take('/api/task-packages/preview').resolve(preview());await flush();document.hidden=true;
take('/api/devices/readiness').resolve(readiness());await p;take('/api/task-packages/plan').resolve(plan());await flush();
document.hidden=false;assert.equal(state.busy,false);assert.ok(!$('tpAccept').disabled,'hidden response left launch DOM disabled');assert.ok($('mActs').innerHTML.includes('Запустить пробу'));
state=await open();state.rollout_mode='waves';state.wave_selection='representative';p=c.tpPreview();
take('/api/task-packages/preview').resolve(preview());await flush();const late=take('/api/task-packages/plan');
take('/api/devices/readiness').resolve(readiness());await p;c.S.scenarios[0].params.extra={type:'string'};
late.resolve(plan());await flush();assert.equal(state.busy,false);assert.equal(state.wavePlan,null,'changed schema kept wave-plan loading');assert.equal(state.preview,null);assert.equal(state.readiness,null);assert.ok(!$('tpPreviewButton').disabled);onlyReads();
''')
