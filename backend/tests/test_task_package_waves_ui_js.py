"""Wave scope cannot reuse readiness for the next rows or lose command identity."""
from pathlib import Path
import subprocess
from _node import require_node


def test_wave_scope_and_lost_response_recovery():
    source=Path(__file__).resolve().parents[2]/'frontend/js/task-package.js'
    script=r'''
const fs=require('fs'),vm=require('vm'),assert=require('assert');
const nodes={tpRoot:{},mTitle:{},mBody:{},mActs:{},modal:{classList:{contains:()=>true}}};
const storage=new Map(),calls=[];let seq=0,fail=true;
const pkg={package_id:'a'.repeat(32),manifest_revision:'rev',scenario:'demo',rollout_mode:'waves',wave_size:5,can_start:true,next_wave_index:1,next_wave_count:5,next_wave_row_ids:['2','3','4','5','6'],rows:Array.from({length:9},(_,i)=>({row_id:String(i+1),serial:i<6?'A':'B',status:i?'pending':'passed',attempts:[]}))};
const c={window:{},console,S:{scenarios:[{key:'demo',name:'Demo',params:{}}],devices:[]},$:id=>nodes[id],esc:String,modalSheet(){},openModal(){},crypto:{randomUUID:()=>String(++seq)},sessionStorage:{getItem:k=>storage.get(k)||null,setItem:(k,v)=>storage.set(k,v),removeItem:k=>storage.delete(k)},post:async(url,data)=>{calls.push({url,data});if(fail)throw Error('lost');return {package_id:pkg.package_id}},api:async()=>pkg};
vm.createContext(c);vm.runInContext(fs.readFileSync(process.argv[1],'utf8'),c);c.tpOpen('demo');const state=c.window.TP;state.package=pkg;
assert.deepEqual(Array.from(c.tpReadinessScope(state,'start').serials),['A']);
const scope=c.tpReadinessScope(state,'start');state.readiness={...scope,receivedAt:Date.now(),devices:[],loading:false,hasErrors:false};
c.tpRender();assert.ok(nodes.mActs.innerHTML.includes('Запустить следующую волну · 5'));
(async()=>{
await c.tpCommand('start');assert.equal(calls[0].data.wave_index,1);assert.ok(state.pending);
fail=false;await c.tpResume();assert.equal(calls[0].data.command_id,calls[1].data.command_id);assert.equal(calls.length,2);
pkg.next_wave_index=2;pkg.next_wave_count=3;pkg.next_wave_row_ids=['7','8','9'];
for(const row of pkg.rows.slice(0,6))row.status='passed';
assert.equal(c.tpReadinessFor(state,'start'),null,'previous wave diagnostics reused');
assert.deepEqual(Array.from(c.tpReadinessScope(state,'start').serials),['B']);
await c.tpCommand('start');assert.equal(calls[2].data.wave_index,2);assert.notEqual(calls[1].data.command_id,calls[2].data.command_id);
pkg.can_start=false;pkg.next_wave_index=null;pkg.next_wave_count=0;pkg.next_wave_row_ids=[];
for(const row of pkg.rows){row.status='passed';row.attempts=[{clean_trial:true}];}
pkg.rows[8].status='running';c.tpRender();assert.ok(nodes.tpRoot.innerHTML.includes('Выполняется последняя волна'));
pkg.rows[8].status='passed';c.tpRender();assert.ok(nodes.tpRoot.innerHTML.includes('Все задания завершены · 9'));
pkg.rows[8].attempts[0].clean_trial=false;c.tpRender();assert.ok(!nodes.tpRoot.innerHTML.includes('Все задания завершены · 9'),'unclean completion claimed clean');
console.log('DONE');
})().catch(e=>{console.error(e);process.exitCode=1});
'''
    result=subprocess.run([require_node(),'-e',script,str(source)],capture_output=True,text=True)
    assert result.returncode==0,result.stderr
    assert 'DONE' in result.stdout
