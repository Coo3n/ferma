"""Main scenarios exposes persisted trial recovery after a fresh JS load."""
import subprocess
from pathlib import Path

from _node import require_node

JS = Path(__file__).resolve().parents[2] / 'frontend/js'
SCRIPT = r'''
const fs=require('fs'),vm=require('vm'),assert=require('assert');
const nodes={},storage=new Map();let network=0,settingsReads=0,posts=0,fail=false,insertions=0;
function node(id){
 let html='';const n={id,hidden:false,classList:{toggle(){},add(){},remove(){}},addEventListener(){},
   querySelectorAll:()=>[],remove:()=>delete nodes[id],
   insertAdjacentHTML(where,value){insertions++;for(const m of value.matchAll(/id="([^"]+)"/g))node(m[1]).innerHTML=value;},
   get innerHTML(){return html},set innerHTML(value){html=value;
     if(id==='scList'){delete nodes.scCards;delete nodes.scAiTrialRecovery;}
     for(const m of value.matchAll(/id="([^"]+)"/g))node(m[1]);}};
 nodes[id]=n;return n;
}
for(const id of ['scList','view-scen','aiWiz'])node(id);
const c={console,$:id=>nodes[id]||null,S:{scenarios:[],scenariosLoaded:false,scenario:null},
 localStorage:{getItem:k=>storage.get(k)||null,setItem:(k,v)=>storage.set(k,v)},
 document:{querySelectorAll:()=>[],addEventListener(){}},window:{},t:k=>k,esc:String,
 setHTML:(el,html)=>{if(el._html!==html){el.innerHTML=html;el._html=html;}},setText(){},
 emptyBig:()=>'<p>load error</p>',startPanel:()=>'<p>empty scenarios</p>',renderRunbar(){},
 post:async()=>{posts++;throw Error('unexpected execution request');},
 api:async path=>{if(path==='/api/vlm'){settingsReads++;return {url:'http://model.test',model:'test'};}
   network++;if(fail)throw Error('offline');return c.S.scenarios;}};
vm.createContext(c);
vm.runInContext(fs.readFileSync(process.argv[1]+'/ai-wizard.js','utf8')+`
 aiRender=()=>{};this.w=W;`,c);
vm.runInContext(fs.readFileSync(process.argv[1]+'/scenarios.js','utf8')+`
 renderParams=()=>{};pickScenario=()=>{};scListHtml=rows=>rows.map(r=>r.name).join('');`,c);
const run=code=>vm.runInContext(code,c);
(async()=>{
 const body={command_id:'lost',scenario_key:'saved',version:'v1',serial:'phone'};
 storage.set('farm.ai-trial-commands.v1',JSON.stringify([body]));
 fail=true;await run('loadScenarios()');
 assert(nodes.scAiTrialRecovery,'pending recovery hidden when initial scenario load fails');
 fail=false;c.S.scenarios=[{key:'saved',name:'Saved'}];await run('loadScenarios()');
 assert(nodes.scAiTrialRecovery,'fresh main scenario list hides a pending trial');
 const entry=nodes.scAiTrialRecovery.innerHTML;
 assert(entry.includes('Восстановить проверку'),'entry has an understandable recovery action');
 const action=entry.match(/onclick="([^"]+)"/)[1],before=network;
 run(action);assert(c.w.open,'entry did not open the AI recovery view');
 assert.equal(network,before,'opening recovery submitted unrelated network work');
 assert.equal(settingsReads,1,'AI entry should read its connection before generation');
 assert.equal(posts,0,'opening recovery must not submit execution');
 const count=insertions;await run('loadScenarios()');
 assert.equal(insertions,count,'unchanged refresh duplicated the recovery entry');
 run('aiRememberTrial({command_id:"lost"},true)');
 assert(!nodes.scAiTrialRecovery,'resolved trial left a stale recovery entry');
 await run('loadScenarios()');assert(!nodes.scAiTrialRecovery,'resolved entry reappeared');
 c.S.scenarios=[];storage.set('farm.ai-trial-commands.v1',JSON.stringify([body]));
 await run('loadScenarios(true)');assert(nodes.scAiTrialRecovery,'empty scenario list hides pending recovery');
})();
'''


def test_main_scenarios_discloses_pending_trial_and_removes_resolved_entry():
    result = subprocess.run([require_node(), '-e', SCRIPT, str(JS)], capture_output=True, text=True)
    assert result.returncode == 0, result.stdout + result.stderr
