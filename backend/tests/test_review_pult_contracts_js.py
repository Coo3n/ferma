"""Independent review: notification retention/errors and raw backup contracts.

No browser, network, ADB, or production data; executes shipped JS in a Node VM.
"""
import subprocess
from pathlib import Path

import pytest
from _node import require_node

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = r"""
const fs=require('fs'),vm=require('vm'),assert=require('assert');
const scenario=process.argv[1],root=process.argv[2],calls=[];
const nodes={};
function node(){return {value:'',checked:false,disabled:false,dataset:{},textContent:'',
 classList:{contains:()=>true,remove(){},add(){}},querySelector(){return null},
 firstElementChild:{},_html:'',set innerHTML(v){this._html=v;this.firstElementChild={}},get innerHTML(){return this._html}}}
for(const id of ['modal','mTitle','mBody','mActs','notifPkgs','notifText','notifOut',
 'notifScanBtn','backupInfo','backupRestoreBtn','backupRestoreSc','backupRestoreKey'])nodes[id]=node();
let checked=[];
const c={console,Set,Promise,JSON,Object,toolsRegister(){},$:id=>nodes[id],
 document:{querySelectorAll:()=>checked},S:{devices:[{serial:'mock',online:true}]},
 t:k=>k,esc:String,appLabel:p=>p,appDistinct:a=>a,toolsBackButton:()=>'',modalSheet(){},openModal(){},
 toast(){},armConfirm:()=>true};
c.api=async(url,opt={})=>{
 calls.push({url,...opt});
 if(url==='/api/notifications/watch'){
  if(opt.method==='PUT')return JSON.parse(opt.body);
  if(scenario==='watch-read-failure')throw Error('watch unavailable');
  return {packages:['com.saved.app']};
 }
 if(url.startsWith('/api/bulk/packages'))return {apps:[]};
 if(url.startsWith('/api/notifications?'))return scenario==='scan-errors'
  ?{mock:{name:'Phone',count:0,items:[],error:'adb timeout'}}:{};
 if(url==='/api/backup/inspect')return {files:['accounts.json'],scenarios:2,has_adb_key:true};
 if(url.startsWith('/api/backup/restore'))return {restored:['accounts.json'],skipped:[]};
 throw Error('unexpected '+url);
};
vm.createContext(c);
vm.runInContext(fs.readFileSync(root+'/frontend/js/'+(scenario.startsWith('backup')?'tool-backup.js':'tool-notify.js'),'utf8'),c);
(async()=>{
 if(scenario==='watch-read-failure'){
  await c.notifOpen();await c.notifScan();
  assert.equal(calls.filter(x=>x.method==='PUT').length,0,
   'failed GET watch must not silently overwrite persisted selection with []');
 }else if(scenario==='scan-errors'){
  await c.notifScan();
  const rendered=nodes.notifOut.innerHTML+nodes.notifOut.textContent;
  assert.match(rendered,/adb timeout/,'backend per-phone scan errors must be visible');
  assert.ok(!nodes.notifOut.innerHTML.includes('Новых уведомлений нет.'),'failed scan is not empty success');
 }else if(scenario==='watch-roundtrip'){
  checked=[{value:'com.saved.app',dataset:{label:'Saved'}}];
  nodes.notifPkgs.value='com.unknown.app\ncom.saved.app';await c.notifScan();
  assert.deepEqual(JSON.parse(calls[0].body),{packages:['com.saved.app','com.unknown.app']});
  assert.equal(calls[1].url,'/api/notifications?packages=com.saved.app%2Ccom.unknown.app&text=0');
 }else if(scenario==='watch-empty-all'){
  await c.notifScan();assert.deepEqual(JSON.parse(calls[0].body),{packages:[]});
  assert.equal(calls[1].url,'/api/notifications?packages=&text=0');
 }else{
  const file={name:'mock.zip',bytes:'raw zip body'};
  nodes.backupRestoreSc.checked=scenario==='backup-opt-in';
  nodes.backupRestoreKey.checked=scenario==='backup-opt-in';
  await c.backupPick(file);await c.backupRestore({currentTarget:nodes.backupRestoreBtn});
  assert.equal(calls[0].body,file,'inspect receives raw archive');
  const restore=calls[1];assert.equal(restore.body,file,'restore receives inspected raw archive');
  const flag=scenario==='backup-opt-in'?1:0;
  assert.equal(restore.url,`/api/backup/restore?adb_key=${flag}&scenarios=${flag}`);
  assert.equal(restore.method,'POST');
 }
})().catch(e=>{console.error(e);process.exitCode=1});
"""


