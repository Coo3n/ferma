"""Additional ownership/generation cases for MODE-01/02/03; no farm IO."""
import pytest

from test_mode_regressions_js import run_js


@pytest.mark.parametrize("stay", [False, True])
def test_pending_save_keeps_replacement_editor_and_draft(stay):
    run_js(["recorder.js", "blocks.js", "steptools.js"], r"""
recRender=()=>{};recSync=()=>{};recBanner=()=>{};recDone=()=>{};stSyncButtons=()=>{};
loadScenarios=async()=>{};pickScenario=()=>{};
REC.steps=[{id:1,kind:'type',args:{value:'submitted'}}];REC.edit={key:'old',meta:{name:'Old'}};
Object.assign(node('recName'),{value:'Old'});Object.assign(node('recDesc'),{value:''});
node('recStay').checked=STAY;
let release;post=()=>new Promise(resolve=>release=resolve);
const saving=recSubmit(true);
const newer={key:'new',meta:{name:'New'}};REC.edit=newer;
REC.steps=[{id:1,kind:'type',args:{value:'new editor'}}];REC.params={};
storage.set('farm.recorder.draft.new','new draft');
release({});await saving;
assert.equal(REC.edit,newer,'old save changed the active editor owner');
assert.equal(REC.steps[0].args.value,'new editor');
assert.equal(storage.get('farm.recorder.draft.new'),'new draft','old save removed a newer owner draft');
""".replace("STAY", str(stay).lower()))


def test_stay_save_does_not_mark_live_edits_as_saved():
    run_js(["recorder.js", "blocks.js", "steptools.js"], r"""
recRender=()=>{};recSync=()=>{};recBanner=()=>{};loadScenarios=async()=>{};
REC.steps=[{id:1,kind:'type',args:{value:'submitted'}}];REC.edit={key:'fixture',meta:{name:'Fixture'}};
Object.assign(node('recName'),{value:'Fixture'});Object.assign(node('recDesc'),{value:''});
node('recStay').checked=true;REC.savedSig='previous saved revision';
let release;post=()=>new Promise(resolve=>release=resolve);
const saving=recSubmit(true);
REC.steps[0].args.value='live edit';storage.set(recDraftKey(),'live draft');
release({});await saving;
assert.equal(REC.steps[0].args.value,'live edit');
assert.notEqual(REC.savedSig,stCurSig(),'stay-save marked newer unsent steps as saved');
assert.equal(storage.get(recDraftKey()),'live draft');
""")


@pytest.mark.parametrize("reject_old", [False, True])
def test_same_phone_inspect_generation_keeps_newer_response(reject_old):
    run_js(["recorder.js"], r"""
recSync=()=>{};recBanner=()=>{};recOverlayOff=()=>{};recOverlayRender=()=>{};
const pending=[];api=()=>new Promise((resolve,reject)=>pending.push({resolve,reject}));
const old=recLoadDump(),current=recLoadDump();
pending[1].resolve({width:720,nodes:[{text:'newer'}]});await current;
if(REJECT)pending[0].reject(new Error('stale failure'));
else pending[0].resolve({width:1080,nodes:[{text:'old'}]});
await old;
assert.equal(REC.dump?.width,720,'stale response/error replaced the latest dump on the same phone');
assert.equal(REC.screenWidth,720);assert.equal(REC.stale,false);
""".replace("REJECT", str(reject_old).lower()))


def test_explicit_false_command_wins_over_stale_default():
    run_js(["recorder.js"], r"""
blockEmptyCheck=()=>true;recRunAfterPending=()=>false;
REC.steps=[{id:1,kind:'sleep',args:{seconds:1}}];
REC.command=true;REC.edit={key:'fixture',meta:{name:'Fixture',command:false}};
recSaveForm();
const checkbox=node('mBody').innerHTML.match(/<input\b[^>]*id="recCmd"[^>]*>/)[0];
assert.ok(!/\bchecked\b/.test(checkbox),'explicit false must override a stale command default');
""")
