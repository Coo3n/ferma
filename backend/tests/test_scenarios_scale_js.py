"""Large scenario lists must keep their selection and present only current steps."""
from pathlib import Path
import subprocess

from _node import require_node


def run_js(body):
    script = r"""
const assert = require('node:assert/strict'), vm = require('vm'), fs = require('fs');
const nodes = {scList:{}, scTools:{}, scCards:{}, scRanges:{}, scSteps:{},
    scKind:{}, scQ:{focus(){this.focused = true;}}};
const S = {scenariosLoaded:true, scenarios:[], scenario:null};
const ctx = {S, window:{}, document:{querySelectorAll:()=>[]}, BLOCK_KINDS:{},
    $:id=>nodes[id], esc:String, t:key=>key, renderRunbar(){},
    setHTML:(node,html)=>{node.innerHTML=html;}};
vm.createContext(ctx);
vm.runInContext(fs.readFileSync('js/scenarios.js','utf8') +
    ';this.filter = SC_FILTER; this.cache = scRecipeCache;', ctx);
ctx.renderParams=()=>{};
(async()=>{
""" + body + "\n})().catch(err=>{console.error(err);process.exit(1);});"
    result = subprocess.run(
        [require_node(), "-e", script],
        cwd=Path(__file__).resolve().parents[2] / "frontend",
        capture_output=True, text=True, timeout=15,
    )
    assert result.returncode == 0, result.stderr


def test_search_restore_selection_reorder_and_shrink():
    run_js(r"""
S.scenarios = Array.from({length:568}, (_,i)=>({key:'s'+i, name:'Проект '+i, failed:i%2}));
ctx.scRenderList();
const count = ()=>(nodes.scCards.innerHTML.match(/data-kbd/g)||[]).length;
assert.equal(count(),50);
assert.match(nodes.scRanges.innerHTML,/551–568/);
ctx.pickScenario('s567');
assert.equal(ctx.filter.page,11);
assert.equal(count(),18);
assert.match(nodes.scCards.innerHTML,/aria-pressed="true"\s+onclick="pickScenario\('s567'\)/);
ctx.filter.q='567 проЕКТ';
ctx.scFilterChanged();
assert.equal(count(),1);
assert.equal(ctx.filter.page,0);
ctx.scResetFilters();
assert.equal(ctx.filter.page,11);
assert(nodes.scQ.focused);
nodes.scCards.querySelector=()=>({isConnected:false});
ctx.api=async()=>[S.scenarios.at(-1), ...S.scenarios.slice(0,-1)];
await ctx.loadScenarios(true);
assert.equal(ctx.filter.page,0);
assert.equal(S.scenario,'s567');
ctx.scPageChange('4');
nodes.scCards.querySelector=()=>null;
await ctx.loadScenarios(true);
assert.equal(ctx.filter.page,4,'refresh should not interrupt browsing another page');
ctx.api=async()=>S.scenarios.slice(0,7);
await ctx.loadScenarios(true);
assert.equal(ctx.filter.page,0);
assert.equal(count(),7);
assert(!nodes.scRanges.innerHTML.includes('scPage'));
""")


def test_refresh_unknown_revision_no_flash_and_switch_race():
    run_js(r"""
const current={key:'a',name:'A',editable:true}, other={key:'b',name:'B',editable:true};
const recipe=text=>({steps:[{text}]});
const box=nodes.scSteps;
ctx.scStepText=st=>st.text;
ctx.scStepVisual=()=>'';
S.scenario='a';
let finish, pending;
ctx.api=path=>path.startsWith('/api/scenarios') ? [current,other] :
    new Promise(resolve=>{finish=resolve;});
ctx.renderParams=()=>{pending=ctx.renderScenarioSteps(current);};
await ctx.loadScenarios();
finish(recipe('before-edit')); await pending;
assert.match(box.innerHTML,/before-edit/);
await ctx.loadScenarios(true);
assert.match(box.innerHTML,/before-edit/,'never replace steps with a loader while refreshing');
finish(recipe('after-edit')); await pending;
assert.match(box.innerHTML,/after-edit/);
await ctx.loadScenarios(true);
const oldFinish=finish, oldPending=pending;
S.scenario='b';
const latest=ctx.renderScenarioSteps(other);
assert(!box.innerHTML.includes('after-edit'),'do not show steps from A under B');
finish(recipe('correct')); await latest;
oldFinish(recipe('late')); await oldPending;
assert.match(box.innerHTML,/correct/);
assert(!ctx.cache.has('a'),'late response must not repopulate invalidated recipe cache');
""")
