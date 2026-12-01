"""Agent goal choice must never execute a draft or erase live/draft context."""
import subprocess
from pathlib import Path

from _node import require_node

JS = Path(__file__).resolve().parents[2] / "frontend/js/tool-agent.js"
STRINGS = Path(__file__).resolve().parents[2] / "frontend/strings/ru.json"

HARNESS = r"""
const fs=require('fs'),vm=require('vm'),assert=require('assert');
const strings=JSON.parse(fs.readFileSync(process.argv[2],'utf8'));
const nodes={},requests=[],frames=[],events={},saved={},toasts=[];
function makeNode(id,attrs=''){
 const classes=new Set((/class="([^"]*)"/.exec(attrs)?.[1]||'').split(/\s+/).filter(Boolean));
 let html='';
 const n={id,hidden:/\shidden(?:\s|$)/.test(attrs),disabled:/\sdisabled(?:\s|$)/.test(attrs),
  value:/value="([^"]*)"/.exec(attrs)?.[1]||'',checked:/\schecked(?:\s|$)/.test(attrs),
  dataset:{},style:{setProperty(){}},textContent:'',scrollHeight:0,
  classList:{contains:x=>classes.has(x),add:x=>classes.add(x),remove:x=>classes.delete(x),
   toggle(x,on){if(on)classes.add(x);else classes.delete(x)}},
  setAttribute(k,v){this[k]=String(v)},getAttribute(k){return this[k]??null},
  addEventListener(){},scrollTo(){},focus(){ctx.document.activeElement=this},
  querySelector(sel){return sel==='span'?(this.label??={textContent:strings['agent.sam']}):null},
  get innerHTML(){return html},set innerHTML(v){html=v;parse(v)},
 };
 return nodes[id]=n;
}
function parse(html){
 for(const match of html.matchAll(/<([a-z]+)\b([^>]*\bid="([^"]+)"[^>]*)>/g)) makeNode(match[3],match[2]);
 const phone=/<select id="agPhone"[\s\S]*?<\/select>/.exec(html)?.[0];
 if(phone) nodes.agPhone.value=/<option value="([^"]+)" selected/.exec(phone)?.[1]||'';
}
for(const id of ['mTitle','mBody','mActs','modal'])makeNode(id);
nodes.modal.classList.add('on');
const ctx={console,toolsRegister(){},S:{active:'one',devices:[{serial:'one',name:'Первый',online:true},{serial:'two',name:'Второй',online:true}]},
 $:id=>nodes[id],t:(k,v)=>(strings[k]||k).replace(/\{(\w+)\}/g,(m,n)=>v?.[n]??m),
 esc:s=>String(s??'').replace(/[&<>"]/g,c=>'&#'+c.charCodeAt(0)+';'),
 document:{activeElement:null,body:{contains:()=>true},addEventListener:(name,fn)=>events[name]=fn},
 store:{get:(k,d)=>saved[k]??d,set:(k,v)=>saved[k]=v},
 setText:(n,v)=>n.textContent=v,setHTML:(n,v)=>{n.innerHTML=v},
 emptyBig:({title,text})=>`<div>${title}<p>${text}</p></div>`,matchMedia:()=>({matches:true}),
 toast:(...args)=>toasts.push(args),closeModal(){nodes.modal.classList.remove('on')},
 setTimeout(){},Image:class {set src(v){frames.push(v)}},
 api:(url,options={})=>new Promise((resolve,reject)=>requests.push({url,options,resolve,reject})),
 armConfirm(btn,label){if(btn.dataset.armed)return true;btn.dataset.armed='1';btn.dataset.label=btn.querySelector('span').textContent;btn.querySelector('span').textContent=label;btn.classList.add('armed');return false},
};
ctx.window=ctx;vm.createContext(ctx);vm.runInContext(fs.readFileSync(process.argv[1],'utf8'),ctx);
const read=s=>vm.runInContext(s,ctx),json=v=>JSON.parse(JSON.stringify(v));
ctx.agentBuild();
const tick=()=>new Promise(resolve=>setImmediate(resolve));
const recipe={key:'draft',meta:{name:'Черновик'},steps:[{kind:'key',args:{name:'back'}}]};
const result={recipe,steps:recipe.steps};
"""


def run_js(script):
    result = subprocess.run(
        [require_node(), "-e", HARNESS + "\n(async()=>{\n" + script
         + "\n})().catch(e=>{console.error(e);process.exitCode=1;});", str(JS), str(STRINGS)],
        capture_output=True, text=True,
    )
    assert result.returncode == 0, result.stdout + result.stderr


