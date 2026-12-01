"""Result contract selection survives recovery and is visible after proof."""
import subprocess
from pathlib import Path
from _node import require_node

JS = Path(__file__).resolve().parents[2] / 'frontend/js/show-once.js'


def test_result_contract_selection_payload_and_proof_summary():
    script = r"""
const fs=require('fs'),vm=require('vm'),assert=require('assert');
const nodes={mTitle:{},mBody:{},mActs:{},showOnce:{}};
const stored=new Map(); let payload;
const draft={id:'d',revision:1,source_serial:'a',target_serial:'b',name:'N',recipe:{steps:[
 {kind:'launch_app',args:{package:'com.example.app'}},{kind:'key',args:{name:'enter'}}]},
 expected:{text:'Saved',package:'com.example.app'},proof:{state:'draft'}};
const c={window:{},S:{devices:[{serial:'b',online:true}]},esc:s=>String(s),t:k=>k,$:id=>nodes[id],
 localStorage:{setItem:(k,v)=>stored.set(k,v),getItem:k=>stored.get(k)},clearTimeout:()=>{},setTimeout:()=>0,
 api:async(url,options)=>{payload=JSON.parse(options.body);return {...structuredClone(draft),expected:payload.expected}},
 post:async()=>({...structuredClone(draft),expected:payload.expected,proof:{state:'running'}})};
vm.createContext(c);vm.runInContext(fs.readFileSync(process.argv[1],'utf8'),c);c.draft=draft;
(async()=>{
 vm.runInContext('SO.draft=draft;showOnceRender()',c);
 assert(nodes.mBody.innerHTML.includes('id="soMode"'),'missing explicit result mode');
 c.showOnceInput('mode','appears');c.showOnceInput('before_step','1');
 assert.equal(vm.runInContext('SO.draft.expected.mode',c),'appears');
 assert.equal(vm.runInContext('SO.draft.expected.before_step',c),1);
 const local=JSON.parse([...stored.values()][0]);assert.equal(local.expected.before_step,1);
 await c.showOnceRun();
 assert.equal(payload.expected.mode,'appears');assert.equal(payload.expected.before_step,1);
 vm.runInContext("SO.draft.proof={state:'verified',verified:true,result_check:'appears',message:'Scoped screen observation'};showOnceRender()",c);
 assert(nodes.mBody.innerHTML.includes('Scoped screen observation'),'authoritative scope hidden by generic success');
 assert(nodes.mBody.innerHTML.includes('Перед действием 2'),'chosen boundary missing from locked summary');
 vm.runInContext("SO.draft.proof={state:'draft'};showOnceInput('mode','present')",c);
 assert.equal(vm.runInContext('SO.draft.expected.before_step',c),undefined,'stale boundary retained in presence mode');
 for (const [state,tone] of [['draft','neutral'],['running','running'],['unverified','failed'],['changed','warning'],['unknown','warning']]) {
   c.proof={state,verified:false,message:'Status',job:{error:'Full technical reason'}};
   vm.runInContext('SO.draft.proof=proof;showOnceRender()',c);
   assert(nodes.mBody.innerHTML.includes('so-status so-'+tone),state+' has wrong status tone');
   assert(!nodes.mBody.innerHTML.includes('so-status so-verified'),state+' looks verified');
   assert(nodes.mBody.innerHTML.includes('<details class="so-error-details">'),'technical error should be collapsed');
 }

})().catch(e=>{console.error(e);process.exit(1)});
"""
    result = subprocess.run([require_node(), '-e', script, str(JS)], text=True, capture_output=True)
    assert result.returncode == 0, result.stderr
