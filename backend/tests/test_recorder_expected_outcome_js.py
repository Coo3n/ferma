"""The recorder can attach a literal final-screen check to a saved recipe."""

import json

from farm import resume
from farm.recorder.steps import normalize_steps
from test_mode_regressions_js import run_js


def test_fresh_recording_suggests_free_name_and_slug_but_edits_keep_their_key():
    run_js(["recorder.js"], r"""
blockEmptyCheck=()=>true;recRunAfterPending=()=>false;
REC.steps=[{id:1,kind:'sleep',args:{seconds:1}}];
const title='Записанный сценарий', key=recSlug(title);
S.scenarios=[{name:title,key},{name:'Other',key:key+'_2'}];
recSaveForm();
const html=node('mBody').innerHTML;
assert.ok(html.includes('id="recName" value="'+title+' · 3"'));
assert.ok(html.includes('id="recKey" value="'+key+'_3"'));
assert.equal((html.match(/<details\b/g)||[]).length,2);
REC.edit={key,meta:{name:title,description:'Телефон'}};
recSaveForm();
const edit=node('mBody').innerHTML;
assert.ok(edit.includes('type="hidden" id="recKey" value="'+key+'"'));
assert.ok(edit.includes('id="recName" value="'+title+'"'));
assert.ok(edit.includes('value="Телефон"'));
assert.ok(edit.includes('rec-save-notice'));
""")


def test_pending_name_conflict_does_not_offer_to_overwrite_a_different_file():
    run_js(["blocks.js", "recorder.js"], r"""
REC.steps=[{id:1,kind:'sleep',args:{seconds:1}}];REC.params={};
node('recKey').value='first';node('recName').value='Title';node('recDesc').value='';
let reject;
post=()=>new Promise((resolve,failure)=>{reject=failure;});
const save=recSubmit(false);
node('recKey').value='second';
reject(Error('уже существует'));
await save;
assert.equal(node('recSaveError').hidden,true);
assert(!node('recSaveError').innerHTML.includes('recSubmit(true)'));
""")


def test_recorded_save_attaches_exact_final_screen_check_without_mutating_draft():
    run_js(["blocks.js", "recorder.js"], r"""
REC.steps=[{id:1,kind:'sleep',args:{seconds:1}}];REC.params={};
const draft=REC.steps;
const body=recPayload({name:'Demo'}, {text:'Готово',package:'com.example.app'});
assert.equal(body.steps.length,2);
assert.equal(body.steps[1].kind,'wait');
assert.equal(body.steps[1].args.timeout,20);
assert.equal(body.steps[1].args.on_fail,'fail');
assert.equal(body.steps[1].expected_screen,true);
assert.deepEqual(Array.from(body.steps[1].any), ['text="Готово", packageName="com.example.app"']);
assert.equal(REC.steps,draft);
assert.equal(REC.steps.length,1);
""")


def test_editing_expected_screen_replaces_only_the_strict_final_check():
    run_js(["blocks.js", "recorder.js"], r"""
const existing={id:2,kind:'wait',args:{timeout:20,on_fail:'fail'},expected_screen:true,
  any:['text="Old", packageName="com.example.app"']};
REC.steps=[{id:1,kind:'sleep',args:{seconds:1}},existing];REC.params={};
const edited=recPayload({name:'Demo'}, {text:'New',package:'com.example.app'});
assert.equal(edited.steps.length,2);
assert.deepEqual(Array.from(edited.steps[1].any), ['text="New", packageName="com.example.app"']);
const cleared=recPayload({name:'Demo'}, {text:'',package:'com.example.app'});
assert.equal(cleared.steps.length,1);
assert.equal(REC.steps.length,2);
""")


def test_unmarked_final_wait_is_never_removed_by_empty_expected_form():
    run_js(["blocks.js", "recorder.js"], r"""
const ordinary={id:2,kind:'wait',args:{timeout:20,on_fail:'fail'},
  any:['text="Done", packageName="com.example.app"']};
REC.steps=[{id:1,kind:'sleep',args:{seconds:1}},ordinary];REC.params={};
const body=recPayload({name:'Demo'}, {text:'',package:''});
assert.equal(body.steps.length,2);
assert.deepEqual(Array.from(body.steps[1].any), ordinary.any);
assert.equal(body.steps[1].expected_screen,undefined);
""")