def test_modes_preserve_context_and_never_grant_execution():
    run_js(r"""
assert.equal(nodes.agStart.hidden,false);
assert.equal(nodes.agPlanBtn.hidden,true,'compose belongs to draft mode');
assert.equal(nodes.agAutoControls.hidden,false);
nodes.agTask.value='Сохранить мою задачу';nodes.agPhone.value='two';
read('AGENT.plan={steps:[{kind:"key",args:{name:"back"}}],recipe:{key:"kept"},serial:"two",task:"Сохранить мою задачу"}');
const plan=read('AGENT.plan'),state=read('AGENT.st'),beforeFrames=frames.length;
ctx.agentToggleAuto(nodes.agAuto);assert(nodes.agAuto.dataset.armed);
ctx.agentSetMode('draft');
assert.equal(read('AGENT.mode'),'draft');assert.equal(read('AGENT.st'),state);
assert.equal(read('AGENT.plan'),plan);assert.equal(nodes.agTask.value,'Сохранить мою задачу');assert.equal(nodes.agPhone.value,'two');
assert.equal(nodes.agStart.hidden,true);assert.equal(nodes.agAutoControls.hidden,true);assert.equal(nodes.agBar.hidden,true);
assert.equal(nodes.agPlanSave.hidden,false);assert.equal(nodes.agPlanBtn.hidden,true);
assert.equal(nodes.agModeDraft.checked,true);assert.equal(nodes.agModeLive.checked,false);
assert.equal(nodes.agAuto.dataset.armed,undefined,'leaving mode cancels pending auto permission');
ctx.agentToggleAuto(nodes.agAuto);assert.equal(read('AGENT.st.auto'),false,'draft cannot authorize execution');
ctx.agentStart();assert.equal(read('AGENT.st.phase'),'idle','hidden live action is guarded');
ctx.agentSetMode('live');
assert.equal(nodes.agStart.hidden,false);assert.equal(nodes.agPlanSave.hidden,true);
assert.equal(nodes.agAutoControls.hidden,false);assert.equal(read('AGENT.plan'),plan);
assert.equal(requests.length,0);assert.equal(frames.length,beforeFrames,'mode selection only changes presentation');
ctx.agentToggleAuto(nodes.agAuto);assert.equal(read('AGENT.st.auto'),false,'new live permission needs both clicks');
ctx.agentToggleAuto(nodes.agAuto);assert.equal(read('AGENT.st.auto'),true);
ctx.agentSetMode('draft');ctx.agentSetMode('live');assert.equal(read('AGENT.st.auto'),true,'explicitly granted choice survives a mode visit');
""")


def test_draft_keyboard_busy_save_and_failure_flow():
    run_js(r"""
nodes.agTask.value='Сделай шаг';ctx.agentSetMode('draft');
ctx.agentFieldKey({key:'Enter',target:nodes.agTask,preventDefault(){},stopPropagation(){}});
assert.equal(requests.length,1);assert.equal(requests[0].url,'/api/vlm/plan');
assert.deepEqual(JSON.parse(requests[0].options.body),{serial:'one',task:'Сделай шаг'});
assert.equal(read('AGENT.st.phase'),'idle');assert.equal(read('AGENT.planBusy'),true);
assert.equal(nodes.agPlanBtn.disabled,true);assert.equal(nodes.agPhone.disabled,true);assert.equal(nodes.agTask.disabled,true);
assert.equal(nodes.agModeLive.disabled,true);ctx.agentSetMode('live');assert.equal(read('AGENT.mode'),'draft');
ctx.agentStart();ctx.agentPlan();assert.equal(requests.length,1,'busy draft cannot start or duplicate work');
requests[0].resolve(result);await tick();
assert.equal(read('AGENT.planBusy'),false);assert.equal(nodes.agPlanSave.hidden,false);assert.equal(nodes.agPlanBtn.hidden,true);
assert.equal(nodes.agStart.hidden,true);assert.equal(nodes.agPlanSave.disabled,false);
assert(nodes.agPlanOut.innerHTML.includes('Составить заново'));
assert.equal(nodes.agTask.disabled,false);assert.equal(nodes.agModeLive.disabled,false);
const save=ctx.agentPlanSave();ctx.agentPlanSave();
assert.equal(requests.filter(r=>r.url==='/api/recorder/save').length,1,'save cannot be duplicated');
assert.equal(nodes.agPlanSave.disabled,true);
const firstSave=requests.find(r=>r.url==='/api/recorder/save');firstSave.reject(Error('offline'));await save;
assert.equal(nodes.agPlanSave.disabled,false);assert.equal(read('AGENT.plan.saved'),undefined,'failed save keeps retry');
const retry=ctx.agentPlanSave();requests.at(-1).resolve({});await retry;
assert.equal(read('AGENT.plan.saved'),true);assert.equal(nodes.agPlanSave.disabled,true);
assert(nodes.agPlanSave.innerHTML.includes('Черновик сохранён'));
ctx.agentSetMode('live');ctx.agentSetMode('draft');assert.equal(read('AGENT.plan.saved'),true);
""")


