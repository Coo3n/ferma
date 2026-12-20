"""Trial settings survive disclosure/close while asynchronous ownership stays strict."""
from test_functional_async_ownership_js import RUN_PANEL_SETUP, run_js
from test_mode_regressions_js import run_js as run_mode_js
import json
import pytest
from test_recorder_keyboard_clipboard_js import BODY, SETUP, _validate_payload


def test_reopening_panel_preserves_selected_step_and_trial_values():
    run_js(['recorder.js', 'blocks.js', 'steptools.js'], RUN_PANEL_SETUP + r'''
recRunOpen();const selected=$('runFrom');selected.value='5';
selected.selectedOptions=[{dataset:{id:'6'}}];$('runOnly').checked=true;
$('runShots').checked=false;stSetSpeed('0.5');
recRunOpen();assert.equal($('runFrom'),selected,'opening an open panel must not replace its inputs');
recRunClose();REC.steps.unshift({id:99,kind:'sleep',args:{seconds:2}});recRunOpen();
assert.equal($('runFrom').value,'6','restore the selected step identity after insertion');
assert.equal($('runOnly').checked,true);assert.equal($('runShots').checked,false);
assert.equal(REC.runSpeed,'0.5');
const pending=recRunGo();release({ok:true,errors:[],warnings:[]});await pending;
const sent=calls.find(c=>c.url==='/api/run').data;
assert.equal(sent.start_step,6);assert.equal(sent.stop_step,7);
assert.equal(sent.speed,0.5);assert.equal(sent.step_shots,false);
''')


def test_launch_is_hidden_while_starting_or_active_and_returns_after_completion():
    run_mode_js(['recorder.js', 'blocks.js', 'steptools.js'], r'''
setHTML=(el,html)=>{el.innerHTML=html};node('btnRunGo').classList.toggle=()=>{};
stRunChips=()=>'';stRunResult=()=> 'done';REC.steps=[{id:1,kind:'sleep',args:{seconds:1}}];
REC.runStarting=true;stRunRenderStatus();
assert.equal(node('btnRunGo').hidden,true);assert.equal(node('btnRunGo').disabled,true);
assert.ok(node('runStatus').innerHTML.length,'pre-dispatch wait must remain visible');
REC.runStarting=false;REC.run={active:true,job:{id:'accepted',status:'running',step_index:0,step_total:1}};
stRunRenderStatus();assert.equal(node('btnRunGo').hidden,true);
assert.ok(node('runStatus').innerHTML.includes('cancelJob'), 'accepted run keeps its stop control');
REC.run.active=false;REC.run.job.status='passed';stRunRenderStatus();
assert.equal(node('btnRunGo').hidden,false);assert.equal(node('btnRunGo').disabled,false);
''')


def test_open_panel_does_not_transfer_single_step_choice_to_another_editor():
    run_js(['recorder.js', 'blocks.js', 'steptools.js'], RUN_PANEL_SETUP + r'''
recRunOpen();$('runFrom').value='5';$('runOnly').checked=true;
REC.edit={key:'another',meta:{name:'Another'}};REC.editRequest++;
recRunOpen();assert.equal($('runFrom').value,'0');assert.equal($('runOnly').checked,false);
const pending=recRunGo();release({ok:true,errors:[],warnings:[]});await pending;
const sent=calls.find(c=>c.url==='/api/run').data;
assert.equal(sent.source_scenario,'another');assert.equal(sent.start_step,0);assert.equal(sent.stop_step,null);
''')


def test_removed_selected_step_requires_explicit_choice_before_quick_trial():
    run_js(['recorder.js', 'blocks.js', 'steptools.js'], RUN_PANEL_SETUP + r'''
recRunOpen();$('runFrom').value='5';$('runOnly').checked=true;recRunClose();
REC.steps.pop();recRunOpen();
assert.equal($('runFrom').value,'','a removed step must not become the first command');
assert.equal($('runOnly').checked,false);
const select=$('runFrom');select.selectedOptions=[{dataset:{}}];
// Replacing a real select's options selects the first option unless restored.
Object.defineProperty(select,'innerHTML',{set(){select.value='0'}});
stRunSyncOptions();assert.equal(select.value,'','editor repaint must keep the missing-step refusal');
await recRunQuick();await flushRun();assert.equal(calls.length,0);
recRunClose();recRunOpen();assert.equal($('runFrom').value,'','closing must not forget the missing selection');
$('runFrom').value='1';stRunNote();const pending=recRunGo();release({ok:true,errors:[],warnings:[]});await pending;
assert.equal(calls.find(c=>c.url==='/api/run').data.start_step,1);
''')


