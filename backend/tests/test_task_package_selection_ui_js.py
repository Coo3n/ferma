"""Representative acceptance requires the exact displayed immutable plan."""
from pathlib import Path
import subprocess
from _node import require_node


def test_representative_plan_lifecycle_and_acceptance():
    source = Path(__file__).resolve().parents[2] / 'frontend/js/task-package.js'
    script = r'''
const fs=require('fs'),vm=require('vm'),assert=require('assert');
const nodes={mTitle:{},mBody:{},mActs:{},modal:{classList:{contains:()=>true}}};
const requests=[],pending=[],storage=new Map();let uuid=0;
const c={window:{},console,S:{scenarios:[{key:'demo',name:'Demo',params:{}}],devices:[]},
 $:id=>nodes[id],esc:s=>String(s).replaceAll('&','&amp;').replaceAll('<','&lt;').replaceAll('"','&quot;'),modalSheet(){},openModal(){},
 crypto:{randomUUID:()=>String(++uuid)},sessionStorage:{getItem:k=>storage.get(k)||null,setItem:(k,v)=>storage.set(k,v),removeItem:k=>storage.delete(k)},
 post:(url,data)=>new Promise((resolve,reject)=>{requests.push({url,data});pending.push({resolve,reject});}),
 api:async()=>({package_id:'a'.repeat(32),manifest_revision:'r',rows:[],trial_status:'queued'})};
vm.createContext(c);vm.runInContext(fs.readFileSync(process.argv[1],'utf8'),c);
function open(){nodes.tpRoot={};c.tpOpen('demo');const s=c.window.TP;Object.assign(s,{preview:{preview_id:'p',preview_revision:'v',valid:true,rows:Array.from({length:8},(_,i)=>({row_id:String(i+1),line:i+2,serial:'PHONE-'+(i+1),params_preview:{}}))},trial:'1',rollout_mode:'waves'});c.tpRender();return s;}
function plan(trial='1',policy='representative'){return {wave_selection:policy,trial_row_id:trial,first_wave_row_ids:trial==='1'?['3','4','5','6','7']:['1','4','5','6','7'],known_total:7,known_selected:6,unknown_rows:1,observed_at:1796032800,warnings:[],plan_revision:'plan-'+trial+'-'+policy};}
function resolve(value){pending.shift().resolve(value);}
async function tick(){await new Promise(r=>setImmediate(r));}
(async()=>{
 let s=open();assert.equal(s.wave_selection,'csv','CSV must remain default');
 c.tpWaveSelection(true);assert.equal(requests.at(-1).url,'/api/task-packages/plan');
 assert.equal(requests.at(-1).data.wave_selection,'representative');assert.equal(requests.at(-1).data.wave_size,5);
 assert.match(nodes.mActs.innerHTML,/id="tpAccept"[^>]*disabled/);
 const count=requests.length;await c.tpCommand('accept');await c.tpPrepareCommand('accept');assert.equal(requests.length,count,'pending plan dispatched work');
 c.tpTrial('2');assert.equal(requests.at(-1).data.trial_row_id,'2');
 resolve(plan());await tick();assert.equal(c.tpWavePlanFor(s),null,'late trial plan adopted');
 resolve(plan('2'));await tick();assert.equal(c.tpWavePlanFor(s).trial_row_id,'2');
 assert.ok(nodes.tpRoot.innerHTML.includes('PHONE-7'));assert.ok(nodes.tpRoot.innerHTML.includes('6 из 7'));assert.ok(nodes.tpRoot.innerHTML.includes('Без полного измерения: 1'));
 assert.ok(nodes.tpRoot.innerHTML.includes('раньше их места в CSV'));
 const accepted=c.tpCommand('accept');await c.tpCommand('accept');
 assert.equal(requests.at(-1).url,'/api/task-packages');assert.equal(requests.at(-1).data.trial_row_id,'2');
 assert.equal(requests.at(-1).data.plan_revision,'plan-2-representative');assert.equal(requests.at(-1).data.wave_selection,'representative');
 assert.equal(requests.filter(r=>r.url==='/api/task-packages').length,1,'duplicate accept');
 resolve({package_id:'a'.repeat(32)});await accepted;

 s=open();c.tpWaveSelection(true);const old=s;s=open();resolve(plan());await tick();
 assert.equal(c.tpWavePlanFor(s),null,'closed-dialog plan adopted');assert.equal(c.tpWavePlanFor(old),null);
 c.tpWaveSelection(true);c.tpChange('csv','different',false);resolve(plan());await tick();assert.equal(c.tpWavePlanFor(s),null,'edited preview kept plan');
 s=open();c.tpWaveSelection(true);c.tpWaveSelection(false);resolve(plan());await tick();assert.equal(c.tpWavePlanFor(s),null,'old policy plan adopted');
 // CSV accepts even while its informational plan is pending.
 const csv=c.tpCommand('accept');assert.equal(requests.at(-1).url,'/api/task-packages');assert.equal(requests.at(-1).data.wave_selection,'csv');
 resolve(plan('1','csv'));await tick();resolve({package_id:'a'.repeat(32)});await csv;
 s=open();c.tpWaveSelection(true);pending.shift().reject(Error('plan unavailable'));await tick();
 assert.ok(nodes.tpRoot.innerHTML.includes('plan unavailable'));const failedCount=requests.length;await c.tpCommand('accept');assert.equal(requests.length,failedCount);
 const retry=c.tpLoadWavePlan();resolve(plan());await retry;assert.ok(c.tpWavePlanFor(s));
 // Busy changes cannot silently change the plan being accepted.
 s.busy=true;c.tpWaveSelection(false);c.tpTrial('3');c.tpRollout('all');assert.equal(s.wave_selection,'representative');assert.equal(s.trial,'1');assert.equal(s.rollout_mode,'waves');s.busy=false;
 // Malformed IDs or a mismatched server plan cannot authorize acceptance.
 c.tpTrial('2');resolve({...plan('2'),first_wave_row_ids:['999']});await tick();assert.equal(c.tpWavePlanFor(s),null);
 assert.match(nodes.mActs.innerHTML,/id="tpAccept"[^>]*disabled/);
 // Persisted package plans show the same historical rows, not a recalculation.
 s.package={package_id:'a'.repeat(32),scenario:'demo',rollout_mode:'waves',wave_selection:'representative',wave_size:5,trial_row_id:'1',rows:s.preview.rows,wave_plan:plan()};c.tpRender();
 assert.ok(nodes.tpRoot.innerHTML.includes('PHONE-7'));assert.ok(nodes.tpRoot.innerHTML.includes('6 из 7'));assert.ok(nodes.tpRoot.innerHTML.includes('предпросмотре'));
 // A fresh preview invalidates the displayed plan immediately and fetches its own.
 s=open();s.csv='serial\nPHONE-1';s.mapping={serial:'serial'};c.tpWaveSelection(true);
 const refreshed=c.tpPreview();assert.equal(c.tpWavePlanFor(s),null);
 resolve(plan());await tick();assert.equal(c.tpWavePlanFor(s),null);
 const preview={preview_id:'p-new',preview_revision:'v-new',valid:true,rows:Array.from({length:8},(_,i)=>({row_id:String(i+1),line:i+2,serial:'NEW-'+(i+1)}))};
 resolve(preview);await tick();assert.equal(requests.at(-2).url,'/api/task-packages/plan');assert.equal(requests.at(-2).data.preview_revision,'v-new');
 assert.equal(requests.at(-1).url,'/api/devices/readiness');resolve(plan());
 resolve({devices:Object.fromEntries(preview.rows.map(row=>[row.serial,{status:'measured',age_ms:0,report:{}}]))});await refreshed;await tick();assert.ok(c.tpWavePlanFor(s));assert.ok(nodes.tpRoot.innerHTML.includes('NEW-7'));
 c.tpTrial('2');c.tpRollout('all');resolve(plan('2'));await tick();assert.equal(c.tpWavePlanFor(s),null);assert.equal(s.wave_selection,'csv');
 console.log('DONE');
})().catch(e=>{console.error(e);process.exitCode=1});
'''
    result = subprocess.run([require_node(), '-e', script, str(source)], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    assert 'DONE' in result.stdout