def test_draft_tracks_input_context_and_handles_empty_or_failed_response():
    run_js(r"""
nodes.agTask.value='Исходная задача';ctx.agentSetMode('draft');
let pending=ctx.agentPlan();requests[0].resolve(result);await pending;
const plan=read('AGENT.plan');
nodes.agTask.value='Другая задача';ctx.agentSetupChanged();
assert.equal(nodes.agPlanSave.hidden,true,'changed task must not save an unrelated draft as if current');
assert.equal(nodes.agPlanBtn.hidden,false);assert.equal(read('AGENT.plan'),plan,'editing never drops prior draft');
nodes.agTask.value='Исходная задача';ctx.agentSetupChanged();assert.equal(nodes.agPlanSave.hidden,false);
pending=ctx.agentPlan();requests.at(-1).resolve({steps:[],recipe:null});await pending;
assert(read('AGENT.plan.error'),'empty response is a visible recoverable failure');
assert.equal(nodes.agPlanBtn.hidden,false);assert.equal(nodes.agPlanSave.hidden,true);
pending=ctx.agentPlan();requests.at(-1).reject(Error('Модель недоступна'));await pending;
assert(nodes.agPlanOut.innerHTML.includes('Модель недоступна'));assert.equal(nodes.agPlanBtn.disabled,false);
""")


def test_live_confirmation_stop_and_saved_draft_survive_mode_guards():
    run_js(r"""
nodes.agTask.value='Живая задача';read('AGENT.plan={recipe:{key:"keep"},steps:[],task:"Черновик",serial:"two"}');
const draft=read('AGENT.plan');ctx.agentStart();assert.equal(requests[0].url,'/api/vlm/agent/step');
assert.equal(read('AGENT.plan'),draft,'live run must retain the separate draft');
requests[0].resolve({action:{kind:'key',name:'back'},why:'Назад'});await tick();
assert.equal(read('AGENT.st.phase'),'proposed');assert.equal(nodes.agRun.hidden,false);assert.equal(nodes.agStop.hidden,false);
ctx.agentSetMode('draft');assert.equal(read('AGENT.mode'),'live');assert.equal(read('AGENT.st.phase'),'proposed');
const before=requests.length;await ctx.agentPlan();assert.equal(requests.length,before,'draft handler cannot interrupt a live session');
assert.equal(nodes.agSetup.hidden,true);ctx.agentSend({type:'execute'});
assert.equal(requests.at(-1).url,'/api/vlm/agent/do');assert.equal(read('AGENT.st.phase'),'doing');
ctx.agentSend({type:'stop'});assert.equal(read('AGENT.st.phase'),'stopped');
requests.at(-1).resolve({});await tick();assert.equal(read('AGENT.st.phase'),'stopped');assert.equal(read('AGENT.st.history.length'),1);
ctx.agentReset();ctx.agentSetMode('draft');assert.equal(read('AGENT.plan'),draft,'new live task does not erase the draft');
""")


def test_examples_only_offer_help_for_an_empty_idle_task():
    run_js(r"""
assert.equal(nodes.agChips.hidden,false);
ctx.agentChip({textContent:'Задача из примера'});
assert.equal(nodes.agTask.value,'Задача из примера');
assert.equal(nodes.agChips.hidden,true,'examples disappear once a task is chosen');
nodes.agTask.value='   ';ctx.agentSetupChanged();
assert.equal(nodes.agChips.hidden,false,'clearing task restores examples');
read('AGENT.plan={steps:[],recipe:{key:"kept"},serial:"one",task:"Черновик"}');ctx.agentSetMode('draft');
assert.equal(nodes.agChips.hidden,true,'existing draft keeps examples out of its review');
read('AGENT.plan=null;AGENT.st.phase="thinking"');ctx.agentPaint(read('AGENT.st'));
assert.equal(nodes.agChips.hidden,true,'active session never offers task replacements');
""")
