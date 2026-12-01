"""Workflow recovery is separate from the live recorder; source is never target."""
import subprocess
from pathlib import Path
from _node import require_node

JS = Path(__file__).resolve().parents[2] / 'frontend/js/show-once.js'


def test_recorded_source_recovery_and_single_submit():
    script = r"""
const fs=require('fs'),vm=require('vm'),assert=require('assert');
const saved=new Map(), editor=[{recordedSerial:'source',kind:'key'}];
const draft={id:'d',revision:1,source_serial:'source',target_serial:'target',name:'N',recipe:{steps:[]},expected:{text:'Saved',package:'com.example.app'},proof:{state:'draft'}};
let puts=0,runs=0,release;
const c={REC:{steps:editor},S:{devices:[],hidden:new Set()},window:{},
 localStorage:{getItem:k=>saved.get(k),setItem:(k,v)=>saved.set(k,v)},$:()=>null,
 toast:()=>{},clearTimeout:()=>{},setTimeout:()=>0,openModal:()=>{},
 api:async (url,opts)=>{if(opts){puts++;await new Promise(r=>release=r)}return structuredClone(draft)},
 post:async()=>{runs++;return {...structuredClone(draft),proof:{state:'running'}}}};
vm.createContext(c);vm.runInContext(fs.readFileSync(process.argv[1],'utf8')+`
this.f={SO,showOnceSource,showOnceOpen,showOnceRun,showOnceInput,showOnceRemember};showOnceRender=()=>{};`,c);
const f=c.f;
(async()=>{
 assert.equal(f.showOnceSource([{recordedSerial:'a'},{recordedSerial:'a'}]),'a');
 assert.equal(f.showOnceSource([{recordedSerial:'a'},{recordedSerial:'b'}]),'');
 assert.equal(f.showOnceSource([{recordedSerial:'a'},{adopted:true}]),'');
 assert.equal(f.showOnceSource([{}]),'');
 f.SO.draft=structuredClone(draft);f.showOnceInput('text','Local value');
 await f.showOnceOpen(true);
 assert.equal(f.SO.draft.expected.text,'Local value','reopen lost unsent field');
 assert.strictEqual(c.REC.steps,editor,'recovery replaced current recording');
 const first=f.showOnceRun();await f.showOnceRun();assert.equal(puts,1,'double submit');release();await first;
 assert.equal(runs,1);
})().catch(e=>{console.error(e);process.exit(1)});
"""
    result = subprocess.run([require_node(), '-e', script, str(JS)], text=True, capture_output=True)
    assert result.returncode == 0, result.stderr


def test_poll_does_not_replace_a_newer_draft():
    script = r"""
const fs=require('fs'),vm=require('vm'),assert=require('assert');
let tick,resolve,writes=0;
const c={clearTimeout:()=>{},setTimeout:f=>{tick=f;return 1},$:()=>null,
 api:()=>new Promise(r=>resolve=r),localStorage:{setItem:()=>writes++}};
vm.createContext(c);vm.runInContext(fs.readFileSync(process.argv[1],'utf8'),c);
(async()=>{
 vm.runInContext("SO.draft={id:'old',proof:{state:'running'}};showOncePoll()",c);
 const request=tick();
 vm.runInContext("SO.draft={id:'new',proof:{state:'draft'}}",c);
 resolve({id:'old',proof:{state:'verified',verified:true}});await request;
 assert.equal(vm.runInContext('SO.draft.id',c),'new','late poll replaced new draft');
 assert.equal(writes,0,'late poll replaced local recovery');
})().catch(e=>{console.error(e);process.exit(1)});
"""
    result = subprocess.run([require_node(), '-e', script, str(JS)], text=True, capture_output=True)
    assert result.returncode == 0, result.stderr


def test_unknown_submit_recovers_status_and_cannot_repeat_run():
    script = r"""
const fs=require('fs'),vm=require('vm'),assert=require('assert');
const draft={id:'d',revision:1,source_serial:'a',target_serial:'b',name:'N',recipe:{steps:[]},expected:{text:'Saved',package:'app'},proof:{state:'draft'}};
let runs=0;
const nodes={mTitle:{},mBody:{},mActs:{},showOnce:{}};
const c={window:{},S:{devices:[]},esc:s=>String(s),t:k=>k,$:id=>nodes[id],toast:()=>{},
 localStorage:{setItem:()=>{}},clearTimeout:()=>{},setTimeout:()=>0,
 api:async(url,options)=>options?structuredClone(draft):{...structuredClone(draft),proof:{state:'unknown',message:'Unknown'}},
 post:async()=>{runs++;throw Error('Network error')}};
vm.createContext(c);vm.runInContext(fs.readFileSync(process.argv[1],'utf8'),c);c.draft=draft;
(async()=>{
 vm.runInContext('SO.draft=draft',c);await c.showOnceRun();
 assert.equal(vm.runInContext('SO.draft.proof.state',c),'unknown','submit error must refresh authoritative status');
 assert(!nodes.mBody.innerHTML.includes('<form'),'unknown execution must not invite editing');
 assert(nodes.mActs.innerHTML.includes('showOnceOpen(true)'),'unknown outcome has status recovery');
 await c.showOnceRun();assert.equal(runs,1,'unknown outcome cannot submit again');
})().catch(e=>{console.error(e);process.exit(1)});
"""
    result = subprocess.run([require_node(), '-e', script, str(JS)], text=True, capture_output=True)
    assert result.returncode == 0, result.stderr