def test_missing_placeholder_built_before_restore_does_not_restore_single_step_mode():
    run_js(['recorder.js', 'blocks.js', 'steptools.js'], RUN_PANEL_SETUP + r'''
recRunOpen();$('runFrom').value='5';$('runOnly').checked=true;recRunClose();REC.steps.pop();
const syncOptions=stRunSyncOptions;
stRunSyncOptions=()=>{
  // An empty real select has value='' before its options are first populated.
  $('runFrom').value='';syncOptions();
  assert.equal($('runFrom').value,'','missing placeholder must already exist before restore');
  assert.equal($('runOnly').checked,false);
};
recRunOpen();assert.equal($('runOnly').checked,false,'restore must not re-enable the old single-step mode');
$('runFrom').value='1';stRunNote();const pending=recRunGo();release({ok:true,errors:[],warnings:[]});await pending;
const sent=calls.find(c=>c.url==='/api/run').data;
assert.equal(sent.start_step,1);assert.equal(sent.stop_step,null,'new explicit choice must not inherit the removed step mode');
''')


@pytest.mark.parametrize('also_head', [False, True])
def test_copy_command_preserves_its_simple_repeat_in_pasted_recipe(also_head):
    output = run_mode_js(['recorder.js', 'blocks.js', 'steptools.js'], BODY + r'''
REC.steps=[{id:10,kind:'loop',args:{times:7,pause_min:0.6,pause_max:0.6}},
 {id:11,kind:'type',parent:10,args:{value:'hello'}},{id:12,kind:'sleep',args:{seconds:1}}];
REC.sel=new Set(SELECTED);recStepsCopy();
REC.steps=[];REC.sel.clear();REC.nextId=20;recStepsPaste();
assert.equal(REC.steps.length,2,'copy the visible command count, without duplicating selected parent');
assert.equal(REC.steps[0].args.times,7);assert.equal(REC.steps[1].parent,REC.steps[0].id);
console.log(JSON.stringify(recPayload({name:'Repeated command'})));
'''.replace('SELECTED', json.dumps([10, 11] if also_head else [11])), SETUP)
    payload = _validate_payload(output)
    assert payload['steps'][0]['args'] == {'times': 7, 'pause_min': 0.6, 'pause_max': 0.6, 'span': 1}
    assert payload['steps'][1]['args']['value'] == 'hello'


@pytest.mark.parametrize('ordinary', [False, True])
@pytest.mark.parametrize('manual', [False, True])
def test_trial_of_repeated_command_includes_only_its_simple_wrapper(ordinary, manual):
    run_js(['recorder.js', 'blocks.js', 'steptools.js'], RUN_PANEL_SETUP + r'''
REC.steps=[{id:10,kind:'loop',args:{times:7,watch:ORDINARY}},
 {id:11,kind:'type',parent:10,args:{value:'hello'}},{id:12,kind:'sleep',args:{seconds:1}}];
node('runNote');
if(MANUAL){recRunOpen();$('runFrom').value='1';$('runOnly').checked=true;stRunNote();recRunGo();}
else recRunStep(1);
release({ok:true,errors:[],warnings:[]});await flushRun();
const sent=calls.find(c=>c.url==='/api/run').data;
assert.equal(sent.start_step,ORDINARY?1:0);assert.equal(sent.stop_step,2,'must exclude the unrelated next command');
assert.equal(sent.draft_recipe.steps[0].args.span,1);assert.equal(sent.draft_recipe.steps[0].args.times,7);
if(!ORDINARY)assert.ok($('runNote').textContent.includes('Повторить команду 7 раз'));
'''.replace('ORDINARY', str(ordinary).lower()).replace('MANUAL', str(manual).lower()))


def test_trial_feedback_prioritizes_errors_and_opens_the_step_not_the_phone():
    run_mode_js(['recorder.js', 'blocks.js', 'steptools.js'], r'''
recIcon=()=>'';REC.steps=[{id:1,kind:'sleep',args:{seconds:1}},{id:2,kind:'sleep',args:{seconds:1}}];
REC.issues=new Map([[0,[{level:'warning',text:'Notice'}]],[1,[{level:'error',text:'Problem'}]]]);
const feedback=node('runIssues');stRenderIssues();
assert(feedback.innerHTML.indexOf('Problem') < feedback.innerHTML.indexOf('Notice'));
assert(feedback.innerHTML.includes('stIssueOpen(1)'));
let opened=-1;recRunShow=i=>opened=i;
stIssueOpen(1);assert.equal(opened,1);
REC.issuesCurrent=()=>false;
stIssueOpen(0);assert.equal(opened,1,'never open a stale index');
assert.equal(feedback.innerHTML,'');
''')


def test_failed_single_step_never_retries_the_rest_of_the_scenario():
    run_mode_js(['recorder.js', 'blocks.js', 'steptools.js'], r'''
REC.steps=[{id:1,kind:'sleep',args:{seconds:1}},{id:2,kind:'sleep',args:{seconds:1}}];
const job={id:'job',status:'failed',step_index:0,timeline:[{i:0,status:'failed'},{i:1,status:'ok'}]};
REC.run={job,from:0,only:true,active:false};
let html=stRunResult(job);
assert(html.includes('recRunShow(0)'));assert(html.includes('recRunStep(0)'));
assert(!html.includes('recRunFrom('));
assert.equal(stRunChips(REC.run),'');
REC.run.only=false;assert(stRunResult(job).includes('recRunFrom(0)'));
job.error_info={kind:'operation_uncertain',title:'Unknown'};
assert(!stRunResult(job).includes('recRunFrom('));
REC.run.stale=true;assert(!stRunResult(job).includes('recRunShow('));
''')


