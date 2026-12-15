"""Apple Vision import remains a preview, with no device, model or Apple runtime required."""
import base64
import io
import json
from pathlib import Path
import subprocess
from types import SimpleNamespace

import pytest
from _node import require_node
from fastapi import HTTPException
from PIL import Image

from farm import config
from farm.api import ai
from farm.recorder import codegen, save, steps
from farm.vision import video_labels as labels
from farm.vlm import client


def test_click_caption_deduplicates_quoted_ocr_label():
    step = {"kind": "click", "texts": ["Фото 1"], "note": "«Фото 1»"}
    assert steps.label_of(step) == "Нажать «Фото 1»"
    assert steps.label_of(dict(step, note="В альбоме")) == "Нажать «Фото 1» — В альбоме"


def word(text, x=.5, y=.6, **extra):
    return dict({'text': text, 'x': x, 'y': y, 'w': .15, 'h': .04, 'confidence': .95}, **extra)


TITLE = word("Мой альбом", .25, .13)
NEXT = word("Далее")


@pytest.fixture
def payload(monkeypatch, tmp_path):
    def forbidden(*args, **kwargs):
        pytest.fail("A preview cannot call the external model or launch or save a scenario")

    monkeypatch.setattr(config, 'DATA_DIR', tmp_path)
    monkeypatch.setattr(client, 'chat', forbidden)
    monkeypatch.setattr(ai.runner, 'submit', forbidden)
    monkeypatch.setattr(save, 'save', forbidden)
    monkeypatch.setattr(labels, 'available', lambda: True)
    img = io.BytesIO()
    Image.new("RGB", (180, 320), "red").save(img, "JPEG")
    frame = {'t': 0, 'image': 'data:image/jpeg;base64,' + base64.b64encode(img.getvalue()).decode()}
    return {"consent": True, "frames": [frame, dict(frame, t=.5, x=.5, y=.6)]}


def test_local_recognition_only_reads_selected_images_in_memory(payload, monkeypatch):
    assert ai.video_local_available() == {"available": True}
    calls = []

    def run(command, **opts):
        assert command == ["/usr/bin/swift", str(labels._SCRIPT)]
        assert not opts.get("shell")
        images = json.loads(opts["input"])
        assert len(images) == 1
        assert base64.b64decode(images[0]).startswith(b"\xff\xd8")
        calls.append(command)
        return SimpleNamespace(stdout=json.dumps([[TITLE, NEXT]]).encode())

    monkeypatch.setattr(subprocess, "run", run)
    result = ai.video_local(payload)
    assert len(calls) == 1
    assert result == {"steps": [dict(kind="tap", frame=1, window="Мой альбом", element="Далее",
                                      x=.5, y=.6, label_box=[.5, .6, .15, .04], confidence="high")]}


@pytest.mark.parametrize("consent", [False, 1, None, "true"])
def test_requires_confirmation_before_decoding(payload, monkeypatch, consent):
    monkeypatch.setattr(labels, "recognize", lambda _: pytest.fail("No consent"))
    with pytest.raises(HTTPException) as error:
        ai.video_local(dict(payload, consent=consent))
    assert error.value.status_code == 400


def test_no_markers_no_ocr(payload, monkeypatch):
    monkeypatch.setattr(labels, "recognize", lambda _: pytest.fail("No touches"))
    with pytest.raises(HTTPException) as error:
        ai.video_local(dict(payload, frames=payload["frames"][:1]))
    assert error.value.status_code == 422


def test_unreadable_frame_does_not_shift_next_target(payload, monkeypatch):
    payload["frames"].append(dict(payload["frames"][-1], t=.9))
    monkeypatch.setattr(labels, "recognize", lambda _: [[], [TITLE, NEXT]])
    [hit] = ai.video_local(payload)["steps"]
    assert hit["frame"] == 2 and hit["element"] == "Далее"


def test_row_candidates_guard_against_false_positives():
    left = word("Назад", .25)
    right = word("Далее", .75)
    assert labels.identify([TITLE, right, left], .24, .6)[1] == left
    assert labels.identify([TITLE, left, right], .78, .6)[1] == right
    assert labels.identify([TITLE, left, right], .50, .6)[2] == "low"
    assert labels.identify([TITLE, NEXT], .50, .7) is None
    assert labels.identify([NEXT], .50, .6) is None
    assert labels.identify([TITLE, word("Удалить", .3, confidence=.29), NEXT], .30, .6) is None
    assert labels.identify([TITLE, NEXT, word("  далее  ", .3, .81, confidence=.19)], .5, .6)[2] == "low"
    assert labels.identify([TITLE, NEXT, word("Ещё", .8, .13)], .5, .6)[2] == "low"
    assert labels.identify([TITLE, word("Далее", confidence=.35)], .5, .6)[2] == "low"


