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
const draft={value:'',selectionStart:0,selectionEnd:0,focus(){},setRangeText(text){this.value=text}};
const c={textSendPending:false,syncTextControls(){},console,Date,Set,Map,S:{active:'a',view:'device'},window:{},
 $:id=>id==='btnPultRec'?btn:id==='textInput'?draft:null,document:{querySelector:()=>null},
 navigator:{clipboard:{readText:()=>new Promise(r=>clipResolve=r)}},
 act:async p=>{actions.push({serial:c.S.active,...p});return {};},
 api:url=>new Promise((resolve,reject)=>requests.push({url,resolve,reject})),
 post:url=>new Promise((resolve,reject)=>requests.push({url,resolve,reject})),
 setInterval:()=>{timers.add(++timer);return timer},clearInterval:id=>timers.delete(id),
 setText:(el,text)=>el.textContent=text,t:k=>k,toast(){}};
vm.createContext(c);vm.runInContext(fs.readFileSync(process.argv[2]+'/frontend/js/pult.js','utf8'),c);
c.pultDownload=()=>{};

(async()=>{
 if(scenario==='paste-switch'){
   const p=c.pultPaste();c.S.active='b';clipResolve('private text');await p;
   assert.equal(draft.value,'');assert.equal(actions.length,0,'clipboard sent to a different phone');
 }else if(scenario==='paste-normal'){
   const p=c.pultPaste();clipResolve('hello');await p;
   assert.equal(draft.value,'hello');assert.deepEqual(actions,[],'must preview before sending');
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
 }else {
   const previous={disabled:false},status={},downloads=[];
   c.$=id=>id==='pultPrevious'?previous:{classList:{contains:()=>true}};
   c.pultDownload=url=>downloads.push(url);
   const check=c.pultPreviousCheck('a',previous,status);
   assert.equal(requests.length,1);assert.equal(requests[0].url,'/api/devices/a/record');
   if (scenario==='restore-stale') c.S.active='b';
   requests[0].resolve({recording:true,since:12});
   await check;
   if(scenario==='restore-stale'){
     assert.equal(previous.onclick,undefined);return;
   }
   assert.equal(previous.textContent,'capture.finish_previous');
   const stop=previous.onclick();previous.onclick();
   assert.equal(requests.length,2,'double stop');
   requests[1].resolve({recording:true,since:scenario==='stop-switch'?14:12});
   await new Promise(setImmediate);
   if(scenario==='stop-switch'){
     await stop;assert.equal(requests.length,2,'another recording must not be stopped');return;
   }
   assert.equal(requests[2].url,'/api/devices/a/record/stop');
   if(scenario==='stop-error'){
     requests[2].reject(Error('offline'));await stop;
     assert.equal(previous.disabled,false);assert.equal(status.textContent,'offline');
     const retry=previous.onclick();assert.equal(requests[3].url,'/api/devices/a/record');
     requests[3].resolve({recording:false});await retry;
   } else {
     c.closeModal=()=>{};
     const url=scenario==='stop-safe'?'/api/recordings/test.mp4':'https://example.test/other.mp4';
     requests[2].resolve({url});await stop;
     assert.deepEqual(downloads,scenario==='stop-safe'?[url]:[]);
   }
 }
})().catch(e=>{console.error(e);process.exitCode=1});
"""


@pytest.mark.parametrize('scenario', ['paste-switch', 'paste-normal', 'recents-close-switch',
                                      'restore-stale', 'stop-switch', 'stop-error', 'stop-safe', 'stop-unsafe'])
def test_pult_async(scenario):
    result = subprocess.run([require_node(), '-e', SCRIPT, scenario, str(ROOT)], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
