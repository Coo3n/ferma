"""No Ollama, device or network. Run the real settings and download handlers."""
import subprocess
from pathlib import Path

from _node import require_node


def test_local_setup_is_explicit_scoped_and_verified():
    root = Path(__file__).resolve().parents[2] / "frontend/js"
    script = r"""
const assert=require('node:assert/strict'), vm=require('node:vm'), fs=require('node:fs');
const nodes={aiSet:{isConnected:true}, modal:{classList:{contains:()=>true}}};
let reads=0, queue=[], requests=[], phase='', cfg, statusQueue=[];
const id='vision:1', url='http://127.0.0.1:11434/v1';
const c={document:{hidden:false}, clearTimeout(){},setTimeout:(f,ms)=>{if(ms>=60000)return f;queue.push(f);return 1},
    $:k=>nodes[k],esc:String,t:key=>key, api:async path=>{assert.equal(path,'/api/vlm');return cfg},
    net:async(method,path,body)=>{
      requests.push(path);
      if(path==='/local/start'){
          assert.equal(method,'POST');
          assert.equal(JSON.stringify(body),'{}');
          if(phase==='start-error')throw Error('start denied');
          return {ok:true};
      }
      if(path==='/local/status' && statusQueue.length)return statusQueue.shift();
      if(path==='/local/pull'){
          assert.deepEqual(JSON.parse(JSON.stringify(body)),{model:id,confirm:true,download_gb:3,install_path:'/models'});
          return {model:id,task_id:'q'};
      }
      if(path==='/local/tasks/q/cancel'){phase='cancelled';return {state:'cancelled'}}
      if(path==='/local/tasks/q'){
          reads++;
          if(phase==='cancelled'&&reads>1)return {model:id,state:'cancelled'};
          if(reads===1)return {model:id,state:'running',percent:42,can_cancel:true};
          if(phase==='error')return {model:id,state:'error',error:'disk full'};
          return {model:phase==='wrong-task'?'alien':id,state:'done'};
      }
      if(path==='/local/connect'){
          assert.deepEqual(JSON.parse(JSON.stringify(body)),{model:id,auto_setup:true});
          if(phase==='conflict')throw Error('conflicting config');
          return {url,model:id,probe:{reachable:true,text_ok:true,vision:phase==='text'?'no':'yes'}};
      }
      if(path==='/local/status')return {ollama:{running:true},models:[{name:id}]};
      if(path==='/hardware')return {};
      throw Error('unexpected path '+path);
    }};
c.window=c;vm.createContext(c);
for(const name of ['ai-wizard','ai-providers'])vm.runInContext(fs.readFileSync(process.argv[1]+'/'+name+'.js','utf8'),c);
vm.runInContext("aiCall=net;aiSetPaint=()=>{};apUsageLoad=()=>{};this.state={W,AP};",c);
const {W,AP}=c.state;
const click=()=>c.apClick({currentTarget:{dataset:{pact:'auto-local',id}}});
const reset=()=>{
    c.apDialogReset();queue=[];requests=[];reads=0;phase='';statusQueue=[];
    cfg={url,model:id,enabled:false,key:''};
    Object.assign(W,{req:{},open:false,task2:null,set:{url:'',key:'',model:''},local:{ollama:{running:true},models:[],install_path:'/models',
        recommended:[{id:'heavy',vision:true,fits:false},{id,vision:true,fits:true,ram_gb_est:6,download_gb:3}]}});
    AP.list=[];
};
(async()=>{
 for(const mode of ['success','text','conflict','error','wrong-task','changed','closed','cancelled']){
    reset();phase=mode;
    assert(c.aiServerCard(W.set).includes('data-pact="auto-local"'));
    assert.equal(requests.length,0);
    await Promise.all([click(),click()]);
    assert.equal(requests.join(','),'/local/pull,/local/tasks/q');
    assert(c.aiServerCard(W.set).includes('42%'));
    if(mode==='closed')c.apDialogReset();
    if(mode==='changed')cfg.model='different';
    await queue.shift()();
    assert.equal(requests.includes('/local/connect'),!['closed','error','wrong-task','cancelled'].includes(mode));
    if(mode==='closed')assert.equal(AP.status,null);
    else assert.equal(AP.status?.kind,mode==='success'?'ok':'bad');
    assert.equal(W.set.model,mode==='success'?id:'');
    assert.equal(AP.busy,false);
 }
 reset();W.local.models=[{name:id}];await click();
 assert.deepEqual(requests,['/local/connect']);assert.equal(W.set.enabled,false);
 reset();W.set={url:'https://cloud.test/v1',key:'********',model:'existing'};
 assert(!c.aiServerCard(W.set).includes('data-pact="auto-local"'));
 await click();assert.equal(requests.length,0);
 c.apPick('local');await click();await queue.shift()();
 assert.equal(W.set.model,'existing');assert(!requests.includes('/local/connect'));
 reset();W.local.recommended[1].fits=false;await click();assert(!requests.length);
 reset();await click();await c.apClick({currentTarget:{dataset:{pact:'stop-local'}}});
 assert(requests.includes('/local/tasks/q/cancel'));assert(!requests.includes('/local/connect'));assert.equal(AP.busy,false);
 const local=(installed,running)=>({...W.local,ollama:{installed,running}});
 for(const installed of [false,true]){
    reset();W.local=local(installed,false);
    const html=c.aiServerCard(W.set);
    assert(html.includes('ai.local_other_paths') && html.includes('/models') && html.includes('ai.local_space'));
    assert(!html.includes('Как подключить ИИ?'));
    assert(html.includes(installed?'ai.local_start':'ai.local_after_install'));
    assert.equal(html.includes('href="https://ollama.com/download"'),!installed);
    const ready=local(true,true);
    ready.recommended=[{...W.local.recommended[1],id:'another'},W.local.recommended[1]];
    statusQueue=[local(true,false),local(true,false),ready];
    await Promise.all([click(),click()]);
    assert.equal(requests[0],installed?'/local/start':'/local/status');
    assert(c.aiServerCard(W.set).includes('data-pact="stop-local"'));
    while(queue.length)await queue.shift()();
    assert.equal(requests.filter(p=>p==='/local/start').length,1);
    assert.equal(requests.filter(p=>p==='/local/pull').length,1);
    assert.equal(AP.status.kind,'ok');
 }
 for(const kind of ['cancel','close','timeout','path','size','model','start-error','present']){
    reset();phase=kind;W.local=local(true,false);
    const next=local(true,true);
    if(kind==='path')next.install_path='/different';
    if(kind==='size')next.recommended=[{...W.local.recommended[1],download_gb:12}];
    if(kind==='model')next.recommended=[{...W.local.recommended[1],id:'another'}];
    if(kind==='present')next.models=[{name:id}];
    statusQueue=[local(true,false),next];
    await click();
    if(kind==='cancel')c.apClick({currentTarget:{dataset:{pact:'stop-local'}}});
    if(kind==='close')c.apDialogReset();
    if(kind==='timeout')AP.auto.deadline=0;
    if(queue.length)await queue.shift()();
    assert(!requests.includes('/local/pull'),kind);
    assert.equal(requests.includes('/local/connect'),kind==='present',kind);
    assert.equal(AP.busy,false,kind);
    if(kind==='start-error')assert.equal(AP.status.text,'start denied');
    if(kind==='timeout')assert.equal(AP.status.text,'ai.local_timeout');
    if(['path','size','model'].includes(kind))assert.equal(AP.status.text,'ai.local_review');
 }
 reset();W.local=local(false,false);
 let release;
 statusQueue=[new Promise(resolve=>release=resolve)];
 const pending=click();
 AP.auto.timeout();
 release(local(true,true));await pending;
 assert.equal(AP.status.text,'ai.local_timeout');
 assert.deepEqual(requests,['/local/status']);
})().catch(err=>{console.error(err);process.exit(1)});
"""
    subprocess.run([require_node(), "-e", script, str(root)], check=True, timeout=10)