def test_resume_marks_matching_last_wait_without_adding_a_step():
    run_js(["blocks.js", "recorder.js"], r"""
const last={id:3,kind:'wait',args:{timeout:20,on_fail:'fail'},
  any:['text="Done", packageName="com.example.app"']};
REC.steps=[{id:1,kind:'wait',args:{timeout:20,on_fail:'fail'},
  any:['text="Start", packageName="com.example.app"']},
  {id:2,kind:'tap',args:{x:1,y:1}},last];REC.params={};
const meta={name:'Demo',resume:{schema:1,scope:'screen'}};
const expected={text:'Done',package:'com.example.app'};
assert.equal(recExpectedError(expected,REC.steps,meta),'');
const body=recPayload(meta,expected);
assert.equal(body.steps.length,3);
assert.equal(body.steps[2].expected_screen,true);
assert.equal(REC.steps[2].expected_screen,undefined);
assert.match(recExpectedError({text:'Other',package:'com.example.app'},REC.steps,meta),/последнего шага/);
""")


def test_save_posts_expected_screen_and_keeps_editor_in_sync():
    run_js(["blocks.js", "recorder.js"], r"""
REC.steps=[{id:1,kind:'sleep',args:{seconds:1}}];REC.params={};
node('recKey').value='demo';node('recName').value='Demo';node('recDesc').value='';
node('recExpectedText').value='Готово';node('recExpectedApp').value='com.example.app';
node('recStay').checked=true;
let sent=null;
post=async(path,body)=>{sent=body};
recStayAfterSave=async()=>{};
await recSubmit(false);
assert.equal(sent.key,'demo');
assert.equal(sent.steps[1].kind,'wait');
assert.deepEqual(Array.from(sent.steps[1].any), ['text="Готово", packageName="com.example.app"']);
assert.equal(REC.steps.length,2);
assert.equal(REC.steps[1].kind,'wait');
""")


def test_invalid_app_refuses_save_before_post():
    run_js(["blocks.js", "recorder.js"], r"""
REC.steps=[{id:1,kind:'sleep',args:{seconds:1}}];REC.params={};
node('recKey').value='demo';node('recName').value='Demo';node('recDesc').value='';
node('recExpectedText').value='Готово';node('recExpectedApp').value='wrong package';
node('recExpectedApp').focus=()=>{};
let posted=false;post=async()=>{posted=true};
await recSubmit(false);
assert.equal(posted,false);
assert.equal(node('recSaveError').hidden,false);
assert.match(node('recSaveError').textContent,/код приложения/);
""")


def test_expected_app_reads_phone_explicitly_and_rejects_unmeasured_values():
    run_js(["recorder.js"], r"""
const form=node('recSaveDialogForm'), input=node('recExpectedApp');
form.dataset={serial:'phone-a'};input.dataset={};input.value='';
node('modal').classList.contains=()=>true;
S.devices=[{serial:'phone-a',online:true}];
let calls=[];api=async path=>{calls.push(path);return {serial:'phone-a',online:true,current_app:'com.android.settings'}};
await recExpectedUsePhone();
assert.deepEqual(calls,['/api/devices/phone-a']);
assert.equal(input.value,'com.android.settings');
assert.equal(recExpectedError({text:'Готово',package:input.value},[],{}),'');
for(const bad of [{serial:'phone-b',online:true,current_app:'org.wrong'},
 {serial:'phone-a',online:false,current_app:'org.cached'},
 {serial:'phone-a',online:true,current_app:'— (sensitive transport error)'},
 {serial:'phone-a',online:true,current_app:''}]) {
 input.value='org.keep';api=async()=>bad;await recExpectedUsePhone();
 assert.equal(input.value,'org.keep');
 assert.match(node('recExpectedAppStatus').textContent,/Не удалось/);
 assert(!node('recExpectedAppStatus').textContent.includes('sensitive'));
}
api=async()=>{throw Error('sensitive raw output')};await recExpectedUsePhone();
assert(!node('recExpectedAppStatus').textContent.includes('sensitive'));
assert.equal(node('recExpectedPhone').disabled,false);
""")


