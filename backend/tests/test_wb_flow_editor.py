import pytest
from farm.ui import selectors, tree
from test_scope_js import node as record
from test_branch import РазвилкаCtx
from test_functional_async_ownership_js import RUN_PANEL_SETUP, run_js
from test_mode_regressions_js import run_js as run_editor


def test_sticky_field_beats_product_and_keyboard_is_not_a_modal():
    ns = tree.parse("""<hierarchy>
    <node package="com.github.uiautomator" resource-id="android:id/parentPanel" bounds="[0,900][1000,970]">
      <node package="com.github.uiautomator" resource-id="com.github.uiautomator:id/keyboard" bounds="[0,900][1000,970]"/>
    </node>
    <node package="shop" bounds="[0,0][1000,1000]">
      <node package="shop" resource-id="shop:id/action_bar_root" bounds="[0,0][1000,1000]"/>
      <node package="shop" resource-id="productCard_2" text="Термос" clickable="true" bounds="[100,65][300,85]"/>
      <node package="shop" resource-id="searchInputField" clickable="true" bounds="[50,35][900,92]"/>
    </node></hierarchy>""", 1000, 1000)
    assert tree.modal_root(ns) is None
    assert tree.node_at(ns, .25, .075).resource_id == "searchInputField"
    result = record("""
       console.log(JSON.stringify([recHit(.25,.075,DUMP).resourceId,recAnchorFeatures(DUMP)]))
    """, {"nodes": selectors.to_payload(ns)})
    assert result == ['searchInputField', ['resourceId="searchInputField"']]


def test_branch_name_and_loop_count_are_bound_to_own_step():
    ctx = РазвилкаCtx([dict(text="Каталог")])
    ctx._situation_leaf = object()
    branch, loop = {}, {}
    ctx._flow_trace = (ctx._situation_leaf, branch)
    ctx.which_screen({"Каталог": [dict(text="Каталог")]}, timeout=0, strict=True)
    ctx._flow_trace = (ctx._situation_leaf, loop)
    for _ in ctx.loop(times=2):
        ctx._flow_trace = (ctx._situation_leaf, {})
    assert branch == {"matched_screen": "Каталог"}
    assert loop == {"iterations": 2}


@pytest.mark.parametrize("kind", ["chance", "if_phone"])
def test_single_condition_sends_its_body_but_not_following_step(kind):
    run_js(['recorder.js', 'blocks.js', 'steptools.js'], RUN_PANEL_SETUP + """
REC.steps=[{id:1,kind:KIND,args:KIND==='chance'?{percent:10}:{check:'offline'}},
 {id:2,parent:1,kind:'sleep',args:{seconds:1}},{id:3,kind:'sleep',args:{seconds:2}}];
node('runNote');recRunStep(0);release({ok:true,errors:[],warnings:[]});await flushRun();
const sent=calls.find(c=>c.url==='/api/run').data;
assert.equal(sent.start_step,0);assert.equal(sent.stop_step,2);
""".replace('KIND', repr(kind)))


def test_empty_pair_in_loop_does_not_invent_steps():
    run_editor(['recorder.js','blocks.js','fork-builder.js'], """
REC.steps=[{id:1,kind:'loop',args:{times:2}}];REC.nextId=2;REC.insertAfter=1;REC.on=true;
recSave=recRender=recRevealBlock=()=>{};forkOpen();
assert.equal(REC.steps.length,3);
const [loop,yes,no]=REC.steps;
assert.equal(yes.parent,1);assert.equal(no.parent,1);
assert.equal(no.args.otherwise,true);assert.equal(yes.args.pair_id,no.args.pair_id);
assert.equal(REC.open,yes.id);assert.equal(REC.insertAfter,yes.id);
""")


def test_execution_options_only_summarize_non_defaults():
    run_editor(['recorder.js', 'blocks.js', 'stepfail.js', 'steptools.js'], """
const item={id:2,kind:'key',args:{name:'back'}};
REC.steps=[item];
const plain=recExecutionOptions(item);
assert.ok(plain.startsWith('<details class="rs-more"><summary>rec.repeat_failure</summary>'));
assert.ok(plain.includes('recRepeat2'));
REC.steps.unshift({id:1,kind:'loop',args:{times:3}});
Object.assign(item,{parent:1,retries:1,optional:true});
const summary=recExecutionOptions(item).split('</summary>')[0];
assert.ok(summary.includes('rec.run_count'));
assert.ok(summary.includes('rec.attempt_count'));
assert.ok(summary.includes('rec.skip_failure'));
""")


def test_trial_shows_only_the_executed_branch():
    run_editor(['recorder.js', 'steptools.js'], """
REC.steps=[{id:1,args:{pair_id:'pair'}},{id:2,parent:1},
           {id:3,args:{pair_id:'pair',otherwise:true}},{id:4,parent:3}];
const result=stFlowSummary([0,2,3].map(i=>({i,status:'ok'})));
assert.ok(result.includes('trial.else_used'));
assert.ok(!result.includes('trial.if_used'));
""")


def test_only_exact_builtin_actions_can_hide_the_command():
    run_editor(['recorder.js'], """
const step={id:1,kind:'shell',args:{cmd:'svc wifi enable'}};
assert.equal(recLabel(step),'rec.wifi_enable');
assert.ok(recValueEditor(step).startsWith('<details'));
step.args.cmd+=' && echo test';
assert.ok(recLabel(step).includes('&& echo test'));
assert.ok(!recValueEditor(step).startsWith('<details'));
assert.equal(recSystemAction('pm clear org.example;echo'), '');
""")
