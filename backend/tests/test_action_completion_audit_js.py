"""Real JS handlers with controllable transport: late results must own their UI."""
import subprocess
from pathlib import Path

import pytest
from _node import require_node

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = r"""
const fs=require('fs'),vm=require('vm'),assert=require('assert');
const scenario=process.argv[1], root=process.argv[2];
const node=()=>({value:'x',checked:false,disabled:false,dataset:{},textContent:'untouched',innerHTML:'',scrollIntoView(){}});
const nodes={};
for(const id of ['vlmSaveBtn','vlmTestBtn','vlmStatus','vlmOn','vlmUrl','vlmModel','vlmKey','vlmJob','vlmDay','notifPkgs','notifText','notifOut','notifScanBtn','devOut','pkgList','shellInput','schForm','schScen','schName','schGroup','schTag','schFrom','schTo','schRuns','files']) nodes[id]=node();
nodes.notifPkgs.value='com.example';nodes.notifText.checked=false;
nodes.schScen.value='demo';nodes.schForm.querySelector=()=>null;
nodes.schForm.querySelectorAll=selector=>selector.includes('sch-days')?[{dataset:{day:'1'}}]:[];
nodes.schFrom.value='10:00';nodes.schTo.value='14:00';nodes.schRuns.value='1';
let opened=true,closed=0;
nodes.modal={classList:{contains:()=>opened}};
nodes.mBody={firstElementChild:{}};
const requests=[],toasts=[];
const transport=(url,opts)=>new Promise((resolve,reject)=>requests.push({url,opts,resolve,reject}));
const c={console,Set,Map,Date,URLSearchParams,encodeURIComponent,
 $:id=>nodes[id],S:{active:'phone-a',scenarios:[{key:'demo'}]},
 api:transport,post:(url,data)=>transport(url,{body:JSON.stringify(data)}),act:data=>transport('/act',data),appChoices:s=>transport('/apps/'+s),
 t:(k)=>k,esc:String,toast:(...a)=>toasts.push(a),toolsRegister(){},
 closeModal(){closed++;opened=false;},paramsRead:()=>({}),disableWithReason(){},
 document:{querySelectorAll:()=>[]},setInterval(){},clearInterval(){},window:{},
 armConfirm:()=>true};
vm.createContext(c);
for(const file of ['vlm','tool-notify','device-tools','schedule','files']) vm.runInContext(fs.readFileSync(root+'/frontend/js/'+file+'.js','utf8'),c);
c.vlmChipPaint=()=>{};c.loadSchedules=async()=>{};
const flush=async()=>{await Promise.resolve();await Promise.resolve();};
(async()=>{
 if(scenario.startsWith('vlm-')){
   const test=scenario.includes('test'),fn=test?'vlmTest':'vlmSave',id=test?'vlmTestBtn':'vlmSaveBtn';
   const a=c[fn]();
   if(scenario.endsWith('duplicate')){
     const b=c[fn]();assert.equal(requests.length,1,'same action submitted twice');
     requests[0].resolve({ok:true,reply:'ok'});await Promise.all([a,b]);
   }else if(scenario.endsWith('retry')){
     requests[0].reject(Error('offline'));await a;assert.equal(nodes[id].disabled,false);
     const b=c[fn]();assert.equal(requests.length,2);requests[1].resolve({ok:true});await b;
   }else if(scenario.endsWith('normal')){
     requests[0].resolve({ok:true,reply:'ok'});await a;
     if(test)assert.equal(nodes.vlmStatus.textContent,'vlm.svyaz_ok');
     else assert.equal(closed,1);
   }else{
     nodes[id]=node();nodes.vlmStatus=node();
     if(scenario.endsWith('reject'))requests[0].reject(Error('old error'));
     else requests[0].resolve({ok:true,reply:'old reply'});
     await a;assert.equal(closed,0,'old save closed the new dialog');
     assert.equal(nodes.vlmStatus.textContent,'untouched','old result changed new status');
   }
 }else if(scenario.startsWith('notify-')){
   const a=c.notifScan();
   if(scenario==='notify-duplicate'){
     const b=c.notifScan();assert.equal(requests.length,1,'duplicate scan writes settings twice');
     requests[0].resolve({packages:['com.example']});await flush();requests[1].resolve({});await Promise.all([a,b]);
   }else if(scenario==='notify-snapshot'){
     nodes.notifText.checked=true;requests[0].resolve({packages:['com.example']});await flush();
     assert.ok(requests[1].url.endsWith('&text=0'),'scan read changed privacy checkbox after await');
     requests[1].resolve({});await a;
   }else if(scenario==='notify-close'){
     delete nodes.notifText;delete nodes.notifOut;opened=false;
     requests[0].resolve({packages:['com.example']});await a;
     assert.equal(requests.length,1,'closed scan must not continue');
     assert.equal(toasts.length,0);
   }else{
     requests[0].reject(Error('offline'));await a;
     const b=c.notifScan();assert.equal(requests.length,2,'scan must unlock after failure');
     requests[1].resolve({packages:['com.example']});await flush();requests[2].resolve({});await b;
   }
 }else if(scenario.startsWith('diagnostic-')){
   const fn=scenario.split('-')[1];const a=c[fn]();
   if(scenario.endsWith('clear'))c.clearDevOut();
   else if(!scenario.endsWith('normal')) {nodes.devOut=node();nodes.pkgList=node();c.S.active='phone-b';}
   requests[0].resolve(fn==='loadPackages'?[{label:'A',package:'a'}]:fn==='runShell'?{output:'old'}:'old');await a;
   const expected=scenario.endsWith('normal')?(fn==='loadPackages'?'A — a':'old'):scenario.endsWith('clear')?'':'untouched';
   assert.equal(nodes.devOut.textContent,expected,'diagnostic output ownership');
   if(fn==='loadPackages'&&!scenario.endsWith('normal'))assert.equal(nodes.pkgList.innerHTML,'','stale package options applied');
 }else if(scenario.startsWith('schedule-')){
   const btn=node(),a=c.schSave(btn);
   if(scenario.endsWith('duplicate')){
     const b=c.schSave(btn);assert.equal(requests.length,1,'duplicate schedule creation');
     requests[0].resolve({});await Promise.all([a,b]);
   }else if(scenario.endsWith('normal')){requests[0].resolve({});await a;assert.equal(closed,1);}
   else{nodes.schForm=node();requests[0].resolve({});await a;assert.equal(closed,0,'saved schedule closed different dialog');}
 }else if(scenario.startsWith('mkdir-')){
   vm.runInContext("FILES.serial='phone-a';FILES.path='/sdcard/A';",c);
   c.S.active='phone-a';let submit,reopened=0;
   c.promptModal=(title,label,value,ok,callback)=>{submit=callback;nodes.mBody.firstElementChild={};};
   c.filesOpenAgain=()=>reopened++;
   c.filesMkdir();opened=false;const pending=submit('folder');
   if(scenario==='mkdir-other-dialog'){opened=true;nodes.mBody.firstElementChild={};}
   if(scenario==='mkdir-switch')c.S.active='phone-b';
   requests[0].resolve({});await pending;
   assert.equal(requests[0].url,'/api/devices/phone-a/fs/mkdir');
   assert.equal(JSON.parse(requests[0].opts.body).path,'/sdcard/A/folder');
   assert.equal(reopened,scenario==='mkdir-normal'?1:0,'mkdir reopened files over newer context');
 }else if(scenario.startsWith('delete-')){
   vm.runInContext("FILES.serial='phone-a';FILES.path='/sdcard/A';FILES.sel=new Set(['/sdcard/A/x']);",c);
   let refreshed=0;c.filesGo=async()=>refreshed++;
   const btn=node(),a=c.filesDelete(btn);
   if(scenario.endsWith('duplicate')){
     const b=c.filesDelete(btn);assert.equal(requests.length,1,'duplicate deletion');
     requests[0].resolve({failed:[],deleted:1});await Promise.all([a,b]);
   }else{
     nodes.files=node();vm.runInContext("FILES.serial='phone-b';FILES.path='/sdcard/B';",c);
     requests[0].resolve({failed:[],deleted:1});await a;
     assert.equal(refreshed,0,'old deletion refreshed new phone');
   }
 }
})().catch(e=>{console.error(e);process.exitCode=1});
"""


@pytest.mark.parametrize('scenario', [
    'vlm-save-late', 'vlm-save-reject', 'vlm-test-late', 'vlm-test-reject',
    'vlm-save-duplicate', 'vlm-test-duplicate', 'vlm-save-retry', 'vlm-test-retry',
    'vlm-save-normal', 'vlm-test-normal',
    'notify-duplicate', 'notify-snapshot', 'notify-close', 'notify-retry',
    'diagnostic-dumpUi-late', 'diagnostic-showLogcat-late',
    'diagnostic-runShell-late', 'diagnostic-loadPackages-late', 'diagnostic-dumpUi-clear',
    'diagnostic-dumpUi-normal', 'diagnostic-showLogcat-normal',
    'diagnostic-runShell-normal', 'diagnostic-loadPackages-normal', 'schedule-normal',
    'schedule-late', 'schedule-duplicate', 'delete-late', 'delete-duplicate',
    'mkdir-other-dialog', 'mkdir-switch', 'mkdir-normal',
])
def test_action_completion(scenario):
    result = subprocess.run([require_node(), '-e', SCRIPT, scenario, str(ROOT)], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