def test_late_open_does_not_reopen_closed_modal():
    script = r"""
const fs=require('fs'),vm=require('vm'),assert=require('assert');
let shown=true,release,opened=0;
const nodes={modal:{classList:{contains:()=>shown}},mBody:{firstElementChild:{}}};
const c={REC:{steps:[]},$:id=>nodes[id],localStorage:{getItem:()=>'{"id":"d"}',setItem:()=>{}},
 clearTimeout:()=>{},setTimeout:()=>0,openModal:()=>opened++,api:()=>new Promise(r=>release=r)};
vm.createContext(c);vm.runInContext(fs.readFileSync(process.argv[1],'utf8')+';showOnceRender=()=>{}',c);
(async()=>{
 const pending=c.showOnceOpen(true);shown=false;
 release({id:'d',proof:{state:'draft'}});await pending;
 assert.equal(opened,0,'late response reopened closed modal');
})().catch(e=>{console.error(e);process.exit(1)});
"""
    result = subprocess.run([require_node(), '-e', script, str(JS)], text=True, capture_output=True)
    assert result.returncode == 0, result.stderr


def test_missing_second_phone_has_one_refresh_action_and_keeps_proof_locks():
    script = r"""
const fs=require('fs'),vm=require('vm'),assert=require('assert');
const nodes={mTitle:{},mBody:{},mActs:{}};
const draft={id:'d',source_serial:'source',target_serial:'offline',name:'N',recipe:{steps:[]},
 expected:{text:'Saved',package:'com.example.app'},proof:{state:'draft'}};
const c={S:{devices:[{serial:'source',online:true},{serial:'hidden',online:true},{serial:'offline',online:false}],hidden:new Set(['hidden'])},
 esc:s=>String(s),t:k=>k,$:id=>nodes[id],draft,
 pollDevices:async()=>{c.S.devices.push({serial:'target',online:true})}};
vm.createContext(c);vm.runInContext(fs.readFileSync(process.argv[1],'utf8'),c);
(async()=>{
 vm.runInContext('SO.draft=draft;showOnceRender()',c);
 assert(nodes.mActs.innerHTML.includes('showOnceRefreshPhones()'),'no usable second phone must offer refresh');
 assert(!nodes.mActs.innerHTML.includes('type="submit"'),'offline saved selection cannot invite launch');
 assert(!nodes.mBody.innerHTML.includes('onclick="showOnceRefreshPhones()"'),'refresh must have one owner');
 assert(nodes.mBody.innerHTML.includes('Черновик сохранён'),'preserve recovery reassurance');
 assert(!nodes.mBody.innerHTML.includes('value="source"')&&!nodes.mBody.innerHTML.includes('value="hidden"'),'excluded phones cannot become options');
 for(const [state,action] of [['unknown','showOnceOpen(true)'],['running','Проверка идёт'],['verified','showOnceFinish()']]) {
  c.draft.proof={state,verified:state==='verified'};c.showOnceRender();
  assert(nodes.mActs.innerHTML.includes(action),'proof state retains its action: '+state);
  assert(!nodes.mActs.innerHTML.includes('showOnceRefreshPhones()'),'missing phones cannot unlock proof: '+state);
  assert(!nodes.mBody.innerHTML.includes('<form'),'locked proof stays read-only');
 }
 c.draft.proof={state:'draft'};
 await c.showOnceRefreshPhones();
 assert(nodes.mActs.innerHTML.includes('type="submit"'),'available second phone restores explicit launch');
 assert(nodes.mBody.innerHTML.includes('value="target"'),'refreshed phone is selectable');
 assert.equal(c.draft.target_serial,'offline','refresh cannot silently choose another phone');
 assert(nodes.mBody.innerHTML.includes('Проверка экрана не подтверждает операцию на сервере приложения.'));
})().catch(e=>{console.error(e);process.exit(1)});
"""
    result = subprocess.run([require_node(), '-e', script, str(JS)], text=True, capture_output=True)
    assert result.returncode == 0, result.stderr
