"""Dirty state belongs to the exact recording or scenario, not just its key."""
from test_mode_regressions_js import run_js


FILES = ["recorder.js", "blocks.js", "steptools.js"]
SETUP = r"""
stSyncButtons=()=>{};recRender=()=>{};recSync=()=>{};recBanner=()=>{};
REC.steps=[{id:1,kind:'sleep',args:{seconds:1}}];
REC.edit={key:'fixture',meta:{name:'Fixture'}};
REC.builder=true;
REC.savedSig=stCurSig();REC.base=stSnap();stHistReset();
"""


def test_dirty_status_includes_rule_changes_and_command_mode():
    run_js(FILES, SETUP + r"""
REC.situations=[{id:'one',steps:[]}];
assert.notEqual(stCurSig(),REC.savedSig);
const withRule=stCurSig();
REC.situations[0].steps.push({kind:'key',args:{name:'back'}});
assert.notEqual(stCurSig(),withRule);
REC.situations=[];
assert.equal(stCurSig(),REC.savedSig);
REC.command=true;
assert.notEqual(stCurSig(),REC.savedSig);
""")


def test_failed_reopen_of_same_key_preserves_dirty_status_and_undo():
    run_js(FILES, SETUP + r"""
const original=REC.base, prior=REC.savedSig;
REC.steps[0].args.seconds=9; stHistNote();
assert.equal(stHist.undo.length,1);
api=async()=>{throw Error('offline')};
await editScenario('fixture');
assert.equal(stHist.undo.length,1);
assert.strictEqual(REC.base,original);
assert.equal(REC.savedSig,prior);
assert.notEqual(stCurSig(),REC.savedSig);
""")


def test_late_recipe_response_cannot_rebaseline_another_editor_with_same_key():
    run_js(FILES, SETUP + r"""
let release;
api=()=>new Promise(r=>release=r);
const request=editScenario('fixture');
REC.editRequest++;
REC.edit={key:'fixture',meta:{name:'Newer'}};
REC.steps=[{id:1,kind:'sleep',args:{seconds:2}}];
REC.savedSig=stCurSig();REC.base=stSnap();stHistReset();
const baseline=REC.base;
REC.steps[0].args.seconds=9;stHistNote();
release({key:'fixture',steps:[{kind:'sleep',args:{seconds:3}}]});
await request;
assert.equal(REC.steps[0].args.seconds,9);
assert.equal(stHist.undo.length,1);
assert.strictEqual(REC.base,baseline);
assert.notEqual(stCurSig(),REC.savedSig);
""")


def test_fresh_recording_detaches_existing_steps_before_opening_without_an_offer():
    run_js(FILES, SETUP + r"""
S.devices=[{serial:S.active,online:true}];S.hidden=new Set();
REC.edit=null; REC.situations=[{id:'old'}]; REC.params={old:{}};
REC.sel.add(1); REC.fold=new Set([1]); REC.insertAfter=1;REC.command=true;
let detached=0,opened=null;
recDraftDetach=()=>{detached++}; recOpen=keep=>opened=keep;stRunReset=()=>{};
recNew(false,true);
assert.equal(detached,1);
assert.equal(opened,true);
assert.equal(REC.steps.length,0);
assert.equal(REC.situations.length,0);
assert.equal(REC.command,false);
assert.equal(REC.insertAfter,null);
assert.equal(REC.sel.size+REC.fold.size,0);
assert.equal(stHist.undo.length,0);
""")


def test_autosave_pins_revision_and_stay_cannot_restart_a_different_editor():
    run_js(FILES, SETUP + r"""
REC.edit.revision='before';
REC.steps[0].args.seconds=7;
let draftClears=0;
recDraftClear=()=>draftClears++;
loadScenarios=async()=>{};
post=async(url,payload)=>{assert.equal(payload.expected_revision,'before');return {revision:'next'}};
assert.ok(await stEnsureSaved());
assert.equal(REC.edit.revision,'next');
let release,started=0;
loadScenarios=()=>new Promise(r=>release=r);
REC.runAfterAt=Date.now();recRunOpen=()=>started++;recRunGo=()=>started++;
const pending=recStayAfterSave('fixture',REC.edit.meta,true,'again');
assert.equal(REC.edit.revision,'again');
assert.equal(draftClears,2);
REC.edit={key:'other',meta:{}};
release();await pending;
assert.equal(started,0);
""")


