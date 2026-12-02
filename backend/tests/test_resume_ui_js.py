"""Continuation UI keeps command identity across lost replies and stale dialogs."""
from pathlib import Path
import subprocess
from _node import require_node


def test_resume_identity_and_editor_contract():
    source = Path(__file__).resolve().parents[2] / 'frontend/js/resume-ui.js'
    script = r'''
const assert=require('assert'),vm=require('vm'),fs=require('fs');
const storage=new Map(),nodes={},requests=[];let uid=0, response, open=true, picked=0, missing=false;const pickedIds=[];
for(const id of ['mTitle','mBody','mActs','jobResumePanel']) nodes[id]={innerHTML:'',textContent:''};
nodes.modal={classList:{contains:()=>open}};
const ctx={console,Set,crypto:{randomUUID:()=>`command-${++uid}`},
 localStorage:{getItem:k=>storage.get(k)||null,setItem:(k,v)=>storage.set(k,v),removeItem:k=>storage.delete(k)},
 $:id=>nodes[id],esc:v=>String(v??'').replace(/</g,'&lt;'),modalSheet(){},openModal(){open=true},closeModal(){open=false},toast(){},pickJob(id){picked++;pickedIds.push(id)},api:async()=>{if(missing)throw Error('missing');return {id:'new'}},
 post:async(path,body)=>{requests.push({path,body:JSON.stringify(body)});return response(path,body)}};
vm.createContext(ctx);vm.runInContext(fs.readFileSync(process.argv[1],'utf8'),ctx);
(async()=>{
const wait=text=>({kind:'wait',any:[`text="${text}", packageName="com.example.app"`]}),tap={kind:'tap',args:{x:1,y:2}},steps=[wait('Home'),tap,wait('Done')];
assert(ctx.recResumeSupported(steps,{}));
assert(ctx.jobResumeButton({id:'source',status:'failed',resume:{enabled:true}}).includes('jobResumeOpen'));
for(const kind of ['operation_uncertain','operation_unavailable'])
 assert.equal(ctx.jobResumeButton({id:'source',status:'failed',resume:{enabled:true},error_info:{kind}}),'',
   'unknown external outcome cannot offer continuation');
for(const resume of [{enabled:true,attempt_id:'child'}, {enabled:true,outcome:{coverage:'suffix'}}]) {
 assert.equal(ctx.jobResumeButton({id:'child',status:'failed',resume}),'','consumed continuation cannot offer another continuation');
}

assert(!ctx.recResumeSupported([wait('Home'),{kind:'click'},wait('Done')],{}));
assert(!ctx.recResumeSupported(steps,{name:'x'}));
assert(!ctx.recResumeSupported([wait('Home'),{...tap,retries:1},wait('Done')],{}));
assert(!ctx.recResumeSupported([wait('Home'),tap,{kind:'wait',any:['text="Done",packageName="other.app"']}],{}));
assert(!ctx.recResumeSupported([wait('Home'),tap,{kind:'wait',any:['textContains="Done",packageName="com.example.app"']}],{}));
const preview={eligible:true,source_job_id:'abc',scope:'screen',preview_revision:'revision1',boundary:1,skipped_steps:[{index:0,label:'<unsafe>'}],remaining_steps:[{index:1,label:'Tap'},{index:2,label:'Done'}]};
response=()=>preview;await ctx.jobResumeOpen('abc');
assert(nodes.jobResumePanel.innerHTML.includes('&lt;unsafe>'));
assert(nodes.jobResumePanel.innerHTML.includes('<details>'));assert(!nodes.mActs.innerHTML.includes('Закрыть'));
assert(nodes.jobResumePanel.innerHTML.includes('job-resume-plan'));
assert(nodes.jobResumePanel.innerHTML.includes('С шага 2'));
assert(nodes.jobResumePanel.innerHTML.includes('2 шага осталось'));
assert(nodes.jobResumePanel.innerHTML.includes('Подтверждено: 1 шаг'));
ctx.REC={steps:[{kind:'click'}],params:{}};assert.equal(ctx.recResumeOption({}),'');
response=()=>{assert(storage.size===1,'must persist BEFORE dispatch');throw Error('lost reply')};
await ctx.jobResumeSubmit();const original=requests.at(-1).body;
await ctx.jobResumeOpen('abc');
assert(nodes.mActs.innerHTML.includes('Проверить отправленную команду'));
await ctx.jobResumeSubmit();assert.equal(requests.at(-1).body,original);assert.equal(uid,1);
response=()=>({job_id:'new',source_job_id:'abc',attempt:{state:'claimed'}});await ctx.jobResumeSubmit();
await ctx.jobResumeOpen('abc');await ctx.jobResumeSubmit();assert.equal(requests.at(-1).body,original);assert.equal(uid,1);
// A failed/unknown receipt still has useful details when its job exists.
for(const state of ['unknown','failed']) {
 const before=picked;
 await ctx.jobResumeOpen('abc');response=()=>({job_id:'new',source_job_id:'abc',attempt:{state}});
 await ctx.jobResumeSubmit();assert.equal(picked,before+1);assert.equal(pickedIds.at(-1),'new');
 assert(!open);assert.equal(storage.size,1);assert.equal(requests.at(-1).body,original);
}
// Without a journal job, keep the actual outcome and never promise/open details.
missing=true;const alreadyPicked=picked;
for(const state of ['unknown','failed','claimed']) {
 await ctx.jobResumeOpen('abc');response=()=>({job_id:'new',source_job_id:'abc',attempt:{state}});
 await ctx.jobResumeSubmit();assert.equal(picked,alreadyPicked);assert(open);assert.equal(storage.size,1);
 assert(nodes.jobResumePanel.innerHTML.toLowerCase().includes('данные запуска недоступны'));
 if(state==='unknown')assert(nodes.jobResumePanel.innerHTML.includes('результат неизвестен'));
 if(state==='failed')assert(nodes.jobResumePanel.innerHTML.includes('остановилось со сбоем'));
 assert(!nodes.mActs.innerHTML.includes('Выполнить оставшиеся шаги'));
 assert.equal(requests.at(-1).body,original,'checking a receipt cannot create another command');
}
missing=false;
// A definitive rejection alone allows a new preview and command.
await ctx.jobResumeOpen('abc');response=()=>{const e=Error('stale preview');e.command_consumed=false;throw e};
await ctx.jobResumeSubmit();assert.equal(storage.size,0);assert(nodes.mActs.innerHTML.includes('Проверить телефон'));
response=()=>preview;await ctx.jobResumePreview();
let finish;response=()=>new Promise(r=>finish=r);const sending=ctx.jobResumeSubmit();const count=requests.length;
await ctx.jobResumeSubmit();assert.equal(requests.length,count,'double click must not send');
nodes.jobResumePanel={innerHTML:'another dialog'};finish({job_id:'new',source_job_id:'abc',attempt:{state:'claimed'}});await sending;
assert.equal(nodes.jobResumePanel.innerHTML,'another dialog');
// A late preview cannot overwrite the next modal.
let release;response=()=>new Promise(r=>release=r);const pending=ctx.jobResumeOpen('other');
nodes.jobResumePanel={innerHTML:'new dialog'};release({...preview,source_job_id:'other'});await pending;
assert.equal(nodes.jobResumePanel.innerHTML,'new dialog');
// Storage failure blocks all writes.
ctx.localStorage.getItem=()=>{throw Error('denied')};const before=requests.length;
await ctx.jobResumeOpen('blocked');await ctx.jobResumeSubmit();assert.equal(requests.length,before);
})().catch(e=>{console.error(e);process.exit(1)});
'''
    result = subprocess.run([require_node(), '-e', script, str(source)], capture_output=True, text=True)
    assert result.returncode == 0, result.stdout + result.stderr
