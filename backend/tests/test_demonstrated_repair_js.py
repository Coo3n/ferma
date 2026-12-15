"""Recording ownership and recovery keep a proposed repair separate."""
import subprocess
from pathlib import Path
from _node import require_node
JS = Path(__file__).resolve().parents[2] / 'frontend/js/demonstrated-repair.js'


def test_capture_uses_owned_recording_and_never_mutates_editor():
    script = r'''
const fs=require('fs'),vm=require('vm'),assert=require('assert');
const c={};vm.createContext(c);vm.runInContext(fs.readFileSync(process.argv[1],'utf8'),c);
const source={representative:'job',source_serial:'phone',source_revision:'r',source_bundle:'b',context:{package:'com.demo'}};
const raw=[{id:7,kind:'click',recordedSerial:'phone',crop:'bytes'}],rec={steps:raw,teach:null,edit:null};
const capture={source,owner:raw,minId:7,id:'d'};
const recipe={steps:[{kind:'click',selector:{call:'click',args:'text="New"'},crop:'01.png'}],assets:{'01.png':'bytes'}};
const before=JSON.stringify(raw),p=c.demonstratedRepairPayload(capture,rec,recipe);
assert.equal(p.steps[0].recordedSerial,'phone');assert(!p.steps[0].crop);assert(!p.assets);assert.equal(JSON.stringify(raw),before);
assert.throws(()=>c.demonstratedRepairPayload(capture,{...rec,steps:[...raw]},recipe));
raw[0].recordedSerial='other';assert.throws(()=>c.demonstratedRepairPayload(capture,rec,recipe));
raw[0].recordedSerial='phone';raw[0].adopted=true;assert.throws(()=>c.demonstratedRepairPayload(capture,rec,recipe));
raw[0].adopted=false;raw[0].id=6;assert.throws(()=>c.demonstratedRepairPayload(capture,rec,recipe));
'''
    run = subprocess.run([require_node(), '-e', script, str(JS)], capture_output=True, text=True)
    assert run.returncode == 0, run.stderr


def test_unknown_create_reuses_exact_request_and_does_not_launch():
    script = r'''
const fs=require('fs'),vm=require('vm'),assert=require('assert');
const saved=new Map(),requests=[],nodes={drText:{value:'Saved'}};
let shouldFail=true,launches=0;
const c={store:{get:(k,d)=>saved.get(k)||d,set:(k,v)=>saved.set(k,v)},$:id=>nodes[id],toast:()=>{},
 post:async(path,payload)=>{requests.push([path,structuredClone(payload)]);if(shouldFail){shouldFail=false;throw Error('Network')};return {id:'d',copy:null}},
 openRunDialog:()=>launches++};
vm.createContext(c);vm.runInContext(fs.readFileSync(process.argv[1],'utf8')+`;this.dr=DR;demonstratedRepairPaint=()=>{};`,c);
c.dr.source={context:{package:'com.demo'}};c.dr.payload={id:'d',expected:{text:'',package:'com.demo'},steps:[{kind:'key'}]};
(async()=>{
 await c.demonstratedRepairSave();nodes.drText.value='Changed after uncertain response';await c.demonstratedRepairSave();
 assert.equal(requests.length,2);assert.equal(requests[0][1].expected.text,'Saved');
 assert.deepEqual(requests[0][1],requests[1][1]);assert.equal(launches,0);assert.equal(c.dr.candidate.id,'d');
})().catch(e=>{console.error(e);process.exit(1)});
'''
    run = subprocess.run([require_node(), '-e', script, str(JS)], capture_output=True, text=True)
    assert run.returncode == 0, run.stderr


def test_fresh_page_cannot_overwrite_a_persisted_recorder_draft():
    script = r'''
const fs=require('fs'),vm=require('vm'),assert=require('assert');
let opened=0,recorded=0,writes=0,warning='';
const c={REC:{steps:[],on:false,teach:null,edit:null,nextId:1},
 localStorage:{getItem:k=>k==='farm.recorder.draft'?'{"steps":[{"kind":"key"}]}':null,setItem:()=>writes++},
 crypto:{randomUUID:()=> 'e'.repeat(32)},toast:s=>warning=s,
 document:{createElement:()=>({})},$:()=>({insertAdjacentElement:()=>{}}),
 closeModal:()=>{},openDevice:()=>opened++,recOpen:()=>{},recStart:()=>recorded++};
vm.createContext(c);vm.runInContext(fs.readFileSync(process.argv[1],'utf8')+';DR.source={source_serial:"phone"};',c);
(async()=>{await c.demonstratedRepairRecord();assert.equal(opened,0);assert.equal(recorded,0);assert.equal(writes,0);assert(warning.includes('черновик'));})()
.catch(e=>{console.error(e);process.exit(1)});
'''
    run = subprocess.run([require_node(), '-e', script, str(JS)], capture_output=True, text=True)
    assert run.returncode == 0, run.stderr


def test_finishing_a_stale_capture_does_not_pause_another_recording():
    script = r'''
const fs=require('fs'),vm=require('vm'),assert=require('assert');let paused=0;
const c={REC:{steps:[{id:2,recordedSerial:'other'}],on:true},recPause:()=>paused++,
 recPayload:()=>({steps:[{kind:'key'}]}),toast:()=>{}};
vm.createContext(c);vm.runInContext(fs.readFileSync(process.argv[1],'utf8')+';DR.capture={owner:[],source:{source_serial:"phone"},minId:1};',c);
c.demonstratedRepairFinish();assert.equal(paused,0,'stale capture paused someone else’s recording');
'''
    run = subprocess.run([require_node(), '-e', script, str(JS)], capture_output=True, text=True)
    assert run.returncode == 0, run.stderr


