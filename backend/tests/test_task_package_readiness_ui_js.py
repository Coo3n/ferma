"""Read-only preflight must never dispatch a package as a side effect."""
from pathlib import Path
import subprocess
from _node import require_node


def test_package_preflight_is_explicit_scoped_and_recovers_commands():
    source = Path(__file__).resolve().parents[2] / 'frontend/js/task-package.js'
    script = r'''
const fs=require('fs'),vm=require('vm'),assert=require('assert');
const nodes={mTitle:{},mBody:{},mActs:{},modal:{classList:{contains:()=>true}}};
const requests=[],pending=[],storage=new Map(); let uuid=0;
let now=Date.parse('2026-11-30T12:00:00Z');
class Clock extends Date {static now(){return now;}}
const c={console,window:{},sessionStorage:{getItem:k=>storage.get(k)||null,setItem:(k,v)=>storage.set(k,v),removeItem:k=>storage.delete(k)},crypto:{randomUUID:()=>String(++uuid)},
 Date:Clock,
 S:{scenarios:[{key:'demo',name:'Demo',params:{}}],devices:[{serial:'UNRELATED'}]},
 $:id=>nodes[id],esc:s=>String(s).replaceAll('&','&amp;').replaceAll('<','&lt;').replaceAll('"','&quot;'),modalSheet(){},openModal(){},
 post:(url,data)=>new Promise((resolve,reject)=>{requests.push({url,data});pending.push({resolve,reject});}),
 api:async()=>({package_id:'a'.repeat(32),manifest_revision:'r',rows:[],trial_status:'queued'})};
vm.createContext(c);vm.runInContext(fs.readFileSync(process.argv[1],'utf8'),c);
function open(){nodes.tpRoot={};c.tpOpen('demo');Object.assign(c.window.TP,{preview:{preview_id:'p',preview_revision:'v',valid:true,rows:[{row_id:'1',serial:'A'},{row_id:'2',serial:'A'},{row_id:'3',serial:'B'}]},trial:'1'});c.tpRender();return c.window.TP;}
function measured(status='measured'){return {status,age_ms:0,checked_at:'2026-11-30T12:00:00Z',report:{os:{release:'14',sdk:34},adb_shell_root:null,play_integrity:{status:'unknown'}},history:{saved:true},cached:false};}
(async()=>{
 let state=open();assert.ok(nodes.mActs.innerHTML.includes('tpPrepareCommand'),'launch bypasses preflight');
 const check=c.tpPrepareCommand('accept');await c.tpPrepareCommand('accept');
 assert.equal(requests.length,1,'double click dispatches twice');
 assert.equal(requests[0].url,'/api/devices/readiness');assert.equal(JSON.stringify(requests[0].data.serials),'["A","B"]');
 pending.shift().resolve({devices:{A:measured(),B:measured('partial')}});await check;
 assert.equal(requests.length,1,'diagnostics silently started trial');
 assert.ok(nodes.tpRoot.innerHTML.includes('Часть данных'));assert.ok(!nodes.mActs.innerHTML.match(/id="tpAccept"[^>]*disabled/),'unknown integration signals blocked launch');
 const launch=c.tpPrepareCommand('accept');assert.equal(requests.at(-1).url,'/api/task-packages');
 pending.shift().reject(Error('lost response'));await launch;
 const command=requests.at(-1).data.command_id;
 state=open();assert.ok(state.pending);const resume=c.tpPrepareCommand('accept');
 assert.equal(requests.at(-1).url,'/api/task-packages','pending command replaced by diagnostics');
 assert.equal(requests.at(-1).data.command_id,command);pending.shift().resolve({package_id:'a'.repeat(32)});await resume;

 state=open();const stale=c.tpPrepareCommand('accept');state=open();
 pending.shift().resolve({devices:{A:measured(),B:measured()}});await stale;
 assert.equal(state.readiness,null,'late diagnostic adopted by new dialog');
 const failed=c.tpPrepareCommand('accept');pending.shift().resolve({devices:{A:measured(),B:{status:'offline',error:{message:'Нет подключения'}}}});await failed;
 assert.ok(nodes.tpRoot.innerHTML.includes('Нет подключения'));const count=requests.length;
 await c.tpPrepareCommand('accept');assert.equal(requests.length,count,'offline silently accepted');
 c.tpReadinessAcknowledge(true);const retry=c.tpCheckReadiness('accept',true);
 assert.equal(requests.at(-1).data.force,true);pending.shift().reject(Error('network failed'));await retry;
 assert.ok(nodes.tpRoot.innerHTML.includes('network failed'));assert.equal(state.readiness.acknowledged,false,'failed recheck retained acknowledgement');
 assert.ok(!nodes.tpRoot.innerHTML.includes('Android 14'),'failed recheck retained successful facts');
 c.tpReadinessAcknowledge(true);const unverified=c.tpPrepareCommand('accept');
 assert.equal(requests.at(-1).url,'/api/task-packages','explicit continuation did not submit');
 pending.shift().resolve({package_id:'a'.repeat(32)});await unverified;
 state=open();
 c.tpChange('csv','new');assert.equal(state.readiness,null,'edited table retained diagnostics');

 state=open();state.preview=null;state.package={package_id:'a'.repeat(32),manifest_revision:'r',can_start:true,can_retry:true,rows:[{row_id:'1',serial:'A',status:'passed'},{row_id:'2',serial:'B',status:'pending'},{row_id:'3',serial:'C',status:'failed',retry_eligible:true}]};
 const remaining=c.tpPrepareCommand('start');assert.equal(JSON.stringify(requests.at(-1).data.serials),'["B"]');
 pending.shift().resolve({devices:{}});await remaining;
 assert.ok(nodes.tpRoot.innerHTML.includes('Нет результата проверки'),'missing entry treated as success');
 const failedRows=c.tpPrepareCommand('retry-failed');assert.equal(JSON.stringify(requests.at(-1).data.serials),'["C"]');
 pending.shift().resolve({devices:{C:measured()}});await failedRows;
 assert.ok(nodes.mActs.innerHTML.includes('Проверить телефоны перед запуском'),'retry scope authorized unrelated remaining rows');
 state=open();const fresh=c.tpPrepareCommand('accept');
 pending.shift().resolve({devices:{A:measured(),B:measured()}});await fresh;
 now+=30001;const beforeExpiryClick=requests.length;const expired=c.tpPrepareCommand('accept');
 assert.equal(requests.length,beforeExpiryClick+1);assert.equal(requests.at(-1).url,'/api/devices/readiness','expired diagnostic launched trial');
 pending.shift().resolve({devices:{A:measured(),B:measured()}});await expired;
 assert.equal(requests.length,beforeExpiryClick+1,'recheck silently launched trial');
 const current=c.tpPrepareCommand('accept');assert.equal(requests.at(-1).url,'/api/task-packages','fresh result requires extra recheck');
 pending.shift().resolve({package_id:'a'.repeat(32)});await current;
 state=open();const cachedCheck=c.tpPrepareCommand('accept');
 pending.shift().resolve({devices:{A:{...measured(),cached:true,age_ms:29000},B:measured()}});await cachedCheck;
 now+=1001;const cachedCount=requests.length;const aged=c.tpPrepareCommand('accept');
 assert.equal(requests.length,cachedCount+1);assert.equal(requests.at(-1).url,'/api/devices/readiness','cached observation received a new full TTL');
 pending.shift().resolve({devices:{A:measured(),B:measured()}});await aged;
 now-=1;assert.equal(c.tpReadinessFor(state,'accept'),null,'backward browser clock extended freshness');now+=1;
 state=open();const invalidAge=c.tpPrepareCommand('accept');
 pending.shift().resolve({devices:{A:{...measured(),age_ms:-1},B:measured()}});await invalidAge;
 assert.ok(nodes.tpRoot.innerHTML.includes('Время измерения неизвестно'));
 const invalidCount=requests.length;await c.tpPrepareCommand('accept');assert.equal(requests.length,invalidCount,'invalid age silently admitted a launch');
 state=open();const transitCheck=c.tpPrepareCommand('accept');
 const delayed={elapsed_ms:100,devices:{A:measured(),B:measured()}};
 now+=31000;pending.shift().resolve(delayed);await transitCheck;
 assert.equal(c.tpReadinessFor(state,'accept'),null,'response transit renewed package readiness TTL');
 const submissions=requests.filter(r=>r.url==='/api/task-packages').length;
 const transitRetry=c.tpPrepareCommand('accept');assert.equal(requests.at(-1).url,'/api/devices/readiness');
 pending.shift().resolve({elapsed_ms:0,devices:{A:measured(),B:measured()}});await transitRetry;
 assert.equal(requests.filter(r=>r.url==='/api/task-packages').length,submissions,'recheck auto-submitted package');
 state=open();const slowCheck=c.tpPrepareCommand('accept');
 const slowSnapshot={elapsed_ms:19000,devices:{A:{...measured(),age_ms:19000},B:measured()}};
 now+=20000;pending.shift().resolve(slowSnapshot);await slowCheck;
 assert.ok(c.tpReadinessFor(state,'accept'),'server batch duration counted twice');
 now+=10001;assert.equal(c.tpReadinessFor(state,'accept'),null);
 assert.equal(c.tpReadinessResponseAge(measured(),{},now-31000,now),31000,'missing server duration must not grant fresh time');
 assert.equal(c.tpReadinessResponseAge(measured(),{elapsed_ms:'31000'},now-31000,now),31000,'invalid server duration must be conservative');
 assert.equal(c.tpReadinessResponseAge(measured(),{elapsed_ms:0},now+1,now),Infinity,'clock rollback must not renew TTL');
 assert.equal(c.tpReadinessResponseAge({checked_at:new Date(now-5000).toISOString()},{elapsed_ms:0},now-3000,now),5000,'legacy wall-clock age includes transport already');
 console.log('DONE');
})().catch(e=>{console.error(e);process.exitCode=1});
'''
    result = subprocess.run([require_node(), '-e', script, str(source)], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    assert 'DONE' in result.stdout
