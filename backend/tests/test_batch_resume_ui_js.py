"""A failed group offers safe continuation without silently rerunning whole scenarios."""
from pathlib import Path
import subprocess

from _node import require_node


ROOT = Path(__file__).resolve().parents[2]


def test_group_recovery_choice():
    script = r'''
const assert=require('assert'),fs=require('fs'),vm=require('vm');
const root=process.argv[1];
const jobs=fs.readFileSync(root+'/frontend/js/jobs.js','utf8');
const resume=fs.readFileSync(root+'/frontend/js/resume-ui.js','utf8');
function fn(source,name){const at=source.indexOf('function '+name+'(');if(at<0)throw Error('missing '+name);return source.slice(at,source.indexOf('\n}',at)+2)}
const c={window:{},S:{scenarios:[],devices:[]},esc:v=>String(v),t:v=>v,Set,console};
vm.createContext(c);
vm.runInContext(resume+'\n'+['rerunFailedPlan','rerunFailedButton'].map(n=>fn(jobs,n)).join('\n'),c);
const failed={id:'a',serial:'one',scenario_key:'scenario',status:'failed',resume:{enabled:true}};
const eligible=c.rerunFailedButton('batch',[failed,{...failed,id:'b',serial:'two'}]);
assert(eligible.includes('jobBatchResumeOpen'),'group continuation not discoverable');
assert(!eligible.includes('rerunFailed('),'safe group unexpectedly offers whole rerun as main action');
const fallback=c.rerunFailedButton('batch',[{...failed,resume:{enabled:false}}]);
assert(fallback.includes('rerunFailed('),'ineligible job lost the honest whole-scenario fallback');
const uncertain={...failed,resume:{enabled:false},error_info:{kind:'operation_uncertain'}};
assert.equal(c.rerunFailedPlan([uncertain]),null,'unknown operation offered a full rerun');
assert.equal(c.rerunFailedButton('batch',[uncertain]),'','unknown operation rendered a retry button');
assert.equal(c.rerunFailedPlan([uncertain,{...failed,id:'b'}]),null,
 'another failed source on the same phone bypassed the unknown-result gate');
assert.deepEqual([...c.rerunFailedPlan([uncertain,{...failed,id:'c',serial:'three',resume:{enabled:false}}]).serials],['three'],
 'an unknown effect on one phone blocked a distinct safe phone');
assert.equal(c.rerunFailedPlan([failed]),null,
 'guarded source offered a full rerun after its continuation receipt could be lost');
assert.equal(c.rerunFailedPlan([{...failed,id:'b',resume:{enabled:true,attempt_id:'attempt'}}]),null,
 'failed suffix attempt offered a full rerun');
const repeated=[failed,{...failed,id:'b',serial:'one'},{...failed,id:'c',serial:'three'}];
assert.deepEqual(c.jobBatchResumeCandidates(repeated).map(j=>j.id),['c'],
 'two attempts on one phone hid a safe continuation on another phone');
const mixed=[failed,{...failed,id:'b',serial:'one',resume:{enabled:false}},{...failed,id:'c',serial:'three'}];
assert.deepEqual(c.jobBatchResumeCandidates(mixed).map(j=>j.id),['c'],
 'fallback must not include a phone that may also receive a suffix command');
'''
    result = subprocess.run([require_node(), '-e', script, str(ROOT)], capture_output=True, text=True)
    assert result.returncode == 0, result.stdout + result.stderr


