"""One gesture from editor to recipe, independent of the connected phone."""
import ast
from types import SimpleNamespace

import pytest

from farm.control import humanize
from farm.recorder import codegen, steps
from test_mode_regressions_js import run_js


ARGS = dict(x1=0.1, y1=0.9, x2=0.5, y2=0.25, duration=0.42)


def test_swipe_recipe_keeps_bends_and_legacy_signature():
    points = [[0.2, 0.7], [0.7, 0.45]]
    for extra in ({}, {"path": points}):
        step = steps.normalize_step({"kind": "swipe", "args": {**ARGS, **extra}})
        call = ast.parse(codegen._call(step), mode="eval").body
        assert call.func.attr == "swipe"
        assert list(map(ast.literal_eval, call.args)) == list(ARGS.values())
        assert {k.arg: ast.literal_eval(k.value) for k in call.keywords} == extra


@pytest.mark.parametrize("bad", [[], None, [[0.4, 0.6]] * 17, [[True, 1]], [[float("nan"), 0]], [[0, 1.001]]])
def test_bad_path_is_not_silently_discarded(bad):
    with pytest.raises(steps.StepError):
        steps.normalize_step({"kind": "swipe", "args": {**ARGS, "path": bad}})


def test_one_touch_and_release_even_if_interrupted(monkeypatch):
    events = []
    touch = SimpleNamespace(down=lambda *p: events.append(("down", p)),
                            up=lambda *p: events.append(("up", p)))
    monkeypatch.setattr(humanize, "to_pixels", lambda *a: (20, 40))
    monkeypatch.setattr(humanize.raw_input, "_send_once",
                        lambda serial, send, msg: send(SimpleNamespace(touch=touch)) or True)
    def stop(_):
        raise InterruptedError
    monkeypatch.setattr(humanize.time, "sleep", stop)
    with pytest.raises(InterruptedError):
        humanize.tap("fixture", 0.2, 0.4)
    assert events == [("down", (20, 40)), ("up", (20, 40))]


def test_editor_preview_and_command_save():
    run_js(["recorder.js", "steptools.js"], r"""
const source={x1:.1,y1:.9,x2:.5,y2:.25,path:[[.2,.7],[.7,.45]],duration:.42};
const args=recArgs("swipe",source);
source.path[0][0]=0;
assert.equal(args.path[0][0],.2);
const step={id:1,kind:"swipe",args};
assert.ok(stGestureSvg(step,200,400).includes("L40.0,280.0 L140.0,180.0"));
assert.ok(!("path" in recArgs("swipe",{x1:0,y1:1,x2:0,y2:0})));
const [text]=recFill({steps:[{kind:"type",args:{text:"{first}"}}]},
                       {first:"{second}",second:"wrong"});
assert.equal(text.args.text,"{second}");
REC.command=true; REC.steps=[step];
blockEmptyCheck=()=>true;recRunAfterPending=()=>false;
recSaveForm();
assert.equal(node("mTitle").textContent,"Сохранить команду");
assert.ok(node("mBody").innerHTML.includes("Команда на пульте"));
""")
