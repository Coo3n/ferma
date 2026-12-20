"""Text drafts survive rejected/late sends; one pending send cannot be duplicated."""
import subprocess
from pathlib import Path

import pytest
from _node import require_node

ROOT = Path(__file__).resolve().parents[2]


@pytest.mark.parametrize("case", ["success", "keyboard", "clipboard", "error", "negative", "edited", "switched", "duplicate", "blocked", "sync-failure", "sync-missing-lead"])
def test_text_send_acknowledgement(case):
    script = r"""
const fs=require('fs'),vm=require('vm'),assert=require('assert');
const mode=process.argv[1],root=process.argv[2],requests=[],messages=[];
const field={value:'draft',focus(){}};
const buttons={textInput:field,btnTextSend:{},btnTextReplace:{}};
const method=['keyboard','clipboard'].includes(mode)?{method:mode}:{};buttons.textMethod={value:method.method||'auto'};
const c={console,Set,Map,Date,Promise,addEventListener(){},location:{search:''},performance:{now:()=>0},
 S:{active:'a',view:'device',liveControl:true,devices:[{serial:'a',online:true},{serial:'b',online:true}],jobs:[]},
 document:{addEventListener(){},querySelector:()=>({addEventListener(){}}),querySelectorAll:()=>[]},
 $:id=>buttons[id]||null,disableWithReason:(b,disabled)=>{if(b)b.disabled=disabled},
 toast:message=>messages.push(message),syncRoute:()=>null,
 fetch:(url,options)=>new Promise((resolve,reject)=>requests.push({url,options,resolve,reject})),
 store:{get:(_key,fallback)=>fallback},setTimeout,clearTimeout};
c.window=c;vm.createContext(c);
vm.runInContext(fs.readFileSync(root+'/frontend/js/screen.js','utf8'),c);
(async()=>{
 if(mode.startsWith('sync-')){
   vm.runInContext(fs.readFileSync(root+'/frontend/js/bulk.js','utf8'),c);
   c.BULK.sync=true;c.syncFollowers=()=>['b'];c.bulkReport=()=>{};
   c.post=async()=>mode==='sync-missing-lead'
     ?{ok:true,failed:0,done:0,queued:1,results:{}}
     :{ok:false,failed:1,done:0,queued:1,results:{a:{ok:false,error:'offline'}}};
   await c.sendText();
   assert.equal(field.value,'draft','partial group failure must not discard text');return;
 }
 if(mode==='blocked')c.S.liveControl=false;
 const send=c.sendText(true);
 await Promise.resolve();
 if(mode==='blocked'){
   assert.equal(requests.length,0,'disabled live mode must not dispatch via Enter');
   assert.equal(field.value,'draft');await send;return;
 }
 assert.equal(field.value,'draft','text must remain until acknowledgement');
 assert.equal(requests.length,1);
 assert.equal(requests[0].url,'/api/devices/a/action');
 assert.deepEqual(JSON.parse(requests[0].options.body),{type:'text',value:'draft',clear:true,...method});
 assert.equal(buttons.btnTextSend.disabled,true,'pending send must be disabled');
 if(mode==='edited')field.value='new draft';
 if(mode==='switched')c.S.active='b';
 if(mode==='duplicate'){await c.sendText();await Promise.resolve();assert.equal(requests.length,1);}
 if(mode==='error')requests[0].reject(Error('connection lost'));
 else requests[0].resolve({ok:true,json:async()=>({ok:mode!=='negative'})});
 await send;
 const expected=mode==='edited'?'new draft':['error','negative','switched'].includes(mode)?'draft':'';
 assert.equal(field.value,expected,'late or failed reply must preserve the current draft');
 assert.equal(buttons.btnTextSend.disabled,expected==='');
 if(mode==='error')assert.equal(messages.length,1,'failure must remain visible');
})().catch(e=>{console.error(e);process.exitCode=1});
"""
    result = subprocess.run([require_node(), "-e", script, case, str(ROOT)], capture_output=True, text=True, timeout=15)
    assert result.returncode == 0, result.stderr