def test_batch_preview_and_lost_reply_keep_one_command():
    script = r'''
const assert=require('assert'),fs=require('fs'),vm=require('vm');
const source=fs.readFileSync(process.argv[1],'utf8');
const storage=new Map(),nodes={},requests=[];let uid=0,answer,opened=true,previews=0,reruns=0;
for(const id of ['mTitle','mBody','mActs','jobBatchResumePanel'])nodes[id]={innerHTML:'',textContent:''};
nodes.modal={classList:{contains:()=>opened}};
const jobs=['a','b','c'].map((id,i)=>({id,serial:id,device_name:'Телефон '+id,status:'failed',
    resume:{enabled:i<2},scenario_key:'scenario'}));
const c={console,Set,crypto:{randomUUID:()=>`cmd-${++uid}`},navigator:{locks:{request:async(_key,fn)=>fn()}},
 localStorage:{getItem:k=>storage.get(k)||null,setItem:(k,v)=>storage.set(k,v),removeItem:k=>storage.delete(k)},
 $:id=>nodes[id],esc:v=>String(v??'').replaceAll('<','&lt;'),modalSheet(){},openModal(){opened=true},closeModal(){opened=false},
 toast(){},pollJobs(){},openRunDialog(){reruns++},api:async()=>jobs,
 post:async(path,body)=>{requests.push({path,body:JSON.stringify(body)});if(path.endsWith('/resume-preview')){
    previews++;const id=path.split('/')[3];return {eligible:true,source_job_id:id,scope:'screen',preview_revision:'rev-'+id,
      boundary:2,skipped_steps:[{index:0,label:'Done'}],remaining_steps:[{index:2,label:'Tap'}],device_name:'Телефон '+id};
 }return answer(path,body)}};
vm.createContext(c);vm.runInContext(source,c);
(async()=>{
 const expected={items:[{source_job_id:'a',preview_revision:'rev-a'}]};
 assert.equal(c.jobBatchResumeReceiptValid({items:[{attempt_id:'new-a',attempt:{state:'claimed'}}]},expected),false,
   'missing source and checkpoint must not validate as a receipt');
 await c.jobBatchResumeOpen('batch');
 assert.equal(previews,2);assert.equal(requests.filter(x=>x.path.endsWith('/resume-batch')).length,0);
 assert(nodes.jobBatchResumePanel.innerHTML.includes('Телефон a'));
 assert(nodes.jobBatchResumePanel.innerHTML.includes('Телефон b'));
 assert(nodes.jobBatchResumePanel.innerHTML.includes('Продолжение недоступно: 1'));
 answer=()=>{assert(storage.size===1,'persist before POST');throw Error('lost reply')};
 await c.jobBatchResumeSubmit();const first=requests.at(-1);assert(first.path.endsWith('/resume-batch'));
 assert.equal(JSON.parse(first.body).items.length,2);assert.equal(reruns,0,'batch continuation opened whole rerun');
 await c.jobBatchResumeOpen('batch');assert.equal(previews,2,'pending command silently re-previewed phones');
 assert(nodes.mActs.innerHTML.includes('Проверить отправленную команду'));
 answer=()=>({items:['a','b'].map(id=>({attempt_id:'new-'+id,source_job_id:id,checkpoint_id:'rev-'+id,
    boundary:2,attempt:{state:id==='a'?'unknown':'claimed'}}))});
 await c.jobBatchResumeSubmit();assert.equal(requests.at(-1).body,first.body);assert.equal(uid,1);
 assert(nodes.jobBatchResumePanel.innerHTML.includes('Команда принята'));
 assert(nodes.jobBatchResumePanel.innerHTML.includes('результат неизвестен'));
 const sent=requests.length;await c.jobBatchResumeOpen('batch');await c.jobBatchResumeSubmit();assert.equal(uid,1);
 assert.equal(requests.length,sent,'known unknown receipt was sent again');
 assert.equal(requests.at(-1).body,first.body);
 const key=[...storage.keys()][0],damaged=JSON.parse(storage.get(key));damaged.receipt.items=[];
 storage.set(key,JSON.stringify(damaged));await c.jobBatchResumeOpen('batch');await c.jobBatchResumeSubmit();
 assert(nodes.jobBatchResumePanel.innerHTML.includes('квитанция повреждена'));
 assert.equal(requests.length,sent,'corrupt receipt dispatched another command');
})().catch(e=>{console.error(e);process.exit(1)});
'''
    source = ROOT / 'frontend/js/resume-ui.js'
    result = subprocess.run([require_node(), '-e', script, str(source)], capture_output=True, text=True)
    assert result.returncode == 0, result.stdout + result.stderr


def test_fallback_only_reruns_phones_excluded_from_continuation():
    script = r'''
const assert=require('assert'),fs=require('fs'),vm=require('vm');
const source=fs.readFileSync(process.argv[1],'utf8');
function fn(name){let at=source.indexOf('async function '+name+'(');if(at<0)at=source.indexOf('function '+name+'(');return source.slice(at,source.indexOf('\n}',at)+2)}
const jobs=['a','b','c'].map(serial=>({serial,status:'failed',scenario_key:'scenario',params:{}}));
let opened=null;
const c={Set,console,BATCH_LIMIT:1000,S:{scenarios:[{key:'scenario'}],devices:jobs.map(j=>({serial:j.serial,online:true}))},
 api:async()=>jobs,toast(){},t:x=>x,openRunDialog:opts=>opened=opts};
vm.createContext(c);vm.runInContext(fn('rerunFailedPlan')+'\n'+fn('rerunFailed'),c);
(async()=>{await c.rerunFailed('batch',['c']);assert.deepEqual(opened.serials,['c']);})().catch(e=>{console.error(e);process.exit(1)});
'''
    source = ROOT / 'frontend/js/jobs.js'
    result = subprocess.run([require_node(), '-e', script, str(source)], capture_output=True, text=True)
    assert result.returncode == 0, result.stdout + result.stderr


