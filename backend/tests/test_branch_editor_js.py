"""Branch settings keep their recording semantics when the editor is opened."""
from test_mode_regressions_js import run_js


FILES = ['recorder.js', 'blocks.js', 'stepfail.js', 'steptools.js', 'findhow.js']


def test_branch_preview_disclosures_and_legacy_settings():
    run_js(FILES, r'''
const step = {id:12,kind:'branch',args:{name:'Delivery'},report:false,shot:'fixture-frame',
  arms:[{name:'Map',any:['resourceId="wb:id/deliveryMap"', 'text="Pickup"'],run:'lost'}]};
REC.steps = [step];
REC.edit = {key:'this',meta:{}};
S.scenarios = [{key:'this',name:'Recursive'}, {key:'ok',name:'Pickup'}];
const before = JSON.stringify(step);
const html = recStepBody(step, 0);
assert.equal(JSON.stringify(step),before);
assert.equal(html.split('fixture-frame').length,2);
assert(html.includes('data-policy="continue"') && html.includes('value="continue" selected'));
assert(!html.includes('type="checkbox" checked'));
assert(html.includes('recBranchAdd(12)') && !html.includes('recBranchDrop('));
assert(html.includes('value="lost" selected') && html.includes('value="ok"') && !html.includes('Recursive'));
assert(html.includes('<details class="rs-branch-features">'));
assert(html.includes('Признаки экрана · 2'));
const form = html.split('<details class="rs-more">')[0];
assert(form.includes('deliveryMap'));
assert(!form.replace(/<details[\s\S]*?<\/details>/g, '').includes('deliveryMap'));
assert(html.includes('recBranchRename(12,') && !html.includes('rs-code') && !html.includes('ctx.which_screen'));
globalThis.ACT_DEBUG=true;
assert(recStepBody(step, 0).includes('ctx.which_screen'));
''')


def test_branch_max_replaces_add_with_per_route_removal_and_keeps_unknown_policy():
    run_js(FILES, r'''
const step = {id:12,kind:'branch',args:{name:'Delivery',on_unknown:'ask'},report:true,
  arms:Array.from({length:REC_ARMS_MAX},(_,i)=>({name:'Map '+i,any:['text="Map"'],run:''}))};
REC.steps = [step];
const html=recBranchEditor(step);
assert(!html.includes('recBranchAdd('));
assert.equal(html.split('recBranchDrop(').length,REC_ARMS_MAX+1);
assert(html.includes('value="ask" selected') && html.includes('data-policy="ask"'));
assert(html.includes('type="checkbox" checked'));
assert(!html.includes('rs-branch-preview'));
recSave=()=>{};
recBranchPolicy(12, 'fail');
assert(recBranchEditor(step).includes('value="fail" selected'));
assert.equal(step.report,true);
assert.equal(step.args.strict,true);
''')


def test_branch_repeated_capture_and_similar_titles():
    run_js(FILES, r"""
const step = {id:12,kind:'branch',args:{},arms:[
    {name:'Товар',any:['text="А"']}, {name:'Товар 2',any:['text="Б"']}]};
REC.steps=[step];
recRender=()=>{};recSave=()=>{};toast=()=>{};
recBranchArm=async()=>({name:'Товар',any:['text="Б"'],run:''});
await recBranchAdd(12);
assert.equal(step.arms.length,2);
recBranchArm=async()=>({name:'Товар',any:['text="В"'],run:''});
await recBranchAdd(12);
assert.equal(step.arms[2].name,'Товар 3');
""")
