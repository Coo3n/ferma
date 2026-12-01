"""A model-list reply belongs to the selected provider and the open dialog."""
import subprocess
from pathlib import Path

from _node import require_node


JS = Path(__file__).resolve().parents[2] / "frontend" / "js" / "ai-providers.js"


def test_model_reply_cannot_fill_another_provider_or_abandoned_dialog():
    script = r"""
const fs=require('fs'),vm=require('vm'),assert=require('assert');
const requests=[],nodes={};let opened=true;
const dialog=()=>({isConnected:true,innerHTML:'',querySelectorAll:()=>[]});
nodes.aiSet=dialog();nodes.mTitle={textContent:''};
nodes.modal={classList:{contains:()=>opened}};
const ctx={W:{set:{}},$:id=>nodes[id]||null,esc:String,t:key=>key,
 aiSetAlive:()=>!!nodes.aiSet,aiSetClick:()=>{},
 aiPost:(path,body)=>new Promise((resolve,reject)=>requests.push({path,body,resolve,reject}))};
ctx.window=ctx;vm.createContext(ctx);
vm.runInContext(fs.readFileSync(process.argv[1],'utf8'),ctx);
vm.runInContext("AP.list=[{id:'openai',base_url:'https://a.test/v1'},{id:'claude',base_url:'https://b.test/v1'}]",ctx);
const state=()=>vm.runInContext('JSON.stringify([AP.sel,AP.model,AP.models,AP.mErr])',ctx);
const snapshot=()=>[state(),nodes.aiSet.innerHTML,nodes.mTitle.textContent];
const answer=(r,fail,id='obsolete')=>fail?r.reject(Error('obsolete failure')):r.resolve({models:[{id}],error:''});
(async()=>{
 for(const fail of [false,true]) {
  ctx.apPick('openai');const pending=ctx.apFetchModels(),request=requests.at(-1);
  assert.equal(request.path,'/models');assert.equal(request.body.url,'https://a.test/v1');
  ctx.apPick('claude');const before=snapshot();
  answer(request,fail);await pending;
  assert.deepEqual(snapshot(),before,'provider A reply changed selected provider B');
 }
 // Leaving and returning to the same tile is a new selection as well.
 ctx.apPick('openai');const abandoned=ctx.apFetchModels(),old=requests.at(-1);
 ctx.apPick('claude');ctx.apPick('openai');const selected=snapshot();
 answer(old,false);await abandoned;assert.deepEqual(snapshot(),selected);
 // Only the newest request for the same provider may populate its model field.
 const first=ctx.apFetchModels(),firstRequest=requests.at(-1);
 const latest=ctx.apFetchModels(),latestRequest=requests.at(-1);
 answer(latestRequest,false,'current-model');await latest;
 assert(nodes.aiSet.innerHTML.includes('current-model'),'current response must remain usable');
 const current=snapshot();answer(firstRequest,true);await first;assert.deepEqual(snapshot(),current);
 for(const leave of ['close','reopen','key','url']) {
  ctx.apPick('custom');vm.runInContext("AP.url='https://custom.test/v1'",ctx);
  const pending=ctx.apFetchModels(),request=requests.at(-1);
  if(leave==='close') opened=false;
  if(leave==='reopen') { nodes.aiSet.isConnected=false;nodes.aiSet=dialog(); }
  if(leave==='key') vm.runInContext("AP.key='new-example-key'",ctx);
  if(leave==='url') vm.runInContext("AP.url='https://other.test/v1'",ctx);
  const before=snapshot();answer(request,false);await pending;
  assert.deepEqual(snapshot(),before,leave+' allowed an obsolete model response');
  opened=true;
 }
})().catch(e=>{console.error(e);process.exitCode=1});
"""
    result = subprocess.run([require_node(), "-e", script, str(JS)], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
