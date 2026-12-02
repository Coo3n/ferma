"""A refused continuation keeps an exact, read-only route to its phone."""
from pathlib import Path
import subprocess
from _node import require_node


def test_refused_resume_phone_route_and_stale_ownership():
    source = Path(__file__).resolve().parents[2] / 'frontend/js/resume-ui.js'
    script = r'''
const assert=require('assert/strict'),vm=require('vm'),fs=require('fs');
const nodes={},requests=[],opened=[],storage=new Map();let modal=true;
for(const id of ['mTitle','mBody','mActs','jobResumePanel'])nodes[id]={innerHTML:'',textContent:''};
nodes.modal={classList:{contains:()=>modal}};
nodes.pult={prepend:n=>{nodes[n.id]=n}};
const source={id:'source',serial:'phone-A',scenario_key:'scenario',execution_bundle_revision:'v1',status:'failed',resume:{enabled:true}};
const ctx={console,Set,S:{job:'source',active:'phone-B',view:'jobs',jobs:[{...source,id:'other',serial:'phone-B'},source]},
 document:{createElement:()=>({hidden:false,focus(){this.focused=true},addEventListener(k,fn){this[k]=fn}})},
 $:id=>nodes[id],esc:v=>String(v??'').replace(/</g,'&lt;'),modalSheet(){},openModal(){modal=true},closeModal(){modal=false},
 openDevice(serial){opened.push(serial);ctx.S.active=serial;ctx.S.view='device';ctx.jobResumePhoneReturnSync()},
 showView(view){ctx.S.view=view},toast(){},
 localStorage:{getItem:k=>storage.get(k)||null},
 api:url=>new Promise((resolve,reject)=>requests.push({url,resolve,reject})),
 post:async url=>{requests.push({url,method:'POST'});return {source_job_id:'source',eligible:false,reason:'Контрольный экран отсутствует или неоднозначен.'}}};
vm.createContext(ctx);vm.runInContext(fs.readFileSync(process.argv[1],'utf8'),ctx);
async function open(){ctx.S.job='source';ctx.S.jobs=[source];await ctx.jobResumeOpen('source')}
(async()=>{
 await open();assert(nodes.mActs.innerHTML.includes('Открыть этот телефон'),'refusal needs the exact-phone route');
 let moving=ctx.jobResumeOpenPhone();let request=requests.at(-1);
 assert.equal(request.url,'/api/jobs/source');assert.equal(request.method,undefined);
 request.resolve({...source,id:'wrong'});await moving;assert.deepEqual(opened,[],'mismatched server ID must not navigate');
 assert(nodes.jobResumePanel.innerHTML.includes('Данные исходного запуска изменились'));
 for(const change of [{serial:'phone-B'},{status:'passed'},{execution_bundle_revision:'v2'}]){
   await open();moving=ctx.jobResumeOpenPhone();requests.at(-1).resolve({...source,...change});await moving;assert.deepEqual(opened,[]);
 }
 await open();moving=ctx.jobResumeOpenPhone();ctx.S.job='other';requests.at(-1).resolve(source);await moving;
 assert.deepEqual(opened,[],'late GET cannot navigate after choosing another job');
 await open();moving=ctx.jobResumeOpenPhone();modal=false;requests.at(-1).resolve(source);await moving;
 assert.deepEqual(opened,[],'late GET cannot navigate after closing the dialog');
 await open();moving=ctx.jobResumeOpenPhone();ctx.S.active='another-phone';requests.at(-1).resolve(source);await moving;
 assert.deepEqual(opened,[],'late GET cannot navigate after changing phone');
 await open();moving=ctx.jobResumeOpenPhone();requests.at(-1).resolve(source);await moving;
 assert.deepEqual(opened,['phone-A']);assert.equal(ctx.S.view,'device');
 assert(!nodes.jobResumePhoneReturn.hidden);assert(nodes.jobResumePhoneReturn.textContent.includes('Вернуться к проверке'));
 // Leaving a batch loads a bounded recent list; omission is not deletion.
 ctx.S.jobs=[];ctx.jobResumePhoneReturnSync();assert(!nodes.jobResumePhoneReturn.hidden,'recent-list omission must retain exact return context');
 const before=requests.length;await ctx.jobResumeReturnToCheck();
 assert.equal(requests.length,before,'return must not automatically probe or resume');
 assert(modal);assert(nodes.jobResumePanel.innerHTML.includes('Контрольный экран отсутствует'));
 assert(nodes.mActs.innerHTML.includes('Проверить телефон'));
 assert(nodes.mActs.innerHTML.includes('Открыть этот телефон'),'confirmed source survives the return when absent from the recent list');
 assert(nodes.jobResumePhoneReturn.hidden);
 // New source/device invalidates the return context, including a stale button handler.
 for(const change of [{job:'other'},{active:'phone-B'}]){
   await open();moving=ctx.jobResumeOpenPhone();requests.at(-1).resolve(source);await moving;
   Object.assign(ctx.S,change);ctx.jobResumePhoneReturnSync();assert(nodes.jobResumePhoneReturn.hidden);
   const count=requests.length;await ctx.jobResumeReturnToCheck();assert.equal(requests.length,count);assert(!modal);
 }
 ctx.S.jobs=[];ctx.S.job='source';await ctx.jobResumeOpen('source');
 assert(!nodes.mActs.innerHTML.includes('Открыть этот телефон'));
 assert(nodes.jobResumePanel.innerHTML.includes('Телефон исходного запуска не подтверждён'));
 const count=requests.length;await ctx.jobResumeOpenPhone();assert.equal(requests.length,count);
 assert(requests.every(r=>!r.method||r.url.endsWith('/resume-preview')),'never submit continuation while navigating');
})().catch(e=>{console.error(e);process.exitCode=1});
'''
    result = subprocess.run([require_node(), '-e', script, str(source)], capture_output=True, text=True)
    assert result.returncode == 0, result.stdout + result.stderr
