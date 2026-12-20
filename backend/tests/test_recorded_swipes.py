"""Recorded gestures need device completion and fractional coordinates at the edges."""
import ast
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import subprocess

from fastapi import HTTPException, Response
import pytest

from _node import require_node
from farm import situation_teaching
from farm.api import screen
from farm.control import geometry
from farm.recorder import codegen, steps


@pytest.mark.parametrize("seconds", [0.725, 1.25, 5.0])
def test_recorded_swipe_keeps_both_coordinates_at_screen_edges(monkeypatch, seconds):
    monkeypatch.setattr(geometry, "size", lambda serial: (1080, 1920))
    step = steps.normalize_step({"kind": "swipe", "args": {
        "x1": 1, "y1": 0.75, "x2": 0.5, "y2": 0, "duration": seconds,
    }})
    call = ast.parse(codegen._call(step), mode="eval").body
    x1, y1, x2, y2, duration = map(ast.literal_eval, call.args)
    assert geometry.to_pixels("stub", x1, y1) == (1079, 1440)
    assert geometry.to_pixels("stub", x2, y2) == (540, 0)
    assert geometry.to_pixels("stub", 0.99999, 1.0) == (1079, 1919)
    assert geometry.to_pixels("stub", 1, 1) == (1, 1)
    assert duration == seconds


def test_recording_receives_swipe_failure_but_manual_control_stays_async(monkeypatch):
    monkeypatch.setattr(situation_teaching, "has_active_session", lambda serial: False)
    monkeypatch.setattr(screen, "_require_online", lambda serial: None)
    monkeypatch.setattr(screen, "fenced", lambda serial: False, raising=False)
    monkeypatch.setattr(screen.registry, "get", lambda serial: None)
    monkeypatch.setattr(screen.streaming, "note_action", lambda serial: None)

    def simulate(serial, payload):
        if payload.get("wait_for_completion"):
            raise ValueError("swipe failed")

    monkeypatch.setitem(screen.ACTIONS, "swipe", simulate)
    payload = {"type": "swipe", "duration": 0.8}
    with ThreadPoolExecutor(1) as lane:
        monkeypatch.setattr(screen, "_lane", lambda serial: lane)
        assert screen.action("stub", Response(), payload)["queued"] is True
        with pytest.raises(HTTPException) as error:
            screen.action("stub", Response(), {**payload, "wait_for_completion": True})
        assert error.value.detail == "swipe failed"


def test_recording_waits_for_swipe_and_keeps_transport_flag_out_of_step():
    js = Path(__file__).resolve().parents[2] / "frontend/js/screen.js"
    script = r"""
const fs=require('fs'),vm=require('vm'),assert=require('node:assert/strict');
const text=fs.readFileSync(process.argv[1],'utf8');
const rec={on:true,steps:[],edit:null}, recorded=[], sent=[];
let finish;
const ctx={S:{active:'one'},window:{REC:rec},REC:rec,toast(){},syncRoute:()=>null,
    actSend:(serial,p)=>new Promise(resolve=>{sent.push(p);finish=resolve}),
    recNote:p=>recorded.push(p)};
vm.runInNewContext(text.slice(text.indexOf('async function act(payload)'),text.indexOf('let actChain =')),ctx);
(async()=>{
    const swipe={type:'swipe',duration:0.8};
    const wait=ctx.act(swipe);
    assert.equal(sent[0].wait_for_completion,true);
    assert.equal(recorded.length,0);
    finish({ok:true});await wait;
    assert.deepEqual(recorded,[{type:'swipe',duration:0.8}]);
    rec.on=false;
    const manual=ctx.act(swipe);
    assert.equal(sent[1].wait_for_completion,undefined);
    finish({ok:true,queued:true});await manual;
    assert.equal(recorded.length,1);
})().catch(err=>{console.error(err);process.exitCode=1});
"""
    subprocess.run([require_node(), "-e", script, str(js)], check=True, timeout=15)
