"""Additional ownership/generation cases for MODE-01/02/03; no farm IO."""
import pytest

from test_mode_regressions_js import run_js


def test_draft_preserves_command_and_empty_edit_then_snoozes_only_current_page():
    run_js(["draft.js", "recorder.js"], r"""
recRender=()=>{};recSync=()=>{};recLabel=()=> 'Home';node('mDraftOk').focus=()=>{};
REC.steps=[{kind:'key',args:{name:'home'}}];REC.command=true;recSave();
REC.steps=[];REC.command=false;recRestore();node('mDraftOk').onclick();
assert.equal(REC.steps.length,1);assert.equal(REC.command,true);
REC.edit={key:'fixture'};REC.steps=[];recSave();
const key=recDraftKey();recDraftOffer(key,'Restore',()=>{});
assert.ok(storage.has(key),'empty edited draft must survive');
node('mDraftLater').onclick();assert.equal(recDraftSnoozed(key),true);
assert.equal(recDraftSnoozed('other'),false);recSave();assert.equal(recDraftSnoozed(key),false);
""")


def test_popup_panel_recovers_errors_and_ignores_older_response():
    run_js(["recorder.js"], r"""
const side={innerHTML:'',firstElementChild:null,isConnected:true,contains:()=>false,querySelectorAll:()=>[]};
document.querySelector=()=>side;document.activeElement={};
setHTML=(el,html)=>{el.innerHTML=html};popSideHtml=data=>data.label;
const pending=[];api=()=>new Promise((resolve,reject)=>pending.push({resolve,reject}));
const a=recSchemeSideLoad(),b=recSchemeSideLoad();
pending[1].resolve({label:'current'});await b;
pending[0].reject(Error('old offline'));await a;
assert.equal(side.innerHTML,'current','older failure must not erase current rules');
const failing=recSchemeSideLoad();pending[2].reject(Error('offline'));await failing;
assert.ok(side.innerHTML.includes('recSchemeSideLoad()'),'failed load needs retry');
assert.ok(!side.innerHTML.includes('sk-line'),'failed load must end skeleton');
const retry=recSchemeSideLoad();pending[3].resolve({label:'recovered'});await retry;
assert.equal(side.innerHTML,'recovered');
""")


def test_first_manual_step_enables_save_and_removing_last_disables_it():
    run_js(["recorder.js"], r"""
node('btnPultBack').setAttribute=function(k,v){this[k]=v};
disableWithReason=(el,off)=>{el.disabled=off};
recBlocksFix=()=>{};recSchemeSpine=()=>{};recSchemeRefresh=()=>{};
recSelBar=()=>'';recRow=()=>'';recSave=()=>{};recPrune=()=>{};recUndo=()=>{};emptyBig=()=>'';
node('recSteps').classList.toggle=()=>{};
REC.steps=[];REC.on=false;REC.emptyOn=false;
recSync();assert.equal(node('btnRecSave').disabled,true);
const step=recPush({kind:'press',args:{key:'home'}});
assert.equal(node('btnRecSave').disabled,false,'first manual step must enable Save without changing mode');
assert.equal(node('btnRecCode').disabled,false,'code preview follows the same availability');
recDelete(step.id);
assert.equal(node('btnRecSave').disabled,true,'removing last step disables Save immediately');
assert.equal(node('btnRecCode').disabled,true);
""")


@pytest.mark.parametrize("steps", [0, 2])
def test_exit_edit_confirms_changes_then_returns_to_same_scenario(steps):
    run_js(["recorder.js"], r"""
recRender=()=>{};recSync=()=>{};recBanner=()=>{};
recPause=()=>{REC.on=false};showView=view=>{S.view=view};
let selected=null,confirm=null;pickScenario=key=>{selected=key};
confirmModal=(title,body,label,action)=>{confirm=action};
stCurSig=()=> 'changed';REC.savedSig='saved';
REC.edit={key:'fixture',meta:{name:'Fixture'}};REC.builder=true;REC.on=true;
REC.steps=Array.from({length:STEPS},(_,id)=>({id,kind:'sleep',args:{seconds:1}}));
recSave();
assert.ok(storage.has(recDraftKey()),'the active editor owns a saved draft');
recModeOff();
assert.equal(typeof confirm,'function','including removal of every step requires confirmation');
assert.equal(S.view,'device');assert.equal(REC.edit.key,'fixture');
confirm();
assert.equal(S.view,'scen');assert.equal(selected,'fixture');
assert.equal(REC.on,false);assert.equal(REC.builder,false);assert.equal(REC.edit,null);
assert.equal(storage.has('farm.recorder.draft.fixture'),false);
""".replace("STEPS", str(steps)))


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


@pytest.mark.parametrize("mode", ["new", "edit", "teach"])
def test_save_dialog_submit_uses_form_owner(mode):
    run_js(["recorder.js"], r"""
blockEmptyCheck=()=>true;recRunAfterPending=()=>false;
REC.steps=[{id:1,kind:'sleep',args:{seconds:1}}];
REC.edit=MODE==='edit'?{key:'fixture',meta:{name:'Fixture'}}:null;
REC.teach=MODE==='teach'?{candidates:[{label:'Popup',selector:{text:'Close'}}]}:null;
recSaveForm();
const body=node('mBody').innerHTML,footer=node('mActs').innerHTML;
const form=body.match(/<form\b([^>]*)>/);
assert.ok(form,'text fields must belong to a native form so Enter submits');
assert.equal((body.match(/<form\b/g)||[]).length,1,'no nested forms');
assert.equal((body.match(/<\/form>/g)||[]).length,1);
const id=form[1].match(/\bid="([^"]+)"/)[1];
const submit=footer.match(/<button\b[^>]*type="submit"[^>]*>/);
assert.ok(submit&&submit[0].includes('form="'+id+'"'),'footer submit must own the field form');
assert.equal(/<button\b[^>]*type="button"[^>]*onclick="closeModal\(\)"/.test(footer),MODE==='teach',
  'scenario save uses the header close control; teaching keeps its own cancel action');
let prevented=0;const saved=[];
const handler=form[1].match(/\bonsubmit="([^"]+)"/)[1];
new Function('event','recSubmit','recTeachSubmit',handler)(
  {preventDefault(){prevented++;}},overwrite=>saved.push(overwrite),()=>saved.push('teach'));
assert.equal(prevented,1,'submit must not navigate the page');
assert.deepEqual(saved,[MODE==='teach'?'teach':MODE==='edit'],'submit retains edit/new/teach semantics');
""".replace("MODE", repr(mode)))