def test_trial_result_has_distinct_failed_pending_and_clean_feedback_with_job_drilldown():
    script = r'''
const fs=require('fs'),vm=require('vm'),assert=require('assert');
const nodes={mTitle:{},mBody:{},mActs:{}},opened=[];
const c={$:id=>nodes[id],esc:String,modalSheet:()=>{},openModal:()=>{},
 closeModal:()=>opened.push('closed'),showRuns:()=>opened.push('runs'),pickJob:id=>opened.push(id)};
vm.createContext(c);vm.runInContext(fs.readFileSync(process.argv[1],'utf8')+';this.dr=DR;',c);
c.dr.candidate={id:'d',scenario_name:'Demo',step_index:0,source_serial:'phone',context:{package:'com.demo'},
 expected:{text:'Saved'},replacement:[{kind:'click'}],copy:{key:'copy'},
 trial:{state:'not_clean',status:'failed',job_id:'trial123',reason:''}};
c.dr.trials=[{id:'trial123',status:'failed'}];
c.demonstratedRepairPaint();
assert(nodes.mBody.innerHTML.includes('Сбой · trial123'),'trial picker leaked raw status');
assert(nodes.mBody.innerHTML.includes('Проба завершилась ошибкой'),'failed trial still looks untouched');
assert(nodes.mBody.innerHTML.includes('Исправление не подтверждено'));
assert(nodes.mBody.innerHTML.includes('Открыть запуск'),'trial has no drilldown');
c.demonstratedRepairOpenTrial();assert.deepEqual(opened,['closed','runs','trial123']);
c.dr.candidate.trial={state:'pending',status:'held',job_id:'trial123',reason:''};c.demonstratedRepairPaint();
assert(nodes.mBody.innerHTML.includes('решения оператора'));
c.dr.candidate.trial={state:'pending',status:'running',job_id:'trial123',reason:''};c.demonstratedRepairPaint();
assert(nodes.mBody.innerHTML.includes('Проба выполняется'));
c.dr.candidate.trial={state:'clean',status:'passed',job_id:'trial123',reason:''};c.demonstratedRepairPaint();
assert(nodes.mBody.innerHTML.includes('Копия проверена полным запуском'));
assert(!nodes.mBody.innerHTML.includes('Исправление не подтверждено'));
assert(nodes.mActs.innerHTML.includes('Открыть проверенную копию'));
'''
    run = subprocess.run([require_node(), '-e', script, str(JS)], capture_output=True, text=True)
    assert run.returncode == 0, run.stderr


def test_pending_capture_can_return_or_cancel_without_losing_steps():
    script = r'''
const fs=require('fs'),vm=require('vm'),assert=require('assert');
let panel=null,opened=[],paused=0,bar=0,visible=true,reads=0;
const steps=[{id:7,recordedSerial:'source-phone'}];
const nodes={mTitle:{},mBody:{set innerHTML(v){this.html=v;panel={};}},mActs:{},modal:{classList:{contains:()=>visible}}};
const c={REC:{steps,on:true},$:id=>id==='drPending'?panel:id==='drRecording'?{scrollIntoView(){},querySelector:()=>({focus(){}}),remove(){}}:nodes[id],
 t:k=>k,esc:String,modalSheet(){},openModal(){visible=true},closeModal(){visible=false},
 openDevice:s=>opened.push(s),recOpen:keep=>assert.equal(keep,true),recPause:()=>{paused++;c.REC.on=false},toast(){},api:()=>{reads++;throw Error('unexpected fetch')}};
vm.createContext(c);vm.runInContext(fs.readFileSync(process.argv[1],'utf8')+';this.dr=DR;',c);c.demonstratedRepairRecordingBar=()=>bar++;
c.dr.capture={owner:steps,source:{source_serial:'source-phone',device_name:'Source',scenario_name:'Story'}};
const capture=c.dr.capture;
(async()=>{
 await c.demonstratedRepairOpen('different-job');assert.equal(reads,0);assert(nodes.mActs.innerHTML.includes('demonstration.return'));assert(nodes.mActs.innerHTML.includes('demonstration.cancel'));
 c.demonstratedRepairPendingAction('return');assert.deepEqual(opened,['source-phone']);assert.equal(c.dr.capture,capture);assert.equal(c.REC.steps,steps);assert.equal(paused,0);assert.equal(bar,1);
 await c.demonstratedRepairOpen('different-job');
 c.dr.capture={...capture};c.demonstratedRepairPendingAction('cancel');assert(c.dr.capture);assert.equal(paused,0,'stale dialog cancelled a new capture');
 c.demonstratedRepairPending();c.demonstratedRepairPendingAction('cancel');assert.equal(c.dr.capture,null);assert.equal(c.REC.steps,steps);assert.equal(paused,1);
 c.dr.capture={...capture,owner:[]};c.REC.on=true;c.demonstratedRepairPending();assert(!nodes.mActs.innerHTML.includes('demonstration.return'));
 c.demonstratedRepairPendingAction('return');assert.equal(opened.length,1);
 c.demonstratedRepairPendingAction('cancel');assert.equal(c.dr.capture,null);assert.equal(paused,1,'cancel paused a different recording');assert.equal(c.REC.steps,steps);
})().catch(e=>{console.error(e);process.exit(1)});
'''
    run = subprocess.run([require_node(), '-e', script, str(JS)], capture_output=True, text=True)
    assert run.returncode == 0, run.stderr