def test_trial_preselects_after_whole_block_without_dispatch_and_preserves_choice():
    run_js(['recorder.js', 'blocks.js', 'steptools.js'], RUN_PANEL_SETUP + r'''
REC.steps[1]={id:2,kind:'loop',args:{times:3}};
REC.steps[2].parent=2;REC.steps[3].parent=2;
recRunOpen();$('runFrom').value='1';$('runOnly').checked=true;
const run=REC.run={job:{id:'result',status:'passed',timeline:[{i:1,status:'ok'}]},from:1,only:true};
assert.equal(stRunRange(1,true).label,'шаги 2–4');
stRunAdvance(run);assert.equal($('runFrom').value,'4');assert.equal(calls.length,0);
$('runFrom').value='0';stRunAdvance(run);assert.equal($('runFrom').value,'0');
$('runFrom').value='1';recRunClose();stRunAdvance(run);recRunOpen();
assert.equal($('runFrom').value,'4');assert.equal(calls.length,0);
assert.ok(stTrialReturnLink(run.job).includes('шаги 2–4'));
assert.equal(stTrialReturnLink({id:'another'}),'');
S.active='another';assert.equal(stTrialReturnLink(run.job),'');
''')


def test_partial_or_stale_trial_never_moves_the_cursor():
    run_js(['recorder.js', 'blocks.js', 'steptools.js'], RUN_PANEL_SETUP + r'''
recRunOpen();$('runOnly').checked=true;
for (const status of ['skipped','blind','failed']) {
    const run=REC.run={from:0,only:true,job:{status:'passed',timeline:[{i:0,status}]}};
    stRunAdvance(run);assert.equal($('runFrom').value,'0');
}
stRunAdvance({from:0,only:true,stale:true,job:{status:'passed'}});
assert.equal($('runFrom').value,'0');assert.equal(calls.length,0);
''')


@pytest.mark.parametrize('kind', ['operation_uncertain','operation_unavailable','account_screen_check'])
def test_unconfirmed_operation_requires_review_even_from_step_menu(kind):
    run_js(['recorder.js', 'blocks.js', 'steptools.js'], RUN_PANEL_SETUP + r'''
recRunOpen();
const run=REC.run={from:0,only:true,job:{status:'failed',error_info:{kind:KIND}}};
await recRunGo();recRunStep(0);await flushRun();
assert.equal(calls.length,0);
stRunReviewed();assert.equal(calls.length,0);
const pending=recRunGo();release({ok:true,errors:[],warnings:[]});await pending;
assert.equal(calls.filter(c=>c.url==='/api/run').length,1);
'''.replace('KIND',json.dumps(kind)))


def test_walkthrough_counts_only_verified_steps_and_closes_without_dispatch():
    run_js(['recorder.js', 'blocks.js', 'steptools.js'], RUN_PANEL_SETUP + r'''
REC.steps.length=3;stOpenWalkthrough();assert.equal($('runOnly').checked,true);
const result=(from,previous,status='ok')=>({from,only:true,previous,
    job:{status:'passed',timeline:[{i:from,status}]}});
const one=stTrialPassed(result(0));
assert.deepEqual([...one],[0]);
assert.deepEqual([...stTrialPassed(result(1,one,'skipped'))],[0]);
const two=stTrialPassed(result(1,one));
assert.deepEqual([...two],[0,1]);
assert.deepEqual([...stTrialPassed(result(1,two,'blind'))],[0]);
assert.deepEqual([...stTrialPassed(result(2))],[2]);
REC.run=result(2,two);$('runFrom').value='2';
assert.equal(stTrialFinished(),true);
assert.deepEqual([...stTrialPassed(REC.run)],[0,1,2]);
const serial=S.active;S.active='another';
assert.equal(stTrialPassed(REC.run).size,0);
assert.equal(stTrialFinished(),false);
S.active=serial;stTrialPrimary();assert.equal(REC.runOpen,false);
assert.equal(calls.length,0);
''')


def test_preview_only_highlights_a_unique_target_and_requires_a_unique_anchor():
    run_js(['recorder.js', 'blocks.js', 'steptools.js','vpick.js'], RUN_PANEL_SETUP + r'''
const nodes=[
 {id:0,parent:null,text:'',bounds:[0,0,1,1]},
 {id:1,parent:0,text:'QA003',bounds:[0,0,1,.4]},
 {id:2,parent:1,text:'Открыть',bounds:[0,0,.2,.1]},
 {id:3,parent:0,text:'QA004',bounds:[0,.5,1,1]},
 {id:4,parent:3,text:'Открыть',bounds:[0,.6,.2,.7]}];
const step={selector:{args:'text="Открыть"'}};
assert.equal(vpPreviewTarget(step,nodes),null);
step.within='text="QA003"';
assert.equal(vpPreviewTarget(step,nodes).id,2);
nodes[3].text='QA003';
assert.equal(vpPreviewTarget(step,nodes),null);
nodes[3].text='QA004';nodes[2].text='';
assert.equal(vpPreviewTarget(step,nodes),null);
assert.equal(calls.length,0);
''')