def test_expected_app_late_read_preserves_edits_and_rejects_stale_owners():
    run_js(["recorder.js"], r"""
const form=node('recSaveDialogForm'),input=node('recExpectedApp');
form.dataset={serial:'phone-a'};input.dataset={};input.value='org.initial';
node('modal').classList.contains=()=>true;
S.devices=[{serial:'phone-a',online:true}];
let resolve;api=()=>new Promise(r=>resolve=r);
const reply=()=>resolve({serial:'phone-a',online:true,current_app:'org.measured'});
let p=recExpectedUsePhone();input.value='org.edited';reply();await p;
assert.equal(input.value,'org.edited');
p=recExpectedUsePhone();input.dataset.edits='1';reply();await p;
assert.equal(input.value,'org.edited','edit then undo must keep user ownership');
let reject;api=()=>new Promise((_,r)=>reject=r);
p=recExpectedUsePhone();input.value='org.after.failure';reject(Error('private raw output'));await p;
assert.equal(input.value,'org.after.failure');
assert.match(node('recExpectedAppStatus').textContent,/введённое значение сохранено/);
assert(!node('recExpectedAppStatus').textContent.includes('Читаем'));
input.value='org.edited';api=()=>new Promise(r=>resolve=r);
p=recExpectedUsePhone();S.active='phone-b';reply();await p;assert.equal(input.value,'org.edited');
S.active='phone-a';p=recExpectedUsePhone();nodes.set('recSaveDialogForm',{dataset:{serial:'phone-a'}});reply();await p;
assert.equal(input.value,'org.edited','old form reply must be ignored');
""")


def test_finish_before_screen_check_refuses_save():
    run_js(["blocks.js", "recorder.js"], r"""
REC.steps=[{id:1,kind:'finish',args:{result:'ok'}}];REC.params={};
node('recKey').value='demo';node('recName').value='Demo';node('recDesc').value='';
node('recExpectedText').value='Готово';node('recExpectedApp').value='com.example.app';
node('recExpectedApp').focus=()=>{};
let posted=false;post=async()=>{posted=true};
await recSubmit(false);
assert.equal(posted,false);
assert.match(node('recSaveError').textContent,/завершени/);
""")


def test_generated_recorder_recipe_passes_server_step_validation():
    payload = json.loads(run_js(["blocks.js", "recorder.js"], r"""
REC.steps=[{id:1,kind:'sleep',args:{seconds:1}}];REC.params={};
console.log(JSON.stringify(recPayload({name:'Demo'},
  {text:'Готово',package:'com.example.app'})));
"""))
    normalized = normalize_steps(payload["steps"])
    assert normalized[-1]["kind"] == "wait"
    assert normalized[-1]["expected_screen"] is True
    assert normalized[-1]["any"] == ['text="Готово", packageName="com.example.app"']


def test_marked_final_wait_keeps_linear_resume_contract():
    raw = [
        {"kind": "wait", "args": {"timeout": 20, "on_fail": "fail"},
         "any": ['text="Start", packageName="com.example.app"']},
        {"kind": "tap", "args": {"x": 1, "y": 1}},
        {"kind": "wait", "args": {"timeout": 20, "on_fail": "fail"},
         "any": ['text="Done", packageName="com.example.app"'], "expected_screen": True},
    ]
    recipe = {"meta": {"resume": {"schema": 1, "scope": "screen"},
                       "human": False, "watch_popups": False},
              "params": {}, "steps": normalize_steps(raw)}
    assert len(resume.contract(recipe)["checkpoints"]) == 2


def test_blank_scenario_name_stays_in_editor_before_any_save():
    run_js(["blocks.js", "recorder.js"], r"""
REC.steps=[{id:1,kind:'sleep',args:{seconds:1}}];REC.params={};
node('recKey').value='example';node('recDesc').value='';
let sent=false, focused=false;
Object.assign(node('recName'),{value:'   ',focus:()=>{focused=true}});
post=async()=>{sent=true};
await recSubmit(false);
assert.equal(sent,false);
assert.ok(focused);
assert.ok(!node('recSaveError').hidden);
assert.equal(REC.steps.length,1);
""")
