"""Real JS handlers with controllable transport: late results must own their UI."""
import subprocess
from pathlib import Path

import pytest
from _node import require_node

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = r"""
const fs=require('fs'),vm=require('vm'),assert=require('assert');
const scenario=process.argv[1], root=process.argv[2];
const node=()=>{const classes=new Set(),label={textContent:''};return {value:'x',checked:false,disabled:false,dataset:{},textContent:'untouched',innerHTML:'',scrollIntoView(){},
 attrs:{},setAttribute(k,v){this.attrs[k]=String(v)},removeAttribute(k){delete this.attrs[k]},focus(){this.focused=true},
 querySelector:()=>label,classList:{add:x=>classes.add(x),remove:x=>classes.delete(x),contains:x=>classes.has(x),toggle:(x,on)=>on?classes.add(x):classes.delete(x)}};};
const nodes={};
for(const id of ['notifPkgs','notifText','notifOut','notifScanBtn','devOut','pkgSelect','devAppsStatus','devAppsReload','shellInput','schForm','schScen','schName','schGroup','schTag','schFrom','schTo','schRuns','files']) nodes[id]=node();
nodes.notifPkgs.value='com.example';nodes.notifText.checked=false;
nodes.schScen.value='demo';
nodes.schForm.querySelector=selector=>selector.includes('sch-kind') && scenario!=='schedule-no-target'?{dataset:{kind:'serials'}}:null;
nodes.schForm.querySelectorAll=selector=>selector.includes('sch-days')?[{dataset:{day:'1'}}]:selector.includes('schPhones')?[{value:'phone-a'}]:[];
nodes.schFrom.value='10:00';nodes.schTo.value='14:00';nodes.schRuns.value='1';
let opened=true,closed=0;
nodes.modal={classList:{contains:()=>opened}};
nodes.mBody={firstElementChild:{}};
const requests=[],toasts=[];
const timers=new Map();let timerId=0;
const transport=(url,opts)=>new Promise((resolve,reject)=>requests.push({url,opts,resolve,reject}));
const c={console,Set,Map,Date,URLSearchParams,encodeURIComponent,
 $:id=>nodes[id],S:{active:'phone-a',scenarios:[{key:'demo'}]},
 api:transport,post:(url,data)=>transport(url,{body:JSON.stringify(data)}),act:data=>transport('/act',data),appChoices:s=>transport('/apps/'+s),
 t:(k)=>k,esc:String,appLabel:String,toast:(...a)=>toasts.push(a),toolsRegister(){},
 closeModal(){closed++;opened=false;},paramsRead:()=>({}),disableWithReason(){},
 document:{querySelectorAll:()=>[]},setText:(el,text)=>{if(el)el.textContent=text;},
 setTimeout(fn){timers.set(++timerId,fn);return timerId;},clearTimeout(id){timers.delete(id);},setInterval(){},clearInterval(){},window:{},
 armConfirm:()=>true};
vm.createContext(c);
for(const file of ['tool-notify','device-tools','schedule','files']) vm.runInContext(fs.readFileSync(root+'/frontend/js/'+file+'.js','utf8'),c);
c.loadSchedules=async()=>{};
const flush=async()=>{await Promise.resolve();await Promise.resolve();};
if(scenario.startsWith('files-')||scenario.startsWith('delete-')){
 const core=fs.readFileSync(root+'/frontend/js/core.js','utf8');
 vm.runInContext(core.slice(core.indexOf('function armConfirm('),core.indexOf('/* action —')),c);
}
(async()=>{
 if(scenario.startsWith('notify-')){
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
   else if(!scenario.endsWith('normal')) {nodes.devOut=node();nodes.pkgSelect=node();c.S.active='phone-b';}
   requests[0].resolve(fn==='loadPackages'?[{label:'A',package:'a'}]:fn==='runShell'?{output:'old'}:'old');await a;
   const expected=fn==='loadPackages'?'untouched':scenario.endsWith('normal')?'old':scenario.endsWith('clear')?'':'untouched';
   assert.equal(nodes.devOut.textContent,expected,'diagnostic output ownership');
   if(fn==='loadPackages'){
     assert.equal(requests[0].url,'/api/devices/phone-a/apps','installed list must come from this phone');
     if(scenario.endsWith('normal'))assert.ok(nodes.pkgSelect.innerHTML.includes('>A</option>'));
     else assert.equal(nodes.pkgSelect.innerHTML,'','stale package options applied');
   }
 }else if(scenario==='tools-modes-and-selection'){
   nodes.devTools=node();nodes.devTools.dataset={serial:'phone-a',mode:'app'};
   for(const mode of ['app','url','diagnostics']){nodes['devTab-'+mode]=node();nodes['devPanel-'+mode]=node();}
   c.devToolsMode('url');
   assert.equal(nodes['devPanel-app'].hidden,true);assert.equal(nodes['devPanel-url'].hidden,false);
   assert.equal(nodes['devTab-url'].attrs['aria-selected'],'true');
   c.devToolsTabKey({key:'ArrowRight',preventDefault(){}});
   assert.equal(nodes.devTools.dataset.mode,'diagnostics');assert.equal(nodes['devTab-diagnostics'].focused,true);
   nodes.devManual={open:false};nodes.pkgInput={value:'com.manual'};nodes.pkgSelect.value='com.selected';
   assert.equal(c.packageField(),'com.selected');nodes.devManual.open=true;assert.equal(c.packageField(),'com.manual');
   nodes.devOutput=node();c.devOut('');assert.equal(nodes.devOutput.hidden,true);
   c.devOut('result');assert.equal(nodes.devOutput.hidden,false);c.clearDevOut();assert.equal(nodes.devOutput.hidden,true);
 }else if(scenario==='tools-launch-duplicate-late'){
   nodes.devTools=node();nodes.devTools.dataset={serial:'phone-a',mode:'app'};
   for(const id of ['devLaunch','devStop','devAppFeedback','pkgInput','urlInput','devDiagnosticKind','devOpenUrl','devDiagnosticRun'])nodes[id]=node();
   nodes.devManual={open:false};nodes.pkgSelect.value='com.selected';nodes.pkgSelect._loaded=true;
   const first=c.launchPkg();c.launchPkg();assert.equal(requests.length,1,'duplicate app launch');
   assert.equal(requests[0].opts.package,'com.selected');assert.equal(nodes.devLaunch.disabled,true);
   nodes.devTools=node();nodes.devTools.dataset={serial:'phone-b',mode:'app'};c.S.active='phone-b';
   nodes.devAppFeedback=node();requests[0].resolve({ok:true});await first;
   assert.equal(nodes.devAppFeedback.textContent,'untouched','late app completion touched another dialog');
 }else if(scenario==='tools-apps-failure-retry'){
   const first=c.loadPackages();requests[0].reject(Error('apps failed'));await flush();
   assert.ok(requests[1].url.endsWith('/packages'));requests[1].reject(Error('offline'));await first;
   assert.equal(nodes.devAppsReload.disabled,false);assert.equal(nodes.pkgSelect.disabled,true);
   assert.ok(nodes.devAppsStatus.textContent.includes('offline'));
   const retry=c.loadPackages();requests[2].resolve([{package:'com.retry',label:'Retry'}]);await retry;
   assert.equal(nodes.pkgSelect.disabled,false);assert.equal(nodes.devAppsStatus.hidden,true);
 }else if(scenario.startsWith('schedule-')){
   const btn=node(),a=c.schSave(btn);
   if(scenario==='schedule-no-target'){
     await a;assert.equal(requests.length,0,'missing scope must never expand to all phones');assert.ok(toasts.length);console.log('DONE');return;
   }
   const data=JSON.parse(requests[0].opts.body);
   assert.strictEqual(data.enabled,false,'new schedule starts disabled');
   assert.deepStrictEqual(data.target,{kind:'serials',value:['phone-a']});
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
 }else if(scenario.startsWith('files-')){
   nodes.filesGet=node();nodes.filesDel=node();nodes.filesList=node();
   c.disableWithReason=(el,disabled)=>el.disabled=disabled;c.emptyBig=()=>'';
   vm.runInContext("FILES.serial='phone-a';FILES.path='/sdcard/A';FILES.items=[{path:'/sdcard/A/x',name:'x',size:1},{path:'/sdcard/A/y',name:'y',size:1}];FILES.shown=200;FILES.sel=new Set(['/sdcard/A/x']);",c);
   c.filesRender();
   if(scenario==='files-navigation-clears-selection'){
     const downloads=[];c.pultDownload=url=>downloads.push(url);
     const previousRequest=vm.runInContext('filesRequest',c);
     const navigation=c.filesGo('/sdcard/B');
     assert(!nodes.files.innerHTML.includes('filesToggle(0'),'old rows must stop being interactive before the response');
     assert(nodes.filesGet.disabled&&nodes.filesDel.disabled,'pending listing disables actions immediately');
     c.filesToggle(0);c.filesAll();c.filesClick(0);c.filesDownload();await c.filesDelete(nodes.filesDel);
     assert.equal(requests.length,1);assert.equal(downloads.length,0);
     requests[0].resolve({path:'/sdcard/B',parent:'/sdcard',items:[{path:'/sdcard/B/z',name:'z',size:1}],total:1});await navigation;
     c.filesToggle(0,previousRequest);
     assert.equal(vm.runInContext('FILES.sel.size',c),0,'previous folder selection cannot survive navigation');
     c.filesDownload();await c.filesDelete(nodes.filesDel);assert.equal(downloads.length,0);assert.equal(requests.length,1);
     vm.runInContext("FILES.sel.add('/sdcard/A/x')",c);c.filesDownload();await c.filesDelete(nodes.filesDel);
     assert.equal(downloads.length,0);assert.equal(requests.length,1,'paths absent from the listing are never submitted');
     c.filesToggle(0);c.filesDownload();assert.equal(downloads[0],'/api/devices/phone-a/fs/download?path=%2Fsdcard%2FB%2Fz');
   }else{
     await c.filesDelete(nodes.filesDel);assert.equal(requests.length,0);
     c.filesToggle(0);c.filesToggle(1);
     assert(!nodes.filesDel.dataset.armed,'selection change clears old confirmation');
     assert.equal(timers.size,0,'old confirmation timer cannot alter a new selection');
     await c.filesDelete(nodes.filesDel);assert.equal(requests.length,0,'new selection requires its own first click');
     const deletion=c.filesDelete(nodes.filesDel);assert.equal(requests.length,1);
     assert.deepEqual(JSON.parse(requests[0].opts.body).paths,['/sdcard/A/y']);
     c.filesToggle(0);await c.filesDelete(nodes.filesDel);assert.equal(requests.length,1,'selection change cannot unlock pending deletion');
     nodes.files=node();requests[0].resolve({failed:[],deleted:1});await deletion;
   }
 }else if(scenario.startsWith('delete-')){
   vm.runInContext("FILES.serial='phone-a';FILES.path='/sdcard/A';FILES.items=[{path:'/sdcard/A/x',name:'x'}];FILES.sel=new Set(['/sdcard/A/x']);",c);
   let refreshed=0;c.filesGo=async()=>refreshed++;
   const btn=nodes.filesDel=node();await c.filesDelete(btn);const a=c.filesDelete(btn);
   if(scenario.endsWith('duplicate')){
     const b=c.filesDelete(btn);assert.equal(requests.length,1,'duplicate deletion');
     requests[0].resolve({failed:[],deleted:1});await Promise.all([a,b]);
   }else{
     nodes.files=node();vm.runInContext("FILES.serial='phone-b';FILES.path='/sdcard/B';",c);
     requests[0].resolve({failed:[],deleted:1});await a;
     assert.equal(refreshed,0,'old deletion refreshed new phone');
   }
 }
 console.log('DONE');
})().catch(e=>{console.error(e);process.exitCode=1});
"""


@pytest.mark.parametrize('scenario', [
    'notify-duplicate', 'notify-snapshot', 'notify-close', 'notify-retry',
    'diagnostic-dumpUi-late', 'diagnostic-showLogcat-late',
    'diagnostic-runShell-late', 'diagnostic-loadPackages-late', 'diagnostic-dumpUi-clear',
    'diagnostic-dumpUi-normal', 'diagnostic-showLogcat-normal',
    'diagnostic-runShell-normal', 'diagnostic-loadPackages-normal', 'schedule-normal',
    'schedule-late', 'schedule-duplicate', 'schedule-no-target', 'delete-late', 'delete-duplicate',
    'mkdir-other-dialog', 'mkdir-switch', 'mkdir-normal',
    'files-navigation-clears-selection', 'files-selection-requires-new-confirmation',
    'tools-modes-and-selection', 'tools-launch-duplicate-late', 'tools-apps-failure-retry',
])
def test_action_completion(scenario):
    result = subprocess.run([require_node(), '-e', SCRIPT, scenario, str(ROOT)], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    assert 'DONE' in result.stdout, 'Test did not finish (unresolved promise)'
