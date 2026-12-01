"""UI state regressions: production functions with deferred transport, no devices."""
import json
import subprocess
from pathlib import Path

import pytest
from _node import require_node

JS = Path(__file__).resolve().parents[2] / "frontend" / "js"
HARNESS = r'''
const fs=require('fs'),vm=require('vm'),assert=require('assert');
const nodes={},calls=[];let opened=true;
function element(id='') {
 const el={id,textContent:'',value:'',dataset:{},disabled:false,hidden:false,isConnected:true,
 addEventListener(){},setAttribute(){},focus(){},classList:{contains:()=>opened,toggle(){}},children:{},
 querySelector(selector){return this.children[selector]||null}};
 Object.defineProperty(el,'innerHTML',{configurable:true,get(){return this.html||''},set(html){
  this.html=html;this.children={};this.firstElementChild={};
  for(const name of ['pult-app-q','pult-app-list','pult-app-status'])
   if(html.includes('class="'+name+'"'))this.children['.'+name]=element();
 }});
 return el;
}
const node=id=>nodes[id]||(nodes[id]=element(id));
const ctx={console,assert,Set,Map,Date,JSON,encodeURIComponent,addEventListener(){},
 setTimeout:()=>0,setInterval:()=>0,clearTimeout(){},clearInterval(){},
 $:node,t:(key,vars)=>key+(vars?.error||''),esc:String,recIcon:()=>'',setText:(el,text)=>{if(el)el.textContent=text},
 S:{active:'A',view:'device',scenarios:[],devices:[]},REC_APPS:{},
 document:{querySelectorAll:()=>[],querySelector:s=>node(s)},
 toolsRegister(){},toolsBackButton:()=>'',modalSheet(){},openModal(){opened=true},closeModal(){opened=false},toast(){},
 recApp:p=>p,appLabel:p=>p,schObstacleLabel:o=>({title:o.job}),
 api:(url,opts)=>new Promise((resolve,reject)=>calls.push({url,opts,resolve,reject}))};
ctx.post=(url,data)=>ctx.api(url,{body:JSON.stringify(data)});
ctx.window=ctx;vm.createContext(ctx);
for(const file of JSON.parse(process.argv[2])) vm.runInContext(fs.readFileSync(process.argv[1]+'/'+file,'utf8'),ctx);
const tick=async()=>{for(let i=0;i<5;i++)await Promise.resolve()};
function picker(initial='') {
 const box=element('app'),select=element(),input=element();nodes.app=box;box.dataset.value=initial;
 Object.defineProperty(select,'innerHTML',{get(){return this.html||''},set(html){
  this.html=html;const options=[...html.matchAll(/<option value="([^"]*)"([^>]*)>/g)];
  this.value=(options.find(o=>/\bselected\b/.test(o[2]))||options[0])?.[1]||'';
 }});
 box.children={select,input};ctx.apkList=async()=>[];return {box,select,input};
}
function reply(url,result,reject=false,index=0) {
 const call=calls.filter(c=>c.url===url)[index];assert(call,'missing request '+url);
 call[reject?'reject':'resolve'](result);
}
function appList(){return node('pultApps').querySelector('.pult-app-list')?.innerHTML||node('pultApps').innerHTML}
'''

