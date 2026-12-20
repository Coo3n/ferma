"""Saved scenario navigation keeps nested rows visible and uses only rendered labels."""
from pathlib import Path
import subprocess

from _node import require_node


def test_saved_step_navigation():
    script = r"""
const assert = require('node:assert/strict'), vm = require('vm'), fs = require('fs');
const ctx = {t:(key, args)=>args ? key+' '+args.n : key, esc:String};
vm.createContext(ctx);
vm.runInContext(fs.readFileSync(process.argv[1],'utf8'),ctx);
const input={value:''}, counter={}, pane={scrollTop:0,getBoundingClientRect:()=>({top:0,bottom:400})};
const buttons=['-1','1'].map(jump=>({dataset:{jump},setAttribute(){}}));
const bar={querySelector:s=>s==='input'?input:counter, querySelectorAll:()=>buttons,offsetHeight:64};
const rows=Array.from({length:120},(_,i)=>({
 textContent:i%30===0?'Этап поиска '+i:i===119?'Прокрутить страницу':'Ввод запроса',
 querySelector:()=>i%30===0,
 getBoundingClientRect(){const top=i*48-pane.scrollTop;return {top,bottom:top+48}},
 setAttribute(){this.active=true}, removeAttribute(){this.active=false}
}));
const box={querySelector:()=>bar,querySelectorAll:()=>rows,closest:()=>pane};
const current=()=>rows.findIndex(r=>r.active);
ctx.scBindStepNavigator(box);
assert.equal(current(),-1);assert.equal(counter.textContent,'editor.stage_count 4');
buttons[1].onclick();assert.equal(current(),0);
buttons[1].onclick();assert.equal(current(),30);
assert.equal(rows[30].getBoundingClientRect().top,72);
ctx.scBindStepNavigator(box);assert.equal(current(),30,'unchanged render must preserve navigation');
input.value='№120';input.oninput();assert.equal(current(),119);assert(buttons[0].disabled);
input.value='ПоИсКа этап';input.oninput();assert.equal(current(),0);assert.equal(counter.textContent,'1 / 4');
bar.onkeydown({target:input,key:'Enter',shiftKey:true,preventDefault(){}});assert.equal(current(),90);
buttons[1].onclick();assert.equal(current(),0);
input.value='121';input.oninput();assert.equal(current(),-1);assert.equal(counter.textContent,'scen.jump_empty');
input.value='';input.oninput();assert.equal(current(),-1);assert.equal(buttons[1].disabled,false);
const flat=rows.slice(0,10).map(row=>({...row,querySelector:()=>null}));
bar.onkeydown=null;box.querySelectorAll=()=>flat;
ctx.scBindStepNavigator(box);assert.equal(counter.textContent,'scen.jump_steps 10');
buttons[0].onclick();assert.equal(flat.findIndex(r=>r.active),9);
"""
    path = Path(__file__).resolve().parents[2] / "frontend/js/scenarios.js"
    result = subprocess.run([require_node(), "-e", script, str(path)], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr


def test_scenario_list_hit_requires_matching_step_numbers():
    script = r"""
const assert = require('node:assert/strict'), vm = require('vm'), fs = require('fs');
let jumped = null;
const input = {oninput(){jumped = this.value}};
const box = {querySelector:s=>s==='#scStepSearch' ? input : null};
const recipe = {steps:Array.from({length:20},(_,i)=>({text:'step '+i}))};
const ctx = {window:{},S:{scenario:'a'},api:async()=>recipe,BLOCK_KINDS:{},esc:String,t:key=>key,
    $:id=>id==='scSteps' ? box : null,setHTML(){}};
vm.createContext(ctx);
vm.runInContext(fs.readFileSync(process.argv[1],'utf8'),ctx);
ctx.scStepText=st=>st.text;ctx.scStepVisual=()=>'';
(async()=>{
 const sc={key:'a',editable:true,steps_text:recipe.steps};
 await ctx.renderScenarioSteps(sc,12);assert.equal(jumped,'13');
 jumped=null;await ctx.renderScenarioSteps({...sc,steps_text:recipe.steps.slice(1)},12);
 assert.equal(jumped,null);
})().catch(err=>{console.error(err);process.exit(1)});
"""
    path = Path(__file__).resolve().parents[2] / "frontend/js/scenarios.js"
    result = subprocess.run([require_node(), "-e", script, str(path)], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
