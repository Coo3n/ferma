"""Ordinary run readiness: bounded observations and explicit, scope-owned launches."""
from pathlib import Path
import subprocess

from _node import require_node

JS = Path(__file__).resolve().parents[2] / 'frontend/js'


def test_ordinary_readiness_scope_races_and_explicit_submission():
    script = r'''
const fs=require('fs'),vm=require('vm'),assert=require('assert');
let now=Date.parse('2026-12-01T10:00:00Z'),visible=true,values={text:'original'},groups=[];
class Clock extends Date {static now(){return now;}}
const nodes={},requests=[],pending=[],timers=new Map(),storage=new Map();let tid=0,accepted=0,closed=0,commandSeq=0;
const locks={request:async(key,fn)=>fn()};
function node(id){return {id,value:'',checked:true,hidden:false,disabled:false,dataset:{},textContent:'',
 innerHTML:'',contains:()=>false,querySelectorAll:()=>[],getAttribute:()=>null,setAttribute(){},removeAttribute(){},focus(){}};}
for(const id of ['mTitle','mBody','mActs','rdScen','rdPresets','rdParams','rdWho','rdGo','rdCheck','rdRepeat','rdTrial','rdTrialRow','rdTrialHint','rdFormError','rdReadiness','rdGroupStart'])nodes[id]=node(id);
Object.defineProperty(nodes.mBody,'innerHTML',{set(html){this.html=html;nodes.rdReadiness=node('rdReadiness');nodes.rdScen=node('rdScen');nodes.rdRepeat=node('rdRepeat');nodes.rdRepeat.value='1';},get(){return this.html;}});
nodes.modal={classList:{contains:()=>visible}};
const c={console,window:{},navigator:{locks},crypto:{randomUUID:()=>`ordinary-${++commandSeq}`},Date:Clock,CSS:{escape:String},S:{view:'fleet',scenarios:[{key:'demo',name:'Demo',params:{}},{key:'other',name:'Other',params:{}}],
 devices:[{serial:'a',name:'Телефон Альфа',online:true,group:'North'},{serial:'b',online:true,group:'South'},{serial:'c',online:true,group:'Other'}],hidden:new Set(),selected:new Set()},FLEET:{},
 $:id=>nodes[id],document:{activeElement:null,querySelectorAll:()=>groups,querySelector:()=>node('cell')},
 t:k=>k,esc:s=>String(s).replaceAll('<','&lt;').replaceAll('"','&quot;'),store:{get:(k,d)=>storage.has(k)?JSON.parse(storage.get(k)):d,set:(k,v)=>storage.set(k,JSON.stringify(v))},
 paramsRead:()=>({...values}),paramsFormHtml:()=>'',setHTML:(el,s)=>{if(el)el.innerHTML=s},setText:(el,s)=>el.textContent=s,
 disableWithReason:(el,d)=>el.disabled=d,toast(){},modalSheet(){},openModal(){visible=true},closeModal(){visible=false;closed++},showRuns(){},
 setTimeout:fn=>{timers.set(++tid,fn);return tid},clearTimeout:id=>timers.delete(id),
 post:(url,data)=>new Promise((resolve,reject)=>{requests.push({url,data:JSON.parse(JSON.stringify(data))});pending.push({resolve,reject});})};
vm.createContext(c);for(const file of ['rundialog','task-package'])vm.runInContext(fs.readFileSync(process.argv[1]+'/'+file+'.js','utf8'),c);
function preflight(serials){return {counts:{ready:serials.length},devices:Object.fromEntries(serials.map(s=>[s,{status:'ready'}]))};}
function measured(status='measured',age_ms=0){return {status,age_ms,checked_at:new Date(now-age_ms).toISOString(),report:{os:{release:'14',sdk:34},signals:[{id:'selinux',status:'measured',value:'enforcing',method:'getenforce',confidence:'high',action:'Проверьте требования приложения.'},{id:'play_integrity',status:'unknown',value:null,method:'not_checked',confidence:'none'}]},history:{saved:true,changes:[]},cached:age_ms>0};}
function resolve(data){if(data?.ok===true)data.command_id=requests.filter(r=>r.url==='/api/run').at(-1).data.command_id;pending.shift().resolve(data)}
function tick(){const [id,fn]=timers.entries().next().value||[];if(fn){timers.delete(id);return fn();}}
function open(serials=['a','b']){timers.clear();c.openRunDialog({scenario:'demo',serials,onAccepted:()=>{accepted++;return true}});nodes.rdTrialRow.hidden=false;nodes.rdTrial.checked=true;}
async function ready(serials=['a','b'],result){open(serials);const account=tick();assert.equal(requests.at(-1).url,'/api/run/preflight');resolve(preflight(serials));await account;const scan=tick();assert.equal(requests.at(-1).url,'/api/devices/readiness','readiness must start automatically after account check');resolve(result||{devices:Object.fromEntries(serials.map(s=>[s,measured()]))});await scan;}
(async()=>{
 open();c.rdReadinessRender();assert.ok(!nodes.rdReadiness.innerHTML.includes('rd-readiness-loading'),'idle readiness must not claim a scan is running');
 await ready(['a','b'],{devices:{a:measured(),b:measured('partial')}});
 assert.equal(requests.filter(r=>r.url==='/api/run').length,0,'observation auto-submitted a run');
 assert.ok(nodes.rdReadiness.innerHTML.includes('Часть данных'));
 assert.ok(nodes.rdReadiness.innerHTML.includes('getenforce'));
 assert.ok(nodes.rdReadiness.innerHTML.includes('Уверенность'));
 assert.ok(nodes.rdReadiness.innerHTML.includes('<strong>Телефон Альфа</strong>'));
 assert.ok(nodes.rdReadiness.innerHTML.includes('data-tp-key="device:a"'),'label replaced identity');
 c.window.RD.suggestion={serials:['a','b'],statuses:{a:'ready',b:'ready'},key:c.rdSelectionKey()};
 const launch=c.rdGo();await new Promise(setImmediate);
 assert.deepEqual(requests.at(-1),{url:'/api/run/preflight',data:{scenario:'demo',serials:['a','b']}},
   'suggested selection must be checked again after the user confirms');
 resolve(preflight(['a','b']));await new Promise(setImmediate);assert.equal(requests.at(-1).url,'/api/run');
 assert.deepEqual(requests.at(-1).data,{scenario:'demo',serials:['a','b'],params:{text:'original'},repeat:1,trial_serial:'a',command_id:'ordinary-1'});
 resolve({ok:true,batch:'batch',jobs:[{id:'job',batch:'batch'}]});await launch;assert.equal(accepted,1);assert.equal(closed,0);

 await ready();
 c.window.RD.suggestion={serials:['a','b'],statuses:{a:'ready',b:'ready'},key:c.rdSelectionKey()};
 const beforeSuggestedRun=requests.filter(r=>r.url==='/api/run').length;
 const blockedSuggestion=c.rdGo();assert.equal(requests.at(-1).url,'/api/run/preflight');
 resolve({devices:{a:{status:'ready'},b:{status:'busy'}},counts:{ready:1,busy:1}});await blockedSuggestion;
 assert.equal(requests.filter(r=>r.url==='/api/run').length,beforeSuggestedRun,'changed readiness must not dispatch');
 assert.ok(nodes.rdFormError.textContent.includes('Изменилась готовность'));
 values.text='changed';c.rdReadinessChanged();assert.equal(nodes.rdGo.disabled,true,'changed params kept old authority');
 let scan=tick();const before=requests.length;await c.rdGo();assert.equal(requests.length,before,'pending scan dispatched run');
 values.text='newer';c.rdReadinessChanged();resolve({devices:{a:measured(),b:measured()}});await scan;
 assert.ok(!nodes.rdReadiness.innerHTML.includes('Android 14'),'stale param response restored facts');
 scan=tick();resolve({devices:{a:measured(),b:measured()}});await scan;
 nodes.rdScen.value='other';c.rdScenarioChanged();assert.ok(!nodes.rdReadiness.innerHTML.includes('Android 14'),'scenario retained facts');

 await ready();scan=c.rdCheckReadiness(true);open(['b']);resolve({devices:{a:measured(),b:measured()}});await scan;
 assert.ok(!nodes.rdReadiness.innerHTML.includes('Android 14'),'reopened modal adopted old response');
 await ready();visible=false;let hiddenCount=requests.length;const hiddenRun=c.rdGo();assert.equal(requests.length,hiddenCount,'closed dialog submitted fresh readiness');await hiddenRun;
 await ready();scan=c.rdCheckReadiness(true);visible=false;resolve({devices:{a:measured(),b:measured()}});await scan;assert.equal(nodes.rdReadiness._readiness.loading,true,'closed owner accepted late result');

 await ready();scan=c.rdCheckReadiness(true);pending.shift().reject(Error('network down'));await scan;
 assert.ok(nodes.rdReadiness.innerHTML.includes('network down'));assert.ok(!nodes.rdReadiness.innerHTML.includes('Android 14'));
 const count=requests.length;await c.rdGo();assert.equal(requests.length,count,'unacknowledged failure launched');
 c.rdReadinessAcknowledge(true);scan=c.rdCheckReadiness(true);resolve({devices:{a:measured(),b:{status:'offline',error:{message:'Подключите телефон.'}}}});await scan;
 assert.equal(nodes.rdReadiness._readiness.acknowledged,false);assert.ok(nodes.rdReadiness.innerHTML.includes('Подключите телефон.'));
 c.rdReadinessAcknowledge(true);const unverified=c.rdGo();await new Promise(setImmediate);assert.equal(requests.at(-1).url,'/api/run');resolve({ok:true,batch:'batch',jobs:[{id:'job',batch:'batch'}]});await unverified;

 await ready(['a','b'],{devices:{a:measured('measured',29000),b:measured()}});now+=1001;
 scan=c.rdGo();assert.equal(requests.at(-1).url,'/api/devices/readiness','cache age received a new TTL');resolve({devices:{a:measured(),b:measured()}});await scan;
 assert.equal(requests.at(-1).url,'/api/devices/readiness','stale-click recheck auto-submitted');
 now-=1;assert.equal(c.rdReadinessFor(),null,'clock rollback extended TTL');now+=1;
 await ready(['a','b'],{devices:{a:measured('measured',30001),b:measured()}});assert.equal(nodes.rdGo.disabled,true);assert.ok(nodes.rdReadiness.innerHTML.includes('Проверить заново'),'expired result has no retry');
 await ready(['a','b'],{devices:{a:measured('measured',-1),b:measured()}});assert.equal(nodes.rdGo.disabled,true,'invalid observation time admitted launch');

 open(['a','b']);let account=tick();resolve(preflight(['a','b']));await account;scan=tick();
 c.window.RD.picked=new Set(['b']);c.rdRefresh();resolve({devices:{a:measured(),b:measured()}});await scan;
 account=tick();resolve(preflight(['b']));await account;scan=tick();assert.deepEqual(requests.at(-1).data.serials,['b']);resolve({devices:{b:measured()}});await scan;


 // Live group membership can change while account preflight is pending.
 // Reject stale facts, release only this generation, and read the new scope.
 c.openRunDialog({mode:'groups'});timers.clear();groups=[{value:'demo',dataset:{group:'North'}}];
 const extra={serial:'d',online:true,group:'North'};
 for(const gaining of [true,false]) {
   const oldSerials=gaining?['a']:['a','d'],freshSerials=gaining?['a','d']:['a'];
   const oldCheck=c.rdGroupCheck(groups[0]);
   if(gaining)c.S.devices.push(extra);else extra.online=false;
   const startCount=requests.filter(r=>r.url==='/api/run').length;
   resolve(preflight(oldSerials));await oldCheck;
   assert.deepEqual(requests.at(-1),{url:'/api/run/preflight',data:{scenario:'demo',serials:freshSerials}},'membership drift left preflight stuck');
   assert.equal(groups[0]._check,null,'obsolete membership restored account facts');
   assert.equal(groups[0]._checking,true,'fresh generation lost its pending lock');
   resolve(preflight(freshSerials));await new Promise(setImmediate);
   assert.equal(groups[0]._checking,false,'settled fresh generation kept pending lock');
   const freshScan=tick();assert.deepEqual(requests.at(-1).data.serials,freshSerials);
   resolve({devices:Object.fromEntries(freshSerials.map(serial=>[serial,measured()]))});await freshScan;
   assert.equal(nodes.rdGroupStart.disabled,false,'membership drift left start permanently disabled');
   assert.equal(requests.filter(r=>r.url==='/api/run').length,startCount,'membership refresh auto-submitted');
 }
 c.S.devices=c.S.devices.filter(d=>d!==extra);

 // Selected groups share one bounded, deduplicated observation, then keep
 // their existing per-scenario explicit submissions and ownership guards.
 c.S.devices.push({serial:'a',online:true,group:'South'});
 c.openRunDialog({mode:'groups'});timers.clear();
 groups=[{value:'demo',dataset:{group:'North'}},{value:'other',dataset:{group:'South'}},{value:'',dataset:{group:'Other'}}];
 let north=c.rdGroupCheck(groups[0]),south=c.rdGroupCheck(groups[1]);
 resolve(preflight(['a']));await north;const partialCount=requests.length;await tick();assert.equal(requests.length,partialCount,'read before group checks settled');
 resolve(preflight(['a','b']));await south;scan=tick();assert.deepEqual(requests.at(-1),{url:'/api/devices/readiness',data:{serials:['a','b'],force:false}});
 resolve({devices:{a:measured(),b:{status:'offline',error:{message:'Подключите телефон.'}}}});await scan;
 assert.ok(nodes.rdReadiness.innerHTML.includes('North: 1') && nodes.rdReadiness.innerHTML.includes('South: 2'));
 assert.equal(nodes.rdGroupStart.disabled,true);
 now+=30001;c.rdReadinessAcknowledge(true);
 assert.ok(!nodes.rdReadiness.innerHTML.includes('id="rdReadinessConsent"'),'expired acknowledgement left misleading checkbox');
 scan=tick();assert.equal(requests.at(-1).url,'/api/devices/readiness','expired acknowledgement did not refresh');
 resolve({devices:{a:measured(),b:{status:'offline',error:{message:'Подключите телефон.'}}}});await scan;
 assert.equal(nodes.rdReadiness._readiness.acknowledged,false,'expired acknowledgement authorized fresh errors');
 assert.equal(nodes.rdGroupStart.disabled,true);c.rdReadinessAcknowledge(true);
 assert.equal(nodes.rdGroupStart.disabled,false);
 let groupRun=c.rdGroupsGo({currentTarget:nodes.rdGroupStart});await new Promise(setImmediate);assert.deepEqual(requests.at(-1),{url:'/api/run',data:{scenario:'demo',serials:['a'],repeat:1,command_id:'ordinary-3'}});
 resolve({ok:true,batch:'batch-one',jobs:[{id:'one',batch:'batch-one'}]});await new Promise(setImmediate);
 assert.deepEqual(requests.at(-1),{url:'/api/run',data:{scenario:'other',serials:['a','b'],repeat:1,command_id:'ordinary-4'}});
 resolve({ok:true,batch:'batch-two',jobs:[{id:'two',batch:'batch-two'}]});await groupRun;
 assert.equal(closed,1);

 c.openRunDialog({mode:'groups'});timers.clear();groups=[{value:'demo',dataset:{group:'North'}},{value:'other',dataset:{group:'South'}}];
 north=c.rdGroupCheck(groups[0]);south=c.rdGroupCheck(groups[1]);resolve(preflight(['a']));await north;resolve(preflight(['a','b']));await south;
 scan=tick();groups[1].value='';c.rdReadinessInvalidate();await c.rdGroupCheck(groups[1]);resolve({devices:{a:measured(),b:measured()}});await scan;
 assert.ok(!nodes.rdReadiness.innerHTML.includes('Android 14'),'deselected group adopted late readiness');
 scan=tick();assert.deepEqual(requests.at(-1).data.serials,['a']);resolve({devices:{a:measured()}});await scan;
 groupRun=c.rdGroupsGo({currentTarget:nodes.rdGroupStart});await new Promise(setImmediate);const groupRequests=requests.length;
 // A new modal owns the repeated IDs while a run response is still pending.
 open(['b']);resolve({ok:true,batch:'batch-late',jobs:[{id:'late',batch:'batch-late'}]});await groupRun;assert.equal(closed,1,'late group success closed new dialog');assert.equal(requests.length,groupRequests);
 groups=[];
 await ready(['a']);scan=c.rdCheckReadiness(true);
 const delayedSnapshot={elapsed_ms:100,devices:{a:measured()}};
 now+=31000;resolve(delayedSnapshot);await scan;
 assert.equal(c.rdReadinessFor(),null,'response transit time renewed a 30-second diagnostic TTL');
 const executionBeforeTransitRetry=requests.filter(r=>r.url==='/api/run').length;
 await c.rdGo();assert.equal(nodes.rdGo.disabled,true,'late response left execution enabled');
 assert.ok(nodes.rdReadiness.innerHTML.includes('Проверить заново'));
 const transitRetry=c.rdCheckReadiness(true);assert.equal(requests.at(-1).url,'/api/devices/readiness','explicit retry did not measure');
 resolve({elapsed_ms:0,devices:{a:measured()}});await transitRetry;
 assert.equal(requests.filter(r=>r.url==='/api/run').length,executionBeforeTransitRetry,'recheck auto-submitted');
 scan=c.rdCheckReadiness(true);const slowBatch={elapsed_ms:19000,devices:{a:measured('measured',19000)}};
 now+=20000;resolve(slowBatch);await scan;
 assert.ok(c.rdReadinessFor(),'server measurement time was counted twice');
 now+=10001;assert.equal(c.rdReadinessFor(),null,'transit delay extended remaining TTL');
 c.S.devices=Array.from({length:201},(_,i)=>({serial:'d'+i,online:true}));open(c.S.devices.map(d=>d.serial));account=tick();resolve(preflight(c.S.devices.map(d=>d.serial)));await account;const bound=requests.length;await tick();await c.rdGo();assert.equal(requests.length,bound,'oversize selection truncated or submitted');assert.ok(nodes.rdReadiness.innerHTML.includes('200'));assert.equal(nodes.rdGo.disabled,true);
 console.log('DONE');
})().catch(e=>{console.error(e);process.exitCode=1});
'''
    result = subprocess.run([require_node(), '-e', script, str(JS)], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    assert 'DONE' in result.stdout