def test_pult_waits_for_confirmed_gesture_and_ignores_replaced_capture():
    run_js(FILES + ["pult.js"], SETUP + r"""
let returns=0; pultSync=()=>{};returnToPhoneHistory=()=>returns++;
const first={pending:1};REC.capture=first;REC.on=true;
pultBack();
assert.equal(REC.builder,true);
assert.equal(first.stopping,true);
const request=REC.editRequest;
REC.on=false;REC.editRequest++;first.onDrained();
assert.equal(returns,0);
const second={pending:1};REC.capture=second;REC.on=true;
pultBack();
assert.equal(REC.builder,true);
recOverlayOff=()=>{}; recSave=()=>{};
second.pending=0; recPause(); await Promise.resolve();
assert.equal(returns,1);assert.equal(REC.builder,false);
assert.equal(REC.editRequest,request+1);
""", "setInterval=()=>{};queueMicrotask=fn=>Promise.resolve().then(fn)")


def test_successful_load_returns_the_exact_opened_editor_before_draft_restore():
    run_js(FILES, SETUP + r"""
api=async()=>({key:'other',meta:{name:'Other'},revision:'rev',
    steps:[{kind:'sleep',args:{seconds:4}}]});
recOpen=()=>{REC.builder=true};
let offers=0;
recEditRestore=()=>offers++;
const entry={key:'farm.recorder.draft.other',raw:'{"steps":[],"edited":true}'};
storage.set(entry.key,entry.raw);
const opened=await editScenario('other',null,entry);
assert.strictEqual(opened,REC.edit);
assert.equal(opened.key,'other');
assert.equal(offers,0);
assert.equal(REC.base.steps[0].args.seconds,4);
assert.equal(REC.savedSig,stCurSig());
REC.steps[0].args.seconds=7;
stHistReset();
assert.notEqual(REC.savedSig,stCurSig());
assert.equal(REC.base.steps[0].args.seconds,4);
assert.equal(stHist.undo.length,0);
""")


def test_pult_back_invalidates_an_inflight_recipe_even_if_the_builder_is_resumed():
    run_js(FILES + ["pult.js"], SETUP + r"""
let release;
api=()=>new Promise(r=>release=r);
recOpen=()=>{REC.builder=true};recEditRestore=()=>{};
pultSync=()=>{};
const old=REC.edit;
const pending=editScenario('other');
pultBack(); pultResumeBuilder();
release({key:'other',steps:[{kind:'sleep',args:{seconds:4}}]});
assert.equal(await pending,undefined);
assert.strictEqual(REC.edit,old);
assert.equal(REC.steps[0].args.seconds,1);
""", "setInterval=()=>{}")


def test_unfinished_form_must_be_completed_before_autosave():
    run_js(FILES, SETUP + r"""
REC.draftForm={name:'Unsaved title', expected:{text:'unconfirmed'}};
REC.steps[0].args.seconds=7;
let forms=0, posts=0;
post=async()=>{posts++}; recSaveForm=()=>forms++;
assert.equal(await stEnsureSaved(),false);
assert.equal(forms,1);
assert.equal(posts,0);
assert.equal(REC.draftForm.name,'Unsaved title');
""")


def test_form_started_during_autosave_is_not_discarded():
    run_js(FILES, SETUP + r"""
REC.steps[0].args.seconds=7;
let release,clears=0;
post=()=>new Promise(r=>release=r);
recDraftClear=()=>clears++;
const pending=stEnsureSaved();
REC.draftForm={name:'Still editing'};
release({revision:'changed'});
assert.equal(await pending,false);
assert.equal(clears,0);
assert.equal(REC.draftForm.name,'Still editing');
""")
