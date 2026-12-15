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
['accounts anchor',()=>{const {ctx}=setup();const add=element();ctx.document.querySelector=s=>s==='#btnAccAdd'?add:null;ctx.document.querySelectorAll=s=>s==='#btnAccAdd'?[add]:[]; assert.equal(ctx.coachFind(vm.runInContext("COACH_TOURS.accounts().find(step=>step.sel==='#btnAccAdd')",ctx)),add);}],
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

tests.push(['AI owns help while scenario directory is hidden',()=>{
const {ctx,nodes}=setup();ctx.S.view='scen';nodes.aiWiz=element();
assert.equal(ctx.coachScreen(true),'ai');
const task=element();ctx.document.querySelectorAll=sel=>sel==='#aiWiz [data-in="task"]'?[task]:[];
assert.equal(ctx.coachFind(vm.runInContext('COACH_TOURS.ai()[0]',ctx)),task);
nodes.aiWiz=element({closest:sel=>sel.includes('[hidden]')?{}:null});
assert.equal(ctx.coachScreen(true),'scen');
}]);
tests.push(['main supporting routes have their own visible targets',()=>{
const {ctx}=setup();
for(const [route,selector] of [['gallery','#galSearch'],['schedule','#btnSchNew'],['apps','#btnApkAdd'],['start','#startTask']]){
  ctx.S.view=route;assert.equal(ctx.coachScreen(true),route);
  const target=element();ctx.document.querySelectorAll=s=>s===selector?[target]:[];
  assert(vm.runInContext('COACH_TOURS[S.view]()',ctx).some(step=>ctx.coachFind(step)===target));
}
}]);
tests.push(['empty known route never opens irrelevant welcome',()=>{
const {ctx}=setup();let welcome=0;ctx.onbOpen=()=>welcome++;
assert.equal(ctx.coachStart('accounts',true),false);ctx.coachHelp();
assert.equal(welcome,0);assert.equal(vm.runInContext('COACH.key',ctx),'');
}]);
tests.push(['held repair gets a short tour, punctuation in search is not intercepted',()=>{
const {ctx,listeners}=setup();
ctx.S.view='jobs';const button=element();
ctx.document.querySelectorAll=sel=>sel.includes('jobRepairHold')?[button]:[];
assert.equal(ctx.coachScreen(true),'held');
let started=0;
ctx.coachStart=key=>{assert.equal(key,'held');started++;return true};
const event={key:'?',target:{closest:()=>({})},preventDefault(){},stopImmediatePropagation(){}};
listeners.keydown[1](event);assert.equal(started,0);
listeners.keydown[1]({...event,key:'F1'});assert.equal(started,1);
}]);
tests.push(['repair, stage and creation dialogs have their own help',()=>{
const {ctx,nodes}=setup();
for(const [selector,route] of [['.repair-sheet .rp-workspace','repair'],['.stage-arrange','boundaries'],['.scenario-create','create']]){
  nodes.modal={classList:{contains:()=>true},querySelector:s=>s===selector?element():null};
  assert.equal(ctx.coachScreen(true),route);
  assert(vm.runInContext('COACH_TOURS.'+route+'().length',ctx)>=2);
}
}]);
tests.push(['unrelated modal never highlights stale run action or opens welcome',()=>{
const {ctx,nodes}=setup();let welcome=0;ctx.onbOpen=()=>welcome++;
nodes.modal={classList:{contains:()=>true},contains:()=>false};nodes.rdGo=element();
assert.equal(ctx.coachScreen(true),'');ctx.coachHelp();assert.equal(welcome,0);
const select=element();nodes.rdScen=select;nodes.modal.contains=el=>el===select;
assert.equal(ctx.coachScreen(true),'run');
}]);
tests.push(['disappearing final target closes rather than showing empty spotlight',()=>{
const {ctx,nodes}=setup();let removed=0;nodes.coach={remove:()=>removed++};
vm.runInContext("COACH.key='accounts';COACH.steps=[{sel:'.gone'}];COACH.i=0",ctx);
ctx.coachShow();assert.equal(removed,1);assert.equal(vm.runInContext('COACH.key',ctx),'');
}]);
tests.push(['hidden and closed disclosure targets are skipped',()=>{
const {ctx}=setup();
for(const blocked of ['[hidden], [inert]','details:not([open])']) {
  const target=element({closest:sel=>sel===blocked?{}:null});
  ctx.document.querySelectorAll=()=>[target];assert.equal(ctx.coachFind({sel:'.hidden'}),null);
}
}]);

tests.push(['phone spotlight covers the actual screen and builder teaches popup rules',()=>{
const {ctx}=setup();
const pult=vm.runInContext('COACH_TOURS.pult()',ctx);
assert.equal(pult[0].sel,'#screen');assert(!pult[0].part,'phone image must not be cropped to list preview height');
const builder=vm.runInContext('COACH_TOURS.builder()',ctx);
assert(builder.some(step=>step.sel==='#btnRecSituations'),'popup handling must be discoverable through main help');
const search=vm.runInContext('COACH_TOURS.fleet()[1]',ctx);
assert.equal(search.up,'.find','search includes its icon and control border');
}]);
tests.push(['spotlight is clipped to visible scroll pane',()=>{
const {ctx}=setup();
const pane=element({getBoundingClientRect:()=>({left:20,top:60,right:280,bottom:200})});
const target=element({parentElement:pane,getBoundingClientRect:()=>({left:0,top:0,right:300,bottom:400})});
ctx.getComputedStyle=el=>el===pane?{overflowX:'hidden',overflowY:'auto'}:{};
const r=ctx.coachTargetRect(target);
assert.deepEqual(JSON.parse(JSON.stringify(r)),{left:20,top:60,right:280,bottom:200,width:260,height:140});
}]);

let failed=0;for(const [name,test] of tests) {try{test();console.log('PASS',name)}catch(e){failed++;console.error('FAIL',name,e.message)}}process.exitCode=failed?1:0;

"""


def test_contextual_help_regressions():
    result = subprocess.run([require_node(), '-e', SCRIPT, str(JS)], capture_output=True, text=True)
    assert result.returncode == 0, result.stdout + result.stderr
