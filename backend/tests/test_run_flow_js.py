"""Run preparation stages preserve live DOM ownership and never dispatch."""
from pathlib import Path
import subprocess
from _node import require_node
JS = Path(__file__).resolve().parents[2] / 'frontend/js/rundialog.js'
SCRIPT = r'''
const fs=require('fs'),vm=require('vm'),assert=require('assert');
let focused=[],sent=0;
const nodes={};
function n(id){return nodes[id]={id,hidden:false,textContent:'',value:'1',dataset:{},setAttribute(k,v){this[k]=v},focus(){focused.push(id)}};}
['rdScen','rdGo','rdRepeat','rdFlowBack','rdFlowNext','rdFlowSummary','rdFlowProgress','rdTrialRow'].forEach(n);
for(let i=0;i<3;i++){n('rdFlowPanel'+i);n('rdFlowTitle'+i);n('rdFlowMark'+i)}
const owner=nodes.rdScen;owner._rdOnAccepted=()=>{};nodes.rdScen.value='demo';
const c={window:{},t:k=>k,esc:String,$:id=>nodes[id],post:()=>sent++,S:{scenarios:[{key:'demo',name:'Demo'}],devices:[]},setHTML:(e,h)=>e.innerHTML=h};
vm.createContext(c);vm.runInContext(fs.readFileSync(process.argv[1],'utf8'),c);
c.rdUnconfirmedCommand=()=>null;c.rdTargets=()=>['a','b'];
c.window.RD.mode='devices';c.window.RD.flow=true;c.window.RD.submitting=false;
c.rdFlowShow(0);assert(!nodes.rdFlowPanel0.hidden);assert(nodes.rdGo.hidden);assert(!nodes.rdFlowNext.hidden);
c.rdFlowNext();assert(!nodes.rdFlowPanel1.hidden);assert.strictEqual(nodes.rdScen,owner);
c.rdFlowNext();assert(!nodes.rdFlowPanel2.hidden);assert(!nodes.rdGo.hidden);assert(nodes.rdFlowNext.hidden);
assert.equal(nodes.rdTrialRow.hidden,false,'navigation changed trial truth');assert.equal(sent,0);
owner._rdTested={scenario:'demo',revision:'a'.repeat(64),outcomeVerified:false};
c.rdFlowSummary();
assert.ok(nodes.rdFlowSummary.innerHTML.includes('Итоговый результат не проверен'));
assert.ok(nodes.rdFlowSummary.innerHTML.includes('Результат нового запуска на выбранных телефонах ещё неизвестен'));
c.rdTargets=()=>['a'];c.rdFlowSummary();
assert.ok(nodes.rdFlowSummary.innerHTML.includes('Результат нового запуска на выбранных телефонах ещё неизвестен'));
owner._rdTested=null;c.rdFlowSummary();
assert.ok(!nodes.rdFlowSummary.innerHTML.includes('Итоговый результат не проверен'));
c.rdFlowShow(0);assert.strictEqual(nodes.rdScen._rdOnAccepted,owner._rdOnAccepted);
c.window.RD.combined=true;
let returned=0;owner._rdOnPrepare=()=>returned++;c.closeModal=()=>{};c.clearTimeout=()=>{};
c.rdFlowShow(0);assert(!nodes.rdFlowPanel0.hidden && !nodes.rdFlowPanel1.hidden);
assert.equal(nodes.rdFlowNext.textContent,'runflow.to_review');
c.rdFlowNext();assert(!nodes.rdFlowPanel2.hidden && nodes.rdFlowPanel1.hidden);
c.rdFlowBack();assert.equal(c.window.RD.flowStep,0);assert.equal(returned,0);
c.rdFlowBack();assert.equal(returned,1);assert.equal(sent,0);
c.window.RD.submitting=true;c.rdFlowShow(2);assert.equal(c.window.RD.flowStep,0);c.window.RD.submitting=false;
c.rdUnconfirmedCommand=()=>({command_id:'pending'});c.rdFlowShow(0);assert.equal(c.window.RD.flowStep,2,'recovery must stay visible');
c.window.RD.flow=false;c.rdFlowShow(0);assert.equal(c.window.RD.flowStep,2);assert.equal(sent,0);
'''
def test_run_stages_preserve_owner_and_never_dispatch():
    p=subprocess.run([require_node(),'-e',SCRIPT,str(JS)],capture_output=True,text=True)
    assert p.returncode==0,p.stderr
