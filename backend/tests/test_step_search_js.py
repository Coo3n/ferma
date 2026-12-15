"""Step search and the compact selection toolbar do not change a recipe."""
import subprocess
from pathlib import Path

from _node import require_node


def test_step_search_in_stages_and_nested_blocks():
    root = Path(__file__).resolve().parents[2] / "frontend"
    script = r"""
const assert=require("node:assert/strict"), fs=require("fs"), vm=require("vm");
const steps=Array.from({length:24},(_,i)=>({id:i+30,uid:"s"+i,kind:"type",label:"Текст "+(i+1),args:{}}));
steps[0].stage=steps[1].stage={id:"one",title:"Выбор фото"};
steps[1].label="Нажать «Вперёд»";
steps[5].label="Нажать «Вперёд»";
const before=JSON.stringify(steps);
const nodes={stepQuery:{value:""},stepArrows:{},stepMatches:{},stepFinder:{}};
const list=nodes.recSteps={scrollTop:0,getBoundingClientRect:()=>({top:100,height:300})};
let hidden=true, active=null, renders=0;
const row={classList:{contains:()=>hidden,remove:()=>active=null,add:()=>active=1},
    querySelector:()=>({getBoundingClientRect:()=>({top:410,height:44})})};
list.querySelector=selector=>selector==='.selbar'?null:row;
const ctx={REC:{steps,open:32,fold:new Set([30]),view:'list',sel:new Set([32])},
    $:id=>nodes[id],recLabel:s=>s.label,blockOf:s=>[s],blockChain:s=>s===steps[1]?[30]:[],
    recRender:()=>{hidden=false;renders++;ctx.stepSearchSync()}};
vm.createContext(ctx);
for(const name of ["scenario-stages","step-search"]) vm.runInContext(fs.readFileSync("js/"+name+".js","utf8"),ctx);
vm.runInContext("STAGES.closed.add('s0')",ctx);
ctx.stepSearchSync();
assert.equal(nodes.stepFinder.hidden,false);
for(const q of ["2","шаг 2","№ 2","#2"]) assert.equal(ctx.stepMatchesFor(q)[0],steps[1]);
assert.equal(ctx.stepMatchesFor("0").length,0);
assert.equal(ctx.stepMatchesFor("25").length,0);
assert.equal(ctx.stepMatchesFor("тЕкСт Ввод").length,22);
assert.equal(ctx.stepMatchesFor("ФОТО выбор").length,2);
nodes.stepQuery.value="вперед";
ctx.stepSearch();
assert.equal(nodes.stepMatches.textContent,"1 / 2");
assert.equal(renders,1);assert(ctx.REC.fold.size===0);
assert(vm.runInContext("!STAGES.closed.has('s0')",ctx));
assert(active && list.scrollTop>0);
ctx.stepSearch(1); assert.equal(nodes.stepMatches.textContent,"2 / 2");
ctx.stepSearch(1); assert.equal(nodes.stepMatches.textContent,"1 / 2");
ctx.stepSearch(-1); assert.equal(nodes.stepMatches.textContent,"2 / 2");
nodes.stepQuery.value="пустой результат";ctx.stepSearch();
assert.equal(nodes.stepMatches.textContent,"Не найдено");
assert(nodes.stepArrows.hidden);
ctx.stepSearchKey({key:"Escape",preventDefault(){},stopPropagation(){}});
assert.equal(nodes.stepQuery.value,"");
assert.equal(ctx.REC.open,32);assert(ctx.REC.sel.has(32));
assert.equal(JSON.stringify(steps),before);
nodes.stepQuery.value="22";ctx.REC.edit={key:"another"};ctx.stepSearchSync();
assert.equal(nodes.stepQuery.value,"");
ctx.REC.steps=steps.slice(0,7);ctx.stepSearchSync();assert(nodes.stepFinder.hidden);
"""
    result = subprocess.run([require_node(), "-e", script], cwd=root, capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