@pytest.mark.parametrize('scenario', [
    'watch-read-failure', 'scan-errors', 'watch-roundtrip', 'watch-empty-all',
    'backup-default', 'backup-opt-in',
])
def test_review_pult_contract(scenario):
    result = subprocess.run(
        [require_node(), '-e', SCRIPT, scenario, str(ROOT)],
        capture_output=True, text=True,
    )
    assert result.returncode == 0, result.stderr


GESTURES = r"""
const fs=require('fs'),vm=require('vm'),assert=require('assert');
const mode=process.argv[1],actions=[],pending=new Map();let clock=0,next=0,capture=null;
function emitter(){const listeners={};return {addEventListener:(k,f)=>(listeners[k]??=[]).push(f),emit(k,e){for(const f of listeners[k]||[])f(e)}}}
const win=emitter(),doc=emitter(),stage=emitter();
const screen={getBoundingClientRect:()=>({left:100,top:200,width:400,height:800})};
Object.assign(stage,{getBoundingClientRect:screen.getBoundingClientRect,setPointerCapture:id=>capture=id,
 hasPointerCapture:id=>capture===id,releasePointerCapture:()=>capture=null});
doc.querySelector=()=>stage;doc.hidden=false;let modal=false;
const c={window:win,document:doc,S:{view:'device',active:'original'},Set,Math,Promise,Date:{now:()=>clock},
 $:id=>id==='screen'?screen:{classList:{contains:()=>modal}},
 setTimeout:f=>{pending.set(++next,f);return next},clearTimeout:id=>pending.delete(id),
 canInteract:()=>true,activeOffline:()=>false,offerScrcpy(){},
 act:p=>{actions.push({serial:c.S.active,...p})},gestureTrailStart:()=>({remove(){}}),
 gestureTrailMove(){},gestureTrailEnd(){},tapRipple(){}};
vm.createContext(c);const src=fs.readFileSync(process.argv[2]+'/frontend/js/screen.js','utf8');
vm.runInContext(src.slice(src.indexOf('const LONG_TAP_MS'),src.indexOf('const SWIPE_MAX_DURATION')+src.slice(src.indexOf('const SWIPE_MAX_DURATION')).indexOf(';')+1)+
 src.slice(src.indexOf('(function initGestures()'),src.indexOf('/* ------------------------------------------------------------ живая клавиатура')),c);
function event(type,extra={}){const e={pointerId:10,isPrimary:true,button:0,target:{id:'screen'},clientX:200,clientY:400,preventDefault(){},...extra};win.emit(type,e);if(type==='pointerdown')stage.emit(type,e)}
event('pointerdown');
if(mode==='tap'){event('pointerup');assert.deepEqual(actions,[{serial:'original',type:'tap',x:.25,y:.25}])}
else if(mode==='swipe-clamped'){clock=3000;event('pointermove',{clientX:900,clientY:1500});event('pointerup',{clientX:900,clientY:1500});assert.deepEqual(actions,[{serial:'original',type:'swipe',x1:.25,y1:.25,x2:1,y2:1,duration:.8}])}
else if(mode==='long'){clock=600;for(const f of [...pending.values()])f();event('pointerup');assert.deepEqual(actions,[{serial:'original',type:'long_tap',x:.25,y:.25,duration:.8}])}
else{
 if(mode==='cancel')event('pointercancel');
 if(mode==='multitouch')event('pointerdown',{pointerId:11,isPrimary:false});
 if(mode==='switch')c.S.active='different';
 if(mode==='hidden')doc.hidden=true;
 if(mode==='modal')modal=true;
 for(const f of [...pending.values()])f();event('pointerup');
 assert.deepEqual(actions,[],'cancelled gesture must never send action to any phone');
}
assert.equal(capture,null,'pointer capture must be released');
"""


@pytest.mark.parametrize('mode', [
    'tap', 'swipe-clamped', 'long', 'cancel', 'multitouch', 'switch', 'hidden', 'modal',
])
def test_review_pointer_payload_contract(mode):
    result = subprocess.run(
        [require_node(), '-e', GESTURES, mode, str(ROOT)],
        capture_output=True, text=True,
    )
    assert result.returncode == 0, result.stderr
