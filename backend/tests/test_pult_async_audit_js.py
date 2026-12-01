"""Clipboard and recording must stay bound to the phone selected at initiation."""
import subprocess
from pathlib import Path
import pytest
from _node import require_node

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = r"""
const fs=require('fs'),vm=require('vm'),assert=require('assert');
const scenario=process.argv[1],requests=[],actions=[],timers=new Set();let timer=0,clipResolve;
const span={textContent:''},classes=new Set();
const btn={disabled:false,classList:{add:x=>classes.add(x),remove:x=>classes.delete(x)},querySelector:()=>span};
const c={console,Date,Set,Map,S:{active:'a',view:'device'},window:{},
 $:id=>id==='btnPultRec'?btn:null,document:{querySelector:()=>null},
 navigator:{clipboard:{readText:()=>new Promise(r=>clipResolve=r)}},
 act:async p=>{actions.push({serial:c.S.active,...p});return {};},
 api:url=>new Promise((resolve,reject)=>requests.push({url,resolve,reject})),
 post:url=>new Promise((resolve,reject)=>requests.push({url,resolve,reject})),
 setInterval:()=>{timers.add(++timer);return timer},clearInterval:id=>timers.delete(id),
 setText:(el,text)=>el.textContent=text,t:k=>k,toast(){}};
vm.createContext(c);vm.runInContext(fs.readFileSync(process.argv[2]+'/frontend/js/pult.js','utf8'),c);
c.pultDownload=()=>{};
const rec=()=>vm.runInContext('PULT.rec',c);
(async()=>{
 if(scenario==='paste-switch'){
   const p=c.pultPaste();c.S.active='b';clipResolve('private text');await p;
   assert.equal(actions.length,0,'clipboard sent to a different phone');
 }else if(scenario==='paste-normal'){
   const p=c.pultPaste();clipResolve('hello');await p;
   assert.deepEqual(actions,[{serial:'a',type:'text',value:'hello'}]);
 }else if(scenario==='recents-close-switch'){
   const box={innerHTML:'',querySelector:()=>null},messages=[];let finishClose;
   c.$=id=>id==='pultRecents'?box:null;c.esc=String;c.appLabel=p=>p;
   c.toast=message=>messages.push(message);
   c.actSend=(serial,p)=>{actions.push({serial,...p});return actions.length===1
     ?new Promise(resolve=>finishClose=resolve):Promise.resolve({ok:true});};
   c.act=p=>c.actSend(c.S.active,p);
   const loading=c.pultRecents();requests[0].resolve(['app.first','app.second']);await loading;
   const closing=box.onclick({target:{closest:()=>({hasAttribute:()=>true})}});
   c.S.active='b';box.innerHTML='Phone B';finishClose({ok:true});await closing;
   assert.deepEqual(actions,[{serial:'a',type:'close_recent',package:'app.first'}],
     'remaining apps must not be closed on the newly selected phone');
   assert.equal(requests.length,1,'old action must not refresh the new phone');
   assert.equal(messages.length,0,'interrupted batch must not claim all apps were closed');
 }else if(scenario==='start-switch'){
   const p=c.pultRecord();c.S.active='b';requests[0].resolve({limit:180});await p;
   assert.notEqual(rec(),'b','recording response from a marked b recording');
 }else if(scenario==='start-duplicate'){
   const a=c.pultRecord(),b=c.pultRecord();assert.equal(requests.length,1,'double start');
   requests[0].resolve({limit:180});await Promise.all([a,b]);assert.equal(rec(),'a');
 }else if(scenario==='restore-stale'){
   const a=c.pultRecRestore('a'),b=c.pultRecord();
   requests[1].resolve({limit:180});await b;
   requests[0].resolve({recording:false});await a;
   assert.equal(rec(),'a','old restore reset newly started recording');
 }else if(scenario==='stop-switch'){
   vm.runInContext("PULT.rec='a'",c);const a=c.pultRecord();c.S.active='b';const b=c.pultRecRestore('b');
   requests[1].resolve({recording:true,since:Date.now()/1000,limit:180});await b;
   requests[0].resolve({url:'/video-a'});await a;
   assert.equal(rec(),'b','old stop reset new phone recording');
 }else if(scenario==='stop-error'){
   vm.runInContext("PULT.rec='a';PULT.recStart=Date.now();PULT.recLimit=180",c);
   const p=c.pultRecord();requests[0].reject(Error('offline'));await p;
   assert.equal(rec(),'a','failed stop loses recording controls');assert.equal(btn.disabled,false);
   const retry=c.pultRecord();assert.equal(requests[1].url,'/api/devices/a/record/stop');requests[1].resolve({url:'/video'});await retry;
   assert.equal(rec(),null);
 }else{
   const a=c.pultRecord();requests[0].reject(Error('offline'));await a;
   assert.equal(btn.disabled,false);const b=c.pultRecord();assert.equal(requests.length,2);
   requests[1].resolve({limit:180});await b;assert.equal(rec(),'a');
 }
})().catch(e=>{console.error(e);process.exitCode=1});
"""


@pytest.mark.parametrize('scenario', ['paste-switch', 'paste-normal', 'recents-close-switch', 'start-switch', 'start-duplicate',
                                      'restore-stale', 'stop-switch', 'stop-error', 'start-retry'])
def test_pult_async(scenario):
    result = subprocess.run([require_node(), '-e', SCRIPT, scenario, str(ROOT)], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
