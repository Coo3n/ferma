"""Testing either a new or edited recipe never saves the scenario first."""
import pytest
from test_functional_async_ownership_js import run_js, RUN_PANEL_SETUP
from test_mode_regressions_js import run_js as run_mode_js


@pytest.mark.parametrize('new', [True, False])
def test_check_sends_frozen_draft_without_save_or_dirty_state_mutation(new):
    run_js(['recorder.js','blocks.js','steptools.js'], RUN_PANEL_SETUP + r'''
REC.builder=true;REC.savedSig='previous';REC.base={steps:['saved']};
if(NEW)REC.edit=null;
recSaveForm=()=>{throw Error('test must not open Save')};
const base=REC.base;const draftKey=recDraftKey();storage.set(draftKey,'unsaved');
recRunOpen();const pending=recRunGo();release({ok:true,errors:[],warnings:[]});await pending;
assert.deepEqual(calls.map(c=>c.url),['/api/recorder/validate','/api/run']);
const sent=calls[1].data;assert.ok(sent.draft_recipe);assert.ok(!('scenario' in sent));
assert.equal(sent.source_scenario,NEW?undefined:'fixture');
assert.equal(sent.draft_recipe.steps[0].args.seconds,1);REC.steps[0].args.seconds=9;
assert.equal(sent.draft_recipe.steps[0].args.seconds,1,'captured payload cannot alias live editor');
assert.equal(REC.savedSig,'previous');assert.equal(REC.base,base);assert.equal(storage.get(draftKey),'unsaved');
'''.replace('NEW',str(new).lower()))


def test_editor_run_status_reuses_observed_retry_progress_without_extra_controls():
    run_mode_js(['recorder.js','blocks.js','steptools.js','jobs.js'], r'''
setHTML=(el,html)=>{el.innerHTML=html};node('btnRunGo').classList.toggle=()=>{};stRunChips=()=>'';stRunResult=()=> 'done';
REC.steps=[{id:1,kind:'sleep',args:{seconds:1}}];REC.run={active:true,job:{id:'j',status:'running',step_index:0,step_total:1,
 retry_progress:{step_index:0,attempt:2,max_attempts:3,phase:'waiting',wait_remaining_seconds:2.4}}};
stRunRenderStatus();const html=node('runStatus').innerHTML;
assert.equal((html.match(/Попытка 2 из 3/g)||[]).length,1);assert.ok(html.includes('около 3 с'));
assert.equal((html.match(/<button/g)||[]).length,1,'only existing stop control');
REC.run.job.retry_progress=null;stRunRenderStatus();assert.ok(!node('runStatus').innerHTML.includes('Попытка'));
REC.run.active=false;REC.run.job.status='failed';stRunRenderStatus();assert.ok(!node('runStatus').innerHTML.includes('Попытка'));
stRunSyncOptions=()=>{};stRenderIssues=()=>{};recIcon=()=>'';store={get:()=>true};node('recRun').setAttribute=()=>{};
stRunBuild();const panel=node('recRun').innerHTML;
assert.ok(panel.indexOf('id="runStatus"')<panel.indexOf('class="run-ctl"'),'progress visible before settings on narrow screens');
assert.ok(panel.includes('без сохранения сценария'));assert.ok(!panel.includes('Правки сохранятся'));
''')


@pytest.mark.parametrize('replace', [False, True])
@pytest.mark.parametrize('reject', [False, True])
def test_poll_owns_its_run_and_drops_stale_retry_countdown_on_read_failure(replace, reject):
    run_mode_js(['recorder.js','blocks.js','steptools.js'], r'''
let resolve,reject,pains=0,painted=0;api=()=>new Promise((yes,no)=>{resolve=yes;reject=no});
stRunRenderStatus=()=>pains++;stRunPaint=()=>painted++;isActive=s=>s==='running';
const old={id:'old',active:true,job:{status:'running',retry_progress:{attempt:2,max_attempts:3,phase:'waiting',wait_remaining_seconds:3}}};
REC.run=old;stRunPoll();const callback=timers.get(old.timer);timers.clear();const pending=callback();
if(REPLACE)REC.run={id:'new',active:true,job:{status:'running',retry_progress:{attempt:1,max_attempts:2}}};
if(REJECT)reject(Error('offline'));else resolve({status:'passed',retry_progress:null});
await pending;
if(REPLACE){assert.equal(pains,0);assert.equal(painted,0);assert.equal(timers.size,0);assert.equal(REC.run.id,'new');}
else if(REJECT){assert.equal(old.job.retry_progress,null);assert.equal(pains,1);assert.equal(timers.size,1,'retry observation without replaying run');}
else {assert.equal(old.active,false);assert.equal(pains,1);assert.equal(painted,1);}
'''.replace('REPLACE',str(replace).lower()).replace('REJECT',str(reject).lower()))


def test_open_run_panel_has_one_execution_entry_and_quick_open_does_not_restart_active_job():
    run_mode_js(['recorder.js','blocks.js','steptools.js'], r'''
disableWithReason=()=>{};
REC.steps=[{id:1,kind:'sleep',args:{seconds:1}}];REC.builder=true;REC.on=false;REC.teach=null;
stRunBuild=()=>{node('recRun').hidden=false;node('btnRunGo').hidden=false};
recStepControlsSync();assert.equal(node('btnRecRun').hidden,false);
recRunOpen();assert.equal(node('btnRecRun').hidden,true);assert.equal(node('btnRunGo').hidden,false);
recRunClose();assert.equal(node('btnRecRun').hidden,false);
let dispatched=0;recRunGo=()=>dispatched++;REC.run={active:true};recRunQuick();
assert.equal(dispatched,0);assert.equal(node('btnRecRun').hidden,true);
''')
