"""An open package observes clean progress without dispatching or retrying work."""
from pathlib import Path
import subprocess
from _node import require_node


def test_automatic_package_observation_is_bounded_and_scope_safe():
    source = Path(__file__).resolve().parents[2] / 'frontend/js/task-package.js'
    script = r'''
const fs=require('fs'),vm=require('vm'),assert=require('assert');
const nodes={mTitle:{},mBody:{},mActs:{},modal:{classList:{contains:()=>open}}};
let open=true,now=100000,tick=0;const timers=new Map(),events={},windowEvents={},observers=[],requests=[],pending=[];
const document={hidden:false,addEventListener:(k,v)=>events[k]=v,removeEventListener:(k,v)=>{if(events[k]===v)delete events[k]}};
class Observer{constructor(cb){this.cb=cb;observers.push(this)}observe(){}disconnect(){this.off=true}}
class Clock extends Date{static now(){return now}}
const c={window:{addEventListener:(k,v)=>windowEvents[k]=v,removeEventListener:(k,v)=>{if(windowEvents[k]===v)delete windowEvents[k]}},document,MutationObserver:Observer,Date:Clock,
 setTimeout:(fn,delay)=>{timers.set(++tick,{fn,delay});return tick},clearTimeout:id=>timers.delete(id),console,
 S:{view:'work',scenarios:[{key:'demo',params:{}}],devices:[]},$:id=>nodes[id],esc:String,modalSheet(){},openModal(){open=true},
 sessionStorage:{getItem:()=>null},api:url=>{if(url==='/api/task-assets')return Promise.resolve([]);requests.push({url});return new Promise((resolve,reject)=>pending.push({resolve,reject}))},
 post:(url,data)=>{requests.push({url,data});return new Promise((resolve,reject)=>pending.push({resolve,reject}))}};
vm.createContext(c);vm.runInContext(fs.readFileSync(process.argv[1],'utf8'),c);
function pkg(status='running',id='a'){return {package_id:id.repeat(32),manifest_revision:'r',requirements_revision:'rules1',scenario:'demo',rollout_mode:'waves',wave_size:5,next_wave_index:1,next_wave_count:1,next_wave_row_ids:['2'],can_start:status==='passed',can_retry:false,snapshot_available:true,rows:[{row_id:'1',serial:'A',status,attempts:[{clean_trial:status==='passed'}]},{row_id:'2',serial:'B',status:'pending',attempts:[]}]}}
async function flush(){for(let i=0;i<8;i++)await Promise.resolve()}
async function advance(){assert.equal(timers.size,1,'expected one scheduler');const [id,t]=timers.entries().next().value;timers.delete(id);now+=t.delay;t.fn();await flush()}
async function show(data=pkg()){nodes.tpRoot={};c.tpOpen('demo');await flush();const state=c.window.TP;c.tpHydratePackage(state,data);c.tpRender();await flush();return state}
function measured(){return {devices:{B:{status:'measured',age_ms:0,checked_at:new Date(now).toISOString(),report:{},history:{saved:true}}}}}
(async()=>{
 let state=await show();assert.equal(timers.size,1,'active package did not start observation');
 c.tpRender();c.tpRender();assert.equal(timers.size,1,'render created competing owners');
 assert.ok(!nodes.mActs.innerHTML.includes('tpRefresh()'),'ordinary refresh button remains');
 await advance();assert.ok(requests.at(-1).url.endsWith('a'.repeat(32)));assert.equal(timers.size,0,'overlapping status requests');
 pending.shift().resolve(pkg('passed'));await flush();await advance();
 assert.equal(requests.at(-1).url,'/api/devices/readiness');assert.deepEqual(Array.from(requests.at(-1).data.serials),['B']);assert.equal(requests.at(-1).data.force,false);
 pending.shift().resolve(measured());await flush();assert.ok(nodes.mActs.innerHTML.includes('Запустить следующую волну'));
 assert.ok(!nodes.tpRoot.innerHTML.includes('Проверить заново'),'healthy result has redundant check button');
 c.tpRender();assert.equal(timers.size,0,'same scope scheduled readiness twice');
 state.package.requirements_revision='rules2';c.tpRender();assert.equal(timers.size,1,'requirements revision reused readiness');
 await advance();pending.shift().reject(Error('diagnostic offline'));await flush();assert.equal(timers.size,0,'readiness error auto retries');
 assert.ok(nodes.tpRoot.innerHTML.includes('diagnostic offline'));
 const degraded=pkg('passed');degraded.snapshot_available=false;state=await show(degraded);assert.equal(timers.size,0,'degraded package prepared');
 state=await show(pkg('held'));await advance();assert.ok(requests.at(-1).url.endsWith('a'.repeat(32)),'held state triggered readiness');pending.shift().resolve(pkg('passed'));await flush();await advance();assert.equal(requests.at(-1).url,'/api/devices/readiness','resolved clean hold did not prepare next wave');pending.shift().resolve(measured());await flush();assert.equal(timers.size,0);
 for(const status of ['failed','unknown','needs_review']){state=await show(pkg(status));assert.equal(timers.size,0,'unsafe result started automation: '+status)}
 state=await show();await advance();pending.shift().reject(Error('network down'));await flush();
 assert.equal(timers.size,0,'network error retries forever');assert.ok(nodes.mActs.innerHTML.includes('tpRefresh()'),'error has no contextual retry');
 const refresh=c.tpRefresh();pending.shift().resolve(pkg());await refresh;assert.equal(timers.size,1,'explicit retry did not resume');
 document.hidden=true;events.visibilitychange();assert.equal(timers.size,0,'hidden document still polls');
 document.hidden=false;events.visibilitychange();await flush();assert.equal(timers.size,1,'visible document did not resume');
 await advance();const old=pending.shift();open=false;observers.filter(o=>!o.off).forEach(o=>o.cb());old.resolve(pkg('passed'));await flush();
 assert.equal(state.package.can_start,false,'late response replaced closed package');assert.equal(timers.size,0);
 state=await show(pkg('passed'));await advance();const oldCheck=pending.shift();
 const newer=await show(pkg('unknown','b'));oldCheck.resolve(measured());await flush();assert.equal(newer.readiness,null,'late readiness applied to replacement');assert.equal(timers.size,0);
 state=await show();await advance();const inflight=pending.shift();document.hidden=true;events.visibilitychange();document.hidden=false;events.visibilitychange();assert.equal(timers.size,0,'overlapping request on visibility resume');inflight.resolve(pkg('passed'));await flush();assert.equal(state.package.can_start,false,'hidden-generation response applied');assert.equal(timers.size,1);
 state=await show();windowEvents.hashchange();assert.equal(timers.size,0,'navigation kept observer alive');
 state=await show();now+=20*60*1000;await advance();assert.equal(timers.size,0,'observation not time bounded');assert.ok(nodes.mActs.innerHTML.includes('tpRefresh()'));
 assert.ok(requests.every(r=>!r.url.endsWith('/start')&&!r.url.endsWith('/retry-failed')&&r.url!=='/api/task-packages'),'automation dispatched work');
 console.log('DONE');
})().catch(e=>{console.error(e);process.exitCode=1});
'''
    result = subprocess.run([require_node(), '-e', script, str(source)], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    assert 'DONE' in result.stdout


def test_background_package_updates_keep_the_current_reading_position():
    """Removing async view preservation must lose focus/open history/scroll here."""
    source = Path(__file__).resolve().parents[2] / 'frontend/js/task-package.js'
    script = r'''
const fs=require('fs'),vm=require('vm'),assert=require('assert');
// Small DOM double: replacing innerHTML detaches focused descendants, as a
// browser does. Network/time are controlled; the real package renderer runs.
let document;
class Node {
 constructor(tag,attrs={},parent=null){this.tagName=tag.toUpperCase();this.attrs=attrs;this.parentElement=parent;this.children=[];this.scrollTop=0;this.scrollLeft=0;this.open='open' in attrs;}
 get id(){return this.attrs.id || ''} get className(){return this.attrs.class || ''}
 get disabled(){return 'disabled' in this.attrs} get isConnected(){return document.body.contains(this)}
 get classList(){return {contains:name=>this.className.split(' ').includes(name)}}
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
const pending=[];let tick=0;
const c={window:{addEventListener(){},removeEventListener(){}},document,$,esc:String,console,
 S:{view:'work',scenarios:[{key:'demo',params:{}}],devices:[]},modalSheet(){},openModal(){},
 setTimeout:()=>++tick,clearTimeout(){},sessionStorage:{getItem:()=>null},
 api:url=>url==='/api/task-assets'?Promise.resolve([]):new Promise(resolve=>pending.push(resolve)),
 post:()=>new Promise(resolve=>pending.push(resolve))};
vm.createContext(c);vm.runInContext(fs.readFileSync(process.argv[1],'utf8'),c);
function pkg(status='running') {return {package_id:'a'.repeat(32),manifest_revision:'r',scenario:'demo',rollout_mode:'waves',next_wave_index:1,next_wave_count:1,next_wave_row_ids:['2'],can_start:status==='passed',can_retry:false,snapshot_available:true,
 rows:[{row_id:'1',line:2,serial:'A',job_id:'job-a',status,attempts:[{clean_trial:status==='passed'}]},{row_id:'2',line:3,serial:'B',status:'pending',attempts:[]}],
 readiness_history:['command-a','command-b'].map(command_id=>({command_id,mode:'accept',status:'recorded',row_ids:['1'],checked_serials:['A'],devices:{A:{status:'measured'}}}))}}
const flush=async()=>{for(let i=0;i<8;i++)await Promise.resolve()};
const job=()=> $('tpRoot').querySelectorAll('[data-job]').find(n=>n.getAttribute('data-job')==='job-a');
const detail=cls=>$('tpRoot').querySelector('.'+cls);
const command=id=>$('tpRoot').querySelectorAll('.tp-history-command').find(n=>n.getAttribute('data-tp-key')==='command:'+id);
(async()=>{
 c.tpOpen('demo');await flush();const state=c.window.TP;c.tpHydratePackage(state,pkg());c.tpRender();
 const first=c.tpAutoRefresh(state);
 // Capture at render time: user may move after the request begins.
 job().focus();detail('tp-readiness-history').open=true;detail('tp-history-command').open=true;detail('tp-history-device').open=true;
 $('mBody').scrollTop=470;$('tpRoot').querySelector('.tp-table').scrollLeft=31;
 const updated=pkg('passed');updated.rows.reverse();updated.readiness_history.reverse();pending.shift()(updated);await first;
 assert.equal(document.activeElement,job(),'polling removed the current row action focus');
 assert.equal(detail('tp-readiness-history').open,true,'polling collapsed history');
 assert.equal(command('command-a').open,true,'polling collapsed the open command after reorder');
 assert.equal(command('command-a').querySelector('.tp-history-device').open,true);
 assert.equal(command('command-b').open,false,'open state migrated to another command');
 assert.equal($('mBody').scrollTop,470);assert.equal($('tpRoot').querySelector('.tp-table').scrollLeft,31);
 $('tpFilter-attention').focus();
 const readiness=c.tpCheckReadiness('start',false,true);
 assert.equal(document.activeElement,$('tpFilter-attention'),'automatic readiness loading lost focus');
 assert.equal(command('command-a').querySelector('.tp-history-device').open,true);
 pending.shift()({devices:{B:{status:'measured',age_ms:0,report:{}}}});await readiness;
 assert.equal(document.activeElement,$('tpFilter-attention'),'automatic readiness completion lost focus');
 assert.equal(command('command-a').open,true);
 const stop=()=>$('mActs').querySelectorAll('button').find(n=>n.getAttribute('onclick')==="tpCommand('cancel')");
 stop().focus();const actions=c.tpAutoRefresh(state);pending.shift()(pkg('passed'));await actions;
 assert.equal(document.activeElement,stop(),'polling removed the stop action focus');
 const next=c.tpAutoRefresh(state);$('outside').focus();pending.shift()(pkg('held'));await next;
 assert.equal(document.activeElement,$('outside'),'background completion stole focus from another control');
 const late=c.tpAutoRefresh(state);c.tpOpen('demo');$('outside').focus();const replacement=$('tpRoot');pending.shift()(pkg('passed'));await late;
 assert.equal($('tpRoot'),replacement);assert.equal(document.activeElement,$('outside'),'late response restored old focus into a new dialog');
 console.log('DONE');
})().catch(e=>{console.error(e);process.exitCode=1});
'''
    result = subprocess.run([require_node(), '-e', script, str(source)], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    assert 'DONE' in result.stdout
