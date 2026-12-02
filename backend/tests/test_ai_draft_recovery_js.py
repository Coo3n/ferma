"""Draft recovery uses GET only and cannot apply to another context."""
import subprocess
from pathlib import Path
from _node import require_node

JS = Path(__file__).resolve().parents[2] / 'frontend/js/ai-wizard.js'
SCRIPT = r'''
const fs=require('fs'),vm=require('vm'),assert=require('assert');
let calls=[],route=()=>{throw new Error('lost response')};
const ctx={console,t:k=>k,crypto:require('crypto').webcrypto,window:{},setTimeout,clearTimeout};
vm.createContext(ctx);
vm.runInContext(fs.readFileSync(process.argv[1],'utf8')+`;
aiRender=()=>{};aiLive=()=>{};aiPollStop=()=>{};
aiCall=(method,path,body)=>{calls.push({method,path,body});return route(method,path,body)};
this.f={W,aiDraft,aiRecoverDraft,aiRecoveryInvalidate,aiStage0};`,Object.assign(ctx,{route:(...args)=>route(...args),calls}));
const f=ctx.f,W=f.W;
const reset=()=>{Object.assign(W,{open:true,stage:0,session:0,req:{},editSeq:0,busy:{},draftOperation:null,connectionSeq:0,
 task:'Открыть настройки',serial:'',phoneSeq:0,useBlocks:false,blocks:[],blockKeys:[],questions:null,answers:[],steps:[],draftMsg:'',name:''});calls.length=0;};
const steps=[{kind:'key',args:{name:'home'}}];
async function main(){
 reset();await f.aiDraft(false);const id=calls[0].body.command_id;assert(id);assert(W.draftOperation.pending);
 route=()=>({command_id:id,state:'completed',connection_current:true,result:{status:'steps',steps,command_id:id}});
 await f.aiDraft(false);assert.equal(calls[1].method,'GET');assert(calls[1].path.endsWith(id));assert.equal(W.stage,1);
 assert.equal(calls.filter(c=>c.method==='POST').length,1);
 reset();route=()=>{throw Error('lost')};await f.aiDraft(false);const previous=calls[0].body.command_id;
 route=()=>({state:'unknown'});await f.aiRecoverDraft();assert(W.draftMsg.includes('неизвестен'));assert.equal(calls.length,2);
 route=()=>({status:'steps',steps});await f.aiDraft(false,true);assert.notEqual(calls[2].body.command_id,previous);assert.equal(W.stage,1);
 reset();route=()=>{throw Error('lost')};await f.aiDraft(false);
 route=()=>({state:'completed',connection_current:false,result:{status:'steps',steps}});await f.aiRecoverDraft();assert.equal(W.stage,0);assert.equal(W.steps.length,0);
 reset();let resolve;route=()=>new Promise(r=>resolve=r);let pending=f.aiDraft(false);await new Promise(setImmediate);assert(resolve);W.task='Другой ввод';resolve({status:'steps',steps});await pending;assert.equal(W.stage,0);
 reset();resolve=null;route=()=>new Promise(r=>resolve=r);pending=f.aiDraft(false);await new Promise(setImmediate);assert(resolve);f.aiRecoveryInvalidate();resolve({status:'steps',steps});await pending;assert.equal(W.stage,0);
 reset();route=()=>{throw Error('lost')};await f.aiDraft(false);route=()=>new Promise(r=>resolve=r);pending=f.aiRecoverDraft();W.serial='other';resolve({state:'completed',result:{status:'steps',steps}});await pending;assert.equal(W.stage,0);
}
main().catch(e=>{console.error(e);process.exit(1)});
'''

def test_draft_recovery():
    p=subprocess.run([require_node(), '-e', SCRIPT, str(JS)], capture_output=True, text=True)
    assert p.returncode == 0, p.stdout + p.stderr