CASES = {
    "manual_app_survives_late_list": (["apppick.js"], r'''
for(const initial of ['', 'com.original']) {
 const {select,input}=picker(initial);const before=calls.length;
 const pending=ctx.appPickFill('app');await tick();
 select.value='__other__';ctx.appPickChanged('app');input.value='com.manual';ctx.appPickChanged('app',true);
 calls[before].resolve([{package:'com.available',label:'Available'}]);await pending;
 assert.equal(ctx.appPickValue('app'),'com.manual');assert.equal(input.hidden,false);
 vm.runInContext('APP_PICK.byDevice={}',ctx);
}
'''),
    "replaced_app_field_ignores_old_response": (["apppick.js"], r'''
const old=picker();const pending=ctx.appPickFill('app');await tick();
const fresh=picker('com.fresh');old.box.isConnected=false;const html=old.select.innerHTML;
calls[0].resolve([{package:'com.old',label:'Old'}]);await pending;
assert.equal(old.select.innerHTML,html);assert.equal(fresh.select.innerHTML,'');
'''),
    "old_phone_failure_preserves_new_phone": (["pult.js"], r'''
const a=ctx.pultLoadApps('A');ctx.S.active='B';const b=ctx.pultLoadApps('B');
reply('/api/devices/B/packages',['com.b']);reply('/api/devices/B/packages?own=1',['com.b']);await b;
const shown=appList();assert(shown.includes('com.b'));
reply('/api/devices/A/packages',Error('A unavailable'),true);reply('/api/devices/A/packages?own=1',[]);await a;
assert.equal(appList(),shown);assert.equal(vm.runInContext('PULT.appsFor',ctx),'B');
'''),
    "returning_to_phone_keeps_latest_response": (["pult.js"], r'''
const old=ctx.pultLoadApps('A');ctx.S.active='B';const b=ctx.pultLoadApps('B');ctx.S.active='A';const fresh=ctx.pultLoadApps('A');
reply('/api/devices/A/packages',['com.new'],false,1);reply('/api/devices/A/packages?own=1',['com.new'],false,1);await fresh;
reply('/api/devices/A/packages',['com.old']);reply('/api/devices/A/packages?own=1',['com.old']);await old;
assert(appList().includes('com.new'));assert(!appList().includes('com.old'));
reply('/api/devices/B/packages',Error('B unavailable'),true);reply('/api/devices/B/packages?own=1',[]);await b;
assert(appList().includes('com.new'));
'''),
    "unknown_app_classification_is_visible_and_retryable": (["pult.js"], r'''
const p=ctx.pultLoadApps('A');reply('/api/devices/A/packages',['com.whatsapp']);reply('/api/devices/A/packages?own=1',Error('classify failed'),true);await p;
assert(appList().includes('com.whatsapp'),'unclassified apps must remain accessible');
assert.equal(node('#pultAppsSeg [data-n="own"]').textContent,'—');
const status=node('pultApps').querySelector('.pult-app-status');assert(status&&!status.hidden);
assert(/Не удалось/.test(status.innerHTML));assert(/pultLoadApps/.test(status.innerHTML));
const retry=ctx.pultLoadApps('A');reply('/api/devices/A/packages',['com.whatsapp'],false,1);reply('/api/devices/A/packages?own=1',['com.whatsapp'],false,1);await retry;
assert.equal(node('#pultAppsSeg [data-n="own"]').textContent,'1');assert.equal(node('pultApps').querySelector('.pult-app-status').hidden,true);
'''),
    "empty_list_does_not_hide_unknown_classification": (["pult.js"], r'''
const p=ctx.pultLoadApps('A');reply('/api/devices/A/packages',[]);reply('/api/devices/A/packages?own=1',Error('classify failed'),true);await p;
const status=node('pultApps').querySelector('.pult-app-status');assert(status&&!status.hidden);
assert(/Не удалось/.test(status.innerHTML));assert.equal(node('#pultAppsSeg [data-n="own"]').textContent,'—');
assert(!appList().includes('pult.svoih_prilozheniy_net'));assert(!appList().includes('pult.nichego_ne_nashlos'));
'''),
    "legitimate_empty_own_list_remains_known": (["pult.js"], r'''
const p=ctx.pultLoadApps('A');reply('/api/devices/A/packages',['com.android.settings']);reply('/api/devices/A/packages?own=1',[]);await p;
assert.equal(node('#pultAppsSeg [data-n="own"]').textContent,'0');
assert(!appList().includes('data-pkg="com.android.settings"'));
const status=node('pultApps').querySelector('.pult-app-status');assert(!status||status.hidden);
ctx.pultAppsTab('sys');assert(appList().includes('data-pkg="com.android.settings"'));
'''),
    "late_teaching_cannot_replace_tools": (["popups.js","tools.js"], r'''
vm.runInContext("POP.gaps=[{job:'old',file:'obstacle.json',texts:[],hits:1}]",ctx);
const pending=ctx.popTeachGap(0);ctx.toolsOpen();const html=node('mBody').innerHTML;
reply('/api/jobs/old',{serial:'A',device_name:'Old phone'});await pending;
assert.equal(node('mTitle').textContent,'tools.zagolovok');assert.equal(node('mBody').innerHTML,html);
'''),
    "cancelled_teaching_stays_closed": (["popups.js"], r'''
vm.runInContext("POP.gaps=[{job:'old',texts:[],hits:1}]",ctx);
const pending=ctx.popTeachGap(0);ctx.closeModal();reply('/api/jobs/old',Error('gone'),true);await pending;
assert.equal(opened,false);
'''),
    "latest_teaching_target_wins": (["popups.js"], r'''
vm.runInContext("POP.gaps=[{job:'old',texts:[],hits:1},{job:'new',texts:[],hits:1}]",ctx);
const old=ctx.popTeachGap(0),fresh=ctx.popTeachGap(1);
reply('/api/jobs/new',{serial:'B',device_name:'New phone'});await fresh;
const html=node('mBody').innerHTML;assert(html.includes('New phone'));
reply('/api/jobs/old',{serial:'A',device_name:'Old phone'});await old;assert.equal(node('mBody').innerHTML,html);
'''),
    "missing_job_still_allows_current_teaching": (["popups.js"], r'''
vm.runInContext("POP.gaps=[{job:'gone',texts:[],hits:1}]",ctx);
const pending=ctx.popTeachGap(0);reply('/api/jobs/gone',Error('not found'),true);await pending;
assert(opened);assert(node('mBody').innerHTML.includes('popNew('));
'''),
    "teaching_uses_global_close_without_duplicate_cancel": (["popups.js"], r'''
vm.runInContext("POP.gaps=[{job:'old',texts:[],hits:1}]",ctx);
const pending=ctx.popTeachGap(0);assert.equal(node('mActs').innerHTML,'');
reply('/api/jobs/old',{serial:'A',device_name:'Old phone'});await pending;
assert.equal(node('mActs').innerHTML,'');
'''),
    "ignore_uses_presented_obstacle_after_reorder": (["popups.js"], r'''
ctx.esc=s=>String(s).replace(/"/g,'&quot;');
vm.runInContext("POP.gaps=[{job:'shown',file:'obstacle.json',texts:[],hits:1}]",ctx);
const pending=ctx.popTeachGap(0);reply('/api/jobs/shown',{serial:'A',device_name:'Phone'});await pending;
const handler=[...node('mBody').innerHTML.matchAll(/onclick="([^"]*)"/g)].map(m=>m[1]).find(s=>s.includes('popIgnoreGap')).replace(/&quot;/g,'"');
vm.runInContext("POP.gaps=[{job:'different',file:'another.json',texts:[],hits:1}]",ctx);
const ignoring=vm.runInContext(handler,ctx);assert.deepEqual(JSON.parse(calls.at(-1).opts.body),{job:'shown',file:'obstacle.json'});
reply('/api/detours/obstacles/ignore',{});await ignoring;assert.equal(opened,false);
'''),
    "late_ignore_keeps_new_dialog_open": (["popups.js","tools.js"], r'''
ctx.esc=s=>String(s).replace(/"/g,'&quot;');
vm.runInContext("POP.gaps=[{job:'shown',file:'obstacle.json',texts:[],hits:1}]",ctx);
const pending=ctx.popTeachGap(0);reply('/api/jobs/shown',{serial:'A',device_name:'Phone'});await pending;
const handler=[...node('mBody').innerHTML.matchAll(/onclick="([^"]*)"/g)].map(m=>m[1]).find(s=>s.includes('popIgnoreGap')).replace(/&quot;/g,'"');
const ignoring=vm.runInContext(handler,ctx);ctx.toolsOpen();const html=node('mBody').innerHTML;
reply('/api/detours/obstacles/ignore',{});await ignoring;assert.equal(opened,true);assert.equal(node('mBody').innerHTML,html);
'''),
    "notification_scan_without_phones_is_not_empty_success": (["tool-notify.js"], r'''
node('notifPkgs').value='';const p=ctx.notifScan();reply('/api/notifications/watch',{packages:[]});await tick();
reply('/api/notifications?packages=&text=0',{});await p;
assert(!node('notifOut').innerHTML.includes('Новых уведомлений нет'));
assert(/Нет телефонов в сети/.test(node('notifOut').innerHTML));assert.equal(node('notifScanBtn').disabled,false);
'''),
    "notification_scan_empty_success_and_errors_remain_distinct": (["tool-notify.js"], r'''
node('notifPkgs').value='';const empty=ctx.notifScan();reply('/api/notifications/watch',{packages:[]});await tick();
reply('/api/notifications?packages=&text=0',{A:{name:'A',count:0,items:[]}});await empty;
assert(node('notifOut').innerHTML.includes('Новых уведомлений нет'));
const failed=ctx.notifScan();reply('/api/notifications/watch',{packages:[]},false,1);await tick();
reply('/api/notifications?packages=&text=0',{A:{name:'A',count:0,items:[],error:'cannot scan'}},false,1);await failed;
assert(node('notifOut').innerHTML.includes('cannot scan'));assert(!node('notifOut').innerHTML.includes('Новых уведомлений нет'));
'''),
}

