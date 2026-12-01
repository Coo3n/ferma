"""Regressions for contextual help targets, dismissal and viewport placement."""
import subprocess
from pathlib import Path
from _node import require_node

JS = Path(__file__).resolve().parents[2] / 'frontend' / 'js'
SCRIPT = r"""
const fs = require('fs'), vm = require('vm'), assert = require('assert');
const path=process.argv[1];
function setup() {
const listeners={}, nodes={};
const ctx={S:{view:'accounts'}, document:{body:{}, activeElement:null,
addEventListener:(type,fn)=>(listeners[type] ||= []).push(fn), querySelector:()=>null, querySelectorAll:()=>[]},
$:id=>nodes[id], t:key=>key, setInterval:()=>{}, setTimeout:()=>{}, requestAnimationFrame:()=>1,
cancelAnimationFrame:()=>{},addEventListener:()=>{},getComputedStyle:()=>({opacity:'1',visibility:'visible',display:'block'}), innerWidth:320,innerHeight:240};
ctx.window=ctx;vm.createContext(ctx);
for(const file of ['onboarding.js','coach.js']) vm.runInContext(fs.readFileSync(path+'/'+file,'utf8'),ctx);
return {ctx,nodes,listeners};
}
function element(extra={}) {return {isConnected:true,parentElement:null,closest:()=>null,getBoundingClientRect:()=>({left:10,top:10,right:110,bottom:50,width:100,height:40}),...extra};}
const tests=[
['accounts anchor',()=>{const {ctx}=setup();const add=element();ctx.document.querySelector=s=>s==='#btnAccAdd'?add:null;ctx.document.querySelectorAll=s=>s==='#btnAccAdd'?[add]:[]; assert.equal(ctx.coachFind(vm.runInContext('COACH_TOURS.accounts()[0]',ctx)),add);}],
['visible matching instance',()=>{const {ctx}=setup();const hidden=element({closest:s=>s.includes('[hidden]')?{}:null}),visible=element();ctx.document.querySelector=()=>hidden;ctx.document.querySelectorAll=()=>[hidden,visible]; assert.equal(ctx.coachFind({sel:'.matching'}),visible);}],
['Escape dismisses both help modes',()=>{const {ctx,nodes,listeners}=setup();let removed=0;nodes.onb={remove:()=>removed++};vm.runInContext('ONB.tour=[{}]; ONB.opener={isConnected:true,focus:()=>{}}',ctx);const event={key:'Escape',target:{tagName:'BUTTON'},preventDefault(){this.prevented=true},stopImmediatePropagation(){this.stopped=true}};listeners.keydown[0](event);assert.equal(removed,1);assert.equal(vm.runInContext('ONB.tour',ctx),null);assert.equal(event.prevented,true);assert.equal(event.stopped,true);vm.runInContext("COACH.key='fleet'; COACH.opener={isConnected:true,focus:()=>{}}",ctx);nodes.coach={remove:()=>removed++};const ev={...event,prevented:false,stopped:false};listeners.keydown[1](ev);assert.equal(removed,2);assert.equal(vm.runInContext('COACH.key',ctx),'');assert.equal(ev.prevented,true);assert.equal(ev.stopped,true);}]
];
tests.push(['spotlight and card remain bounded after target scrolls out',()=>{
const {ctx,nodes}=setup();
const hole={style:{}}, card={offsetWidth:296,offsetHeight:200,style:{setProperty(){}},dataset:{}};
const target=element({getBoundingClientRect:()=>({left:500,top:500,right:600,bottom:540,width:100,height:40})});
nodes.coach={style:{},querySelector:s=>s==='.coach-hole'?hole:card};
ctx.target=target;
vm.runInContext("COACH.key='fleet';COACH.el=target;COACH.steps=[{sel:'.target'}];COACH.i=0",ctx);
ctx.coachPlace();
assert.equal(hole.hidden,true);assert.ok(parseFloat(hole.style.width)>=0);assert.ok(parseFloat(hole.style.height)>=0);
assert.ok(parseFloat(card.style.left)>=12);assert.ok(parseFloat(card.style.left)+card.offsetWidth<=ctx.innerWidth-12);
assert.ok(parseFloat(card.style.top)>=12);assert.ok(parseFloat(card.style.top)+card.offsetHeight<=ctx.innerHeight-12);
}]);
let failed=0;for(const [name,test] of tests) {try{test();console.log('PASS',name)}catch(e){failed++;console.error('FAIL',name,e.message)}}process.exitCode=failed?1:0;

"""


def test_contextual_help_regressions():
    result = subprocess.run([require_node(), '-e', SCRIPT, str(JS)], capture_output=True, text=True)
    assert result.returncode == 0, result.stdout + result.stderr