def test_excluded_unknown_result_has_no_full_rerun_action():
    script = r'''
const assert=require('assert'),fs=require('fs'),vm=require('vm');
const root=process.argv[1],resume=fs.readFileSync(root+'/frontend/js/resume-ui.js','utf8');
const jobs=fs.readFileSync(root+'/frontend/js/jobs.js','utf8');
const at=jobs.indexOf('function rerunFailedPlan(');
const plan=jobs.slice(at,jobs.indexOf('\n}',at)+2);
const nodes={modal:{classList:{contains:()=>true}},mActs:{innerHTML:''},jobBatchResumePanel:{innerHTML:''}};
const c={Set,Map,console,$:id=>nodes[id],esc:v=>String(v),rerunFailed(){throw Error('rerun dispatched')},closeModal(){}};
vm.createContext(c);vm.runInContext(resume+'\n'+plan,c);
const unsafe={id:'a',serial:'one',device_name:'Телефон 1',status:'failed',error_info:{kind:'operation_uncertain'}};
const state={batch:'b',panel:nodes.jobBatchResumePanel,busy:false,rows:[],excluded:[{job:unsafe,reason:'результат неизвестен'}],names:new Map(),pending:null,result:null,error:'',locked:false};
c.state=state;vm.runInContext('jobBatchResumeState = state',c);
c.jobBatchResumePaint(state);
assert(!nodes.jobBatchResumePanel.innerHTML.includes('jobBatchResumeRerunExcluded'),
 'unknown result offered a whole-scenario fallback');
const safe={id:'b',serial:'two',device_name:'Телефон 2',status:'failed',scenario_key:'scenario'};
state.excluded.push({job:safe,reason:'suffix not supported'});
c.jobBatchResumePaint(state);
assert(nodes.jobBatchResumePanel.innerHTML.includes('Повторить весь сценарий · 1'));
let rerunSerials=null;c.rerunFailed=(_batch,serials)=>rerunSerials=serials;
c.jobBatchResumeRerunExcluded();
assert.deepEqual([...rerunSerials],['two'],'fallback included phone with unknown effect');
'''
    result = subprocess.run([require_node(), '-e', script, str(ROOT)], capture_output=True, text=True)
    assert result.returncode == 0, result.stdout + result.stderr


def test_selected_batch_has_only_one_recovery_action():
    script = r'''
const assert=require('assert'),fs=require('fs'),vm=require('vm');
const root=process.argv[1],source=fs.readFileSync(root+'/frontend/js/jobs.js','utf8');
const resume=fs.readFileSync(root+'/frontend/js/resume-ui.js','utf8');
const jobs=['a','b'].map(id=>({id,batch:'batch',serial:id,status:'failed',scenario_key:'scenario',scenario_name:'Проверка',resume:{enabled:true}}));
const bar={hidden:false,innerHTML:''};
const c={console,document:{},S:{runBatch:'batch',job:'a',jobs},esc:String,t:v=>v,
 $:id=>id==='jobBatch'?bar:null,setHTML:(node,html)=>node.innerHTML=html,
 declOfNum:()=> 'телефона',jobStatusWord:String};
c.window=c;vm.createContext(c);
// Load both scripts in page order, including the batch counters and real job cards.
vm.runInContext(source,c,{filename:'jobs.js'});
vm.runInContext(resume,c,{filename:'resume-ui.js'});
const group={batch:'batch',jobs};const selected=c.runGroupHtml(group);c.renderBatchBar(jobs);
assert(!bar.hidden && bar.innerHTML.includes('jobBatchResumeOpen'),'selected batch must offer continuation in the top bar');
assert.equal((selected+bar.innerHTML).split('jobBatchResumeOpen').length-1,1,
 'selected batch repeats the same recovery action in group and top bar');
c.S.runBatch='';const ordinary=c.runGroupHtml(group);
assert.equal(ordinary.split('jobBatchResumeOpen').length-1,1,
 'ordinary history lost the group recovery action');
'''
    result = subprocess.run([require_node(), '-e', script, str(ROOT)], capture_output=True, text=True)
    assert result.returncode == 0, result.stdout + result.stderr