REOPEN_BODY = r'''
ctx.S.devices=[{serial:'A',name:'A',online:true},{serial:'B',name:'B',online:false}];
ctx.REC={steps:[]};ctx.pultTagsRender=()=>{};ctx.pultRecRestore=()=>{};ctx.pultCommands=()=>{};ctx.heldHere=()=>false;
node('btnRecBegin').children.span=element();
const pending=ctx.pultLoadApps('A');
ctx.S.active=leave==='closed'?null:'B';
if(leave==='offline')ctx.pultRender();
node('pultApps').innerHTML='inactive phone UI';
reply('/api/devices/A/packages',fail?Error('A unavailable'):['com.returned'],fail);
reply('/api/devices/A/packages?own=1',['com.returned']);await pending;
assert.equal(node('pultApps').innerHTML,'inactive phone UI','settled request must not paint after leave');
ctx.S.active='A';ctx.pultRender();
if(fail) {
 assert.equal(calls.filter(c=>c.url==='/api/devices/A/packages').length,2,'reopen must retry after failure');
 reply('/api/devices/A/packages',['com.returned'],false,1);reply('/api/devices/A/packages?own=1',['com.returned'],false,1);await tick();
} else {
 assert.equal(calls.filter(c=>c.url==='/api/devices/A/packages').length,1,'successful response may populate the cache after leave');
}
assert(appList().includes('data-pkg="com.returned"'),'reopen must replace skeleton with apps');
assert.equal(vm.runInContext('PULT.appsFor',ctx),'A');
'''
for _leave in ("closed", "offline"):
    for _outcome in ("success", "error"):
        CASES[f"reopen_after_{_leave}_phone_{_outcome}"] = (
            ["pult.js"],
            f"const leave={json.dumps(_leave)},fail={str(_outcome == 'error').lower()};\n" + REOPEN_BODY,
        )


@pytest.mark.parametrize("name", CASES)
def test_remaining_ui_state(name):
    files, body = CASES[name]
    script = HARNESS + "\n(async()=>{" + body + "\nconsole.log('completed')})().catch(e=>{console.error(e);process.exitCode=1});"
    result = subprocess.run([require_node(), "-e", script, str(JS), json.dumps(files)], capture_output=True, text=True, timeout=15)
    assert result.returncode == 0, result.stdout + result.stderr
    assert result.stdout.strip().endswith("completed"), "async case did not finish"
