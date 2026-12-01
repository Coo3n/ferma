"""Recipient disclosure must never broaden the preflight or discard a form."""
import subprocess
from pathlib import Path

from _node import require_node

ROOT = Path(__file__).resolve().parents[2]


def test_run_recipient_disclosure_keeps_explicit_scope():
    script = r"""
const fs=require('fs'),vm=require('vm'),assert=require('assert');
const nodes={},requests=[],tables=[];let focused=null;
const node=id=>nodes[id]||=( {id,value:'',innerHTML:'',textContent:'',hidden:false,disabled:false,
 contains(el){return !!el && el.id.startsWith('rd')},getAttribute(){return null},
 querySelector(){return null},querySelectorAll(){return []},focus(){focused=this;c.document.activeElement=this},
 setAttribute(){},removeAttribute(){}} );
for(const id of ['mTitle','mBody','mActs','rdScen','rdPresets','rdParams','rdWho','rdGo','rdCheck',
 'rdRepeat','rdTrial','rdTrialRow','rdTrialHint','rdTableConfirm','rdTableLink','rdTableContinue','rdRecipientsToggle'])node(id);
nodes.modal={classList:{contains:()=>true}};
const devices=[
 {serial:'a',name:'Alpha',online:true,group:'North',tags:['red']},
 {serial:'b',name:'Beta',online:true,group:'North',tags:['blue']},
 {serial:'c',name:'Gamma',online:true,group:'South',tags:['red']},
 {serial:'hidden',name:'Hidden',online:true,group:'North',tags:['red']},
 {serial:'offline',name:'Offline',online:false,group:'North',tags:['red']},
];
let formValues={text:'Filled text'};
const c={window:{},S:{scenarios:[{key:'demo',name:'Demo',params:{text:{default:''}}}],devices,
 hidden:new Set(['hidden']),selected:new Set(['a']),active:'b'},FLEET:{},$:id=>nodes[id],
 document:{activeElement:null},t:k=>k,esc:String,store:{get:(k,d)=>d,set(){}},toast(){},
 openModal(){},modalSheet(){},paramsFormHtml:()=>'<input value="Filled text">',paramsRead:()=>formValues,
 setHTML:(el,html)=>el.innerHTML=html,disableWithReason:(el,off)=>{if(el)el.disabled=off},
 setTimeout:()=>1,clearTimeout(){},tpOpen:key=>tables.push(key),
 post:async(url,data)=>{requests.push({url,data:JSON.parse(JSON.stringify(data))});
   return {counts:{ready:data.serials.length},devices:Object.fromEntries(data.serials.map(s=>[s,{status:'ready'}]))}},
};
vm.createContext(c);vm.runInContext(fs.readFileSync(process.argv[1],'utf8'),c);
async function check(want){await c.rdPreflight();assert.deepEqual(requests.at(-1),{url:'/api/run/preflight',data:{scenario:'demo',serials:want}})}
(async()=>{
 c.openRunDialog({scenario:'demo',serials:['a','hidden','offline','missing']});
 assert.ok(!nodes.rdWho.innerHTML.includes('id="rdPickQ"'),'valid caller selection must start as a summary');
 assert.ok(nodes.rdWho.innerHTML.includes('Alpha'),'summary must identify the selected phone');
 await check(['a']);
 c.document.activeElement=nodes.rdRecipientsToggle;c.rdToggleRecipients();
 assert.ok(nodes.rdWho.innerHTML.includes('id="rdPickQ"'),'change phones must expose the picker');
 assert.equal(focused.id,'rdRecipientsToggle','disclosure must preserve keyboard focus');
 await check(['a']);
 c.rdToggleRecipients();await check(['a']);
 c.rdToggleRecipients();c.rdSetWho('group');await check(['a','b']);
 c.rdToggleRecipients();await check(['a','b']);
 c.rdToggleRecipients();c.rdSetWho('tag');await check(['b']);
 c.rdSetWho('all');await check(['a','b','c']);
 c.rdSetWho('phones');await check(['a']);
 c.rdPick('a');assert.ok(nodes.rdWho.innerHTML.includes('id="rdPickQ"'),'empty selection must remain editable');
 const count=requests.length;await c.rdPreflight();assert.equal(requests.length,count,'empty selection must not become all phones');
 c.openRunDialog({scenario:'demo',serials:[]});
 assert.deepEqual(Array.from(c.rdTargets()),[],'an explicit empty selection must not fall back to active phone');
 assert.ok(nodes.rdWho.innerHTML.includes('id="rdPickQ"'));
 c.S.selected.clear();c.openRunDialog({scenario:'demo'});await check(['b']);
 c.S.active='';c.openRunDialog({scenario:'demo'});assert.deepEqual(Array.from(c.rdTargets()),[]);
 c.S.devices=[{serial:'a',name:'Alpha',online:true}];c.openRunDialog({scenario:'demo',serials:['a']});
 c.rdToggleRecipients();
 assert.ok(!nodes.rdWho.innerHTML.includes("rdSetWho('group')") && !nodes.rdWho.innerHTML.includes("rdSetWho('tag')"),'unavailable modes must not add dead controls');
 c.rdSetWho('group');await check(['a']);
 c.rdSetWho('tag');await check(['a']);
 const params=nodes.rdParams.innerHTML;
 c.rdOpenTable();assert.equal(tables.length,0,'filled form must not be discarded on the first click');
 assert.equal(nodes.rdTableConfirm.hidden,false);
 c.rdCancelTable();assert.equal(nodes.rdParams.innerHTML,params);await check(['a']);
 c.rdOpenTable();c.rdOpenTable(true);assert.deepEqual(tables,['demo']);
 assert.ok(requests.every(r=>r.url==='/api/run/preflight'),'test must never dispatch devices');
 console.log('DONE');
})().catch(error=>{console.error(error);process.exitCode=1});
"""
    result = subprocess.run(
        [require_node(), "-e", script, str(ROOT / "frontend/js/rundialog.js")],
        capture_output=True, text=True,
    )
    assert result.returncode == 0, result.stderr
    assert "DONE" in result.stdout