@pytest.mark.parametrize("line", [
    None, {}, dict(NEXT, text=[]), dict(NEXT, x=True), dict(NEXT, y=-.2),
    dict(NEXT, confidence=float("nan")), dict(NEXT, w=0), dict(NEXT, h=1.5),
    dict(NEXT, x=.02, w=.4), dict(NEXT, y=.99, h=.1),
    word("Удалить"), word("Отправить"), word("Опубликовать"), word("Пароль"), word("Код 123456"),
])
def test_unsafe_or_malformed_ocr_rejected(payload, monkeypatch, line):
    monkeypatch.setattr(labels, "recognize", lambda _: [[TITLE, line]])
    with pytest.raises(HTTPException) as error:
        ai.video_local(payload)
    assert error.value.status_code == 422


@pytest.mark.parametrize("failure,code", [
    (BlockingIOError("private"), 429), (OSError("private"), 503),
    (subprocess.TimeoutExpired("private", 45), 503), (RuntimeError("private"), 503),
])
def test_ocr_errors_have_clear_private_diagnostics(payload, monkeypatch, failure, code):
    def fail(_):
        raise failure
    monkeypatch.setattr(labels, "recognize", fail)
    with pytest.raises(HTTPException) as error:
        ai.video_local(payload)
    assert error.value.status_code == code and "private" not in error.value.detail


def test_gate_released_on_bad_swift_response(payload, monkeypatch):
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: SimpleNamespace(stdout=b"[]"))
    for _ in range(2):
        with pytest.raises(HTTPException) as error:
            ai.video_local(payload)
        assert error.value.status_code == 503


@pytest.mark.parametrize("key", [None, "0"*383, "1"*385, "Z"*384, "0"*383+"\n", [], {}, 42])
def test_invalid_window_metadata_is_rejected(key):
    with pytest.raises(steps.StepError):
        steps.normalize_step(dict(kind="tap", args={"x": .1, "y": .1}, window_key=key))


def test_signature_and_window_survive_save_but_do_not_become_commands(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "SCENARIOS_DIR", tmp_path)
    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    step = {"kind": "click", "selector": {"call": "click", "args": 'text="Далее"'},
            "window_key": "fe" * 192, "stage": {"id": "window1", "title": "Мой альбом"}}
    recipe = steps.normalize_steps([step])
    meta = {"name": "Проверка", "watch_popups": False}
    before = codegen.render(meta, {}, recipe)
    plain = steps.normalize_steps([{k: v for k, v in step.items() if k not in ("stage", "window_key")}])
    assert before == codegen.render(meta, {}, plain)
    save.save("video_preview", meta, {}, recipe)
    [loaded] = save.load_recipe("video_preview")["steps"]
    assert loaded["window_key"] == step["window_key"] and loaded["stage"] == step["stage"]


def test_video_preview_to_recorder_keeps_steps_inert():
    script = r"""
const vm = require("node:vm"), fs = require("node:fs"), assert = require("node:assert/strict");
const input = [{image:"unmarked",t:0},{image:"touch",before:"clean",x:.5,y:.6,t:.5}];
const row = {kind:"tap", frame:0, x:.5, y:.6, element:'Далее "1"', window:"Альбом", confidence:"high",
             label_box:[.5,.6,.15,.04]};
const calls=[];
let uid=0;
const context={
    REC:{steps:[],nextId:1}, recStepUid:() => (++uid).toString(16).padStart(32,"0"),
    recCropData:() => null, t:k=>k, Image:class Image {naturalWidth=180;naturalHeight=320; async decode() {}},
    post:async (url,body) => {
        calls.push(url);
        assert.equal(body.consent,true);
        assert.equal(body.frames.length,1);
        assert.equal(body.frames[0].image,"clean");
        assert.equal(body.frames[0].before,undefined);
        return {steps:[row]};
    },
};
vm.createContext(context);
vm.runInContext(fs.readFileSync(process.argv[1],"utf8"),context);
context.videoWindowKey=()=>"af".repeat(192);
(async () => {
    const [proposal]=await context.videoRead(input,{local:true});
    assert.deepEqual(calls,["/api/ai/video-local"]);
    assert.equal(proposal.step.kind,"click");
    assert.equal(proposal.step.point,undefined);
    assert.equal(proposal.step.selector.args,'text='+JSON.stringify(row.element));
    for (const bad of [{kind:"shell"}, {x:1.2}, {x:NaN}, {kind:"swipe",x2:-1,y2:.8}])
        assert.throws(()=>context.videoProposal({...row,...bad},input[1],{}));
    const unsure=context.videoProposal({...row,confidence:"low"},input[1],{});
    assert.equal(unsure.uncertain,true);
    assert.equal(context.videoMaterialize([proposal,unsure]).length,0);
    assert.equal(context.REC.nextId,1);
    const batch=context.videoMaterialize([proposal]);
    assert.equal(context.REC.steps.length,0);
    console.log(JSON.stringify(batch));
})().catch(err=>{console.error(err);process.exitCode=1;});
"""
    js = Path(__file__).resolve().parents[2] / "frontend/js/video-analysis.js"
    result = subprocess.run([require_node(), "-e", script, str(js)], check=True,
                            capture_output=True, text=True, timeout=15)
    [item] = steps.normalize_steps(json.loads(result.stdout))
    assert item["selector"]["args"] == r'text="Далее \"1\""'
    assert item["point"] is None and item["window_key"] == "af"*192
    assert item["stage"]["title"] == "Альбом"
