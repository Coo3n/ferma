"""Draft ownership, recovery and conflicts in the scenario editor."""
from test_mode_regressions_js import run_js


def check(body):
    run_js(['draft.js', 'recorder.js'], """
Object.defineProperty(localStorage,'length',{get:()=>storage.size});
localStorage.key=i=>Array.from(storage.keys())[i];
S.devices=[{serial:S.active,name:'Первый телефон'}];
recRender=recSync=()=>{};
node('mDraftOk').focus=()=>{};
const item=(id=1)=>({id,kind:'key',args:{name:'back'},uid:'item'+id});
const fresh=()=>{recDraftDetach();REC.edit=null;REC.steps=[];REC.params={};REC.situations=[]};
const seed=()=>{REC.steps=[item(7)];recSave();return recDraftList()[0]};
""" + body)


def test_decline_and_empty_recording_preserve_both_slots():
    check("""
const original=seed();fresh();recRestore();node('mDraftLater').onclick();
assert.ok(recSave());assert.equal(storage.get(original.key),original.raw);
REC.steps=[item(8)];REC.command=true;recSave();
assert.equal(recDraftList().length,2);
assert.notEqual(recDraftKey(),original.key);
recDraftClear();assert.equal(storage.get(original.key),original.raw);
""")


def test_interleaving_writers_keep_newer_contents_and_do_not_restore_stale_dialog():
    check("""
const first=seed();fresh();recRestore();
const next=JSON.stringify({...JSON.parse(first.raw),steps:[item(21)]});
storage.set(first.key,next);node('mDraftOk').onclick();
assert.equal(REC.steps.length,0);
assert.equal(recDraftDelete(first),false);
assert.ok(recDraftApply(recDraftList()[0]));
storage.set(first.key,first.raw);
REC.steps.push(item(22));recSave();
assert.equal(recDraftList().length,2);
assert.equal(storage.get(first.key),first.raw);
recDraftClear();assert.equal(storage.get(first.key),first.raw);
""")


def test_empty_edit_is_separate_and_cancel_does_not_remove_other_tab():
    check("""
const first=seed();fresh();REC.edit={key:'story',meta:{}};
recRestore();assert.equal(node('mDraftOk').onclick,undefined);
recSave();const key=recDraftKey();
assert.notEqual(key,first.key);
storage.set(key,'newer');recDraftClear();assert.equal(storage.get(key),'newer');
assert.equal(storage.get(first.key),first.raw);
""")


def test_identity_history_width_and_unsent_name_restored_without_recording():
    check("""
REC.baseWidth=1080;REC.draftForm={name:'Мой сюжет',description:'Два поля'};
const a=seed();fresh();REC.baseWidth=null;
let counts=[];stHistReset=()=>counts.push(REC.steps.length);
assert.equal(a.title,'Мой сюжет');assert.ok(recDraftApply(a));
assert.equal(REC.nextId,8);assert.equal(REC.baseWidth,1080);
assert.equal(REC.draftForm.description,'Два поля');
assert.deepEqual(counts,[1]);assert.equal(REC.on,false);
""")


def test_changed_file_is_restored_as_copy_and_cannot_overwrite():
    check("""
REC.edit={key:'old',meta:{name:'История'},revision:'first'};
const a=seed();fresh();REC.edit={key:'old',revision:'second'};
assert.ok(recDraftApply(a));assert.equal(REC.edit,null);
assert.ok(REC.draftForm.name.includes('История'));assert.equal(REC.draftForm.key,'');
recSave();assert.equal(recDraftList()[0].editKey,'');
""")


def test_quota_failure_blocks_replacement_and_delete_failure_does_not_claim_success():
    check("""
const a=seed();const write=localStorage.setItem;let notes=[];toast=msg=>notes.push(msg);
localStorage.setItem=()=>{throw Error('quota')};REC.steps.push(item(8));
assert.equal(recSave(),false);assert.equal(recDraftCanLeave(),false);
assert.equal(storage.get(a.key),a.raw);
localStorage.setItem=write;assert.equal(recDraftCanLeave(),true);
assert.equal(recDraftList()[0].count,2);
localStorage.removeItem=()=>{throw Error('denied')};
assert.equal(recDraftDelete(recDraftList()[0]),false);assert.equal(notes.at(-1),'draft.delete_error');
""")


def test_active_deleted_draft_does_not_reappear_on_pause():
    check("""
const a=seed();S.view='scen';assert.ok(recDraftDelete(a));
assert.equal(REC.steps.length,0);recSave();assert.equal(recDraftList().length,0);
""")


def test_variant_labels_do_not_disclose_typed_values_or_raw_commands():
    check("""
REC.steps=[{kind:'type',args:{value:'private value'}}];recSave();fresh();
REC.steps=[{kind:'shell',args:{cmd:'private command'}}];recSave();
const versions=recDraftList();
assert.equal(versions.length,2);
assert.ok(versions.every(entry=>entry.variant && !entry.variant.includes('private')));
""")
