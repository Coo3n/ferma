"""Builder-only input options, from forms to replay on an isolated EditText."""
import json

import pytest

from farm.context import DeviceContext
from farm.recorder import codegen, presets, steps
from test_mode_regressions_js import run_js
from test_text_input_methods import phone  # noqa: F401 — simulated device fixture


FILES = ["recorder.js", "addstep.js"]


@pytest.mark.parametrize("method", ["auto", "keyboard", "clipboard"])
@pytest.mark.parametrize("mode", ["replace", "append"])
def test_text_replay_and_second_run(phone, mode, method):
    output = run_js(FILES, r"""
modalSheet=()=>{};recLibAdd=(preset,values)=>console.log(JSON.stringify(recFill(preset,values)[0]));
addStepTextOpen();
assert.ok(node("mBody").innerHTML.includes('value="append" selected'));
node("addTextMode").value=MODE;
const method=node("addTextMethod");
method.value=METHOD;method.onchange();
assert.equal(node("addTextWarning").hidden,method.value!=="clipboard");
const field=node("addTextValue");
field.value=" синий";field.oninput();node("addTextApply").onclick();
""".replace("MODE", json.dumps(mode)).replace("METHOD", json.dumps(method)))
    step = steps.normalize_step(json.loads(output))
    assert step["args"]["clear"] is (mode == "replace")
    assert step["args"].get("method", "auto") == method
    ns = {}
    exec(codegen.render({"name": "Поиск", "watch_popups": False}, {}, [step]), ns)
    ctx = DeviceContext("A")
    initial = phone.value
    for attempt in (1, 2):
        ns["run"](ctx)
        assert phone.value == (" синий" if mode == "replace" else initial + " синий" * attempt)


def test_search_preset_defaults_and_step_edits_do_not_mutate_shared_preset():
    row = next(p for p in presets.PRESETS if p["key"] == "search_enter")
    run_js(FILES, r"""
REC.lib=[PRESET]; const before=JSON.stringify(REC.lib);
modalSheet=()=>{};recRender=()=>{};recSave=()=>{};
node("lib_query").focus=()=>{};
node("lib_query").removeAttribute=node("lib_repetitions").removeAttribute=()=>{};
recLibPick(0);
const html=node("mBody").innerHTML;
assert.ok(html.includes('нажатие на поле поиска'));
assert.ok(html.includes('value="replace" selected'));
assert.ok(html.includes('value="auto" selected'));
node("lib_query").value="ботинки";node("lib_repetitions").value="1";
node("addTextMode").value="replace";node("addTextMethod").value="keyboard";
recLibAdd=(preset,values)=>{ REC.steps=recFill(preset,values) };
recLibSubmit(0);
assert.deepEqual(REC.steps.map(s=>s.kind),["type","key"]);
const first=REC.steps[0];first.id=4;
assert.deepEqual(first.args,{value:"ботинки",clear:true,method:"keyboard"});
assert.equal(REC.steps[1].args.name,"enter");
assert.ok(recTypeMethod(first).includes('value="keyboard" selected'));
recSetTypeMode(4,'append');recSetTypeMethod(4,'clipboard');
assert.deepEqual(first.args,{value:"ботинки",clear:false,method:"clipboard"});
recSetTypeMode(4,'replace');recSetTypeMethod(4,'auto');
assert.deepEqual(first.args,{value:"ботинки",clear:true});
first.args.account="vk";recSetTypeMode(4,'append');recSetTypeMethod(4,'clipboard');
assert.equal(first.args.clear,true);assert.ok(!first.args.method);
assert.equal(JSON.stringify(REC.lib),before);
""".replace("PRESET", json.dumps(row, ensure_ascii=False)))


def test_library_action_during_recording_cannot_absorb_live_typing():
    run_js(FILES + ["blocks.js"], r"""
REC.on=true; REC.steps=[]; REC.nextId=1;
recRender=()=>{};recSave=()=>{};let notification='';
toast=message=>{notification=message};
recLibAdd({key:"plain_text", title:"Текст", steps:[{kind:"type", args:{value:"План",clear:false}}]}, {});
assert.ok(notification.includes("пока не выполнено"));
assert.equal(REC.steps[0].recordedSerial,undefined);
recNoteType({value:"Факт"});
assert.equal(REC.steps.length,2);
assert.equal(REC.steps[0].args.value,"План");
assert.equal(REC.steps[1].recordedSerial,S.active);
""")
