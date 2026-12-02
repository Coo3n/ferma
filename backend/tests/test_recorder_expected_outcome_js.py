"""The recorder can attach a literal final-screen check to a saved recipe."""

import json

from farm import resume
from farm.recorder.steps import normalize_steps
from test_mode_regressions_js import run_js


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
