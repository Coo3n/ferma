"""Reconnecting a viewer must not send input or take over another tab."""
from pathlib import Path
import subprocess
import time

from _node import require_node
from farm.streaming import frames


def test_newer_tab_wins_and_close_cannot_mark_new_source_dead(monkeypatch):
    src = frames.FrameSource("mirror")
    monkeypatch.setattr(frames, "_sources", {src.serial: src})
    monkeypatch.setattr(src, "_ensure_running", lambda: None)

    def fresh(last_seq, timeout):
        src.alive_at = time.time() + 1
        src.seq += 1
        return b"live", src.seq

    monkeypatch.setattr(src, "wait_frame", fresh)
    first = frames.mjpeg(src.serial, viewer="one")
    assert b"live" in next(first)
    second = frames.mjpeg(src.serial, viewer="two")
    assert b"live" in next(second)
    first.close()
    assert frames.mirror_status(src.serial) == {"viewer": "two", "state": "live"}
    assert list(frames.mjpeg(src.serial, viewer="one", retry=True)) == []
    assert src._viewers == 1
    src.alive_at = time.time() - 13
    assert frames.mirror_status(src.serial)["state"] == "stalled"
    second.close()
    assert frames.mirror_status(src.serial)["state"] == "ended"
    assert frames.mirror_status("never-opened") is None
    assert src._viewers == 0


def test_reconnect_must_observe_fresh_frame_even_for_static_image(monkeypatch):
    src = frames.FrameSource("still")
    src.seq, src.frame, src.alive_at = 1, b"cached", 1
    monkeypatch.setattr(frames, "_sources", {src.serial: src})
    monkeypatch.setattr(src, "_ensure_running", lambda: None)
    calls = []

    def frame(seq, timeout):
        calls.append(seq)
        if len(calls) == 2:
            src.alive_at = time.time() + 1
        return src.frame, src.seq

    monkeypatch.setattr(src, "wait_frame", frame)
    stream = frames.mjpeg(src.serial, viewer="phone", retry=True)
    assert b"cached" in next(stream)
    assert calls == [1, 1]
    stream.close()


def test_first_frame_timeout_recovery_cap_and_switch():
    js = Path(__file__).resolve().parents[2] / "frontend/js/screen.js"
    script = r"""
const assert=require('node:assert/strict'), vm=require('vm'), fs=require('fs');
const src=fs.readFileSync(process.argv[1],'utf8');
let now=1000, token=0;
const timers=new Map(), ticks=new Map();
const node=()=>({dataset:{},style:{},classList:{add(){},remove(){}},querySelector(){return {}},
    replaceWith(img){els.screen=img},append(){},removeAttribute(){},naturalWidth:0,naturalHeight:0});
const els={}, $=id=>els[id]||=node();
const device={serial:'one',online:true};
const ctx={$,S:{streaming:true,active:'one',view:'device',devices:[device]},window:{dispatchEvent(){}},
  Event:class{},crypto:{getRandomValues:a=>a.fill(++token)},Date:{now:()=>now},document:{createElement:node},
  setText:(el,text)=>el.textContent=text,t:k=>k,syncInteractive(){},canInteract:()=>true,
  setTimeout:f=>{timers.set(++token,f);return token},clearTimeout:id=>timers.delete(id),
  setInterval:f=>{ticks.set(++token,f);return token},clearInterval:id=>ticks.delete(id)};
vm.createContext(ctx);
vm.runInContext(src.slice(src.indexOf('function streamUrl()'),src.indexOf('function syncStreamBtn()')),ctx);
const fire=()=>{assert.equal(timers.size,1);[...timers.values()][0]()};
const load=()=>{Object.assign(els.screen,{naturalWidth:360,naturalHeight:800});els.screen.onload()};
ctx.startStream();
const stale=els.screen.onerror;
now+=16000;[...ticks.values()][0]();assert.equal(ticks.size,0);
ctx.document.hidden=true;fire();assert.equal(els.screen.dataset.mirrorSerial,'one');
ctx.document.hidden=false;ctx.mirrorCheck();assert.match(els.screen.src,/retry=1/);
stale();load();assert.equal(timers.size,0);assert.equal(els.scrLoad.hidden,true);
now+=5000;
device.mirror={viewer:'other',state:'live'};ctx.mirrorCheck();
assert.equal(timers.size,0);assert.equal(els.scrEmptyTitle.textContent,'mirror.moved');
ctx.startStream();
for(let i=0;i<3;i++){els.screen.onerror();fire()}
els.screen.onerror();assert.equal(timers.size,0);assert.equal(els.scrEmptyTitle.textContent,'mirror.failed');
ctx.startStream();els.screen.onerror();ctx.S.active='two';ctx.startStream();stale();
assert.equal(timers.size,0);assert.match(els.screen.src,/devices\/two\/stream/);
ctx.S.streaming=false;ctx.startStream();els.screen.onerror();assert.equal(timers.size,0);
"""
    subprocess.run([require_node(), "-e", script, str(js)], check=True, timeout=10)


def test_drag_back_rotation_and_finger_jitter():
    js = Path(__file__).resolve().parents[2] / "frontend/js/screen.js"
    script = r"""
const fs=require('fs'),vm=require('vm'),assert=require('node:assert/strict');
const src=fs.readFileSync(process.argv[1],'utf8'),actions=[], handlers={};
let width=320;
const bind=(k,f)=>(handlers[k]??=[]).push(f);
const stage={addEventListener:bind,setPointerCapture(){},hasPointerCapture:()=>false,
    getBoundingClientRect:()=>({width,height:710,left:0,top:0})};
const c={window:{addEventListener:bind},document:{addEventListener:bind,querySelector:()=>stage},
    S:{active:'one',view:'device'},$:id=>id==='screen'?stage:{classList:{contains:()=>false}},
    act:p=>actions.push(p),canInteract:()=>true,activeOffline:()=>false,gestureTrailStart:()=>({remove(){}}),
    gestureTrailMove(){},gestureTrailEnd(){},tapRipple(){},setTimeout,clearTimeout};
vm.runInNewContext(src.slice(src.indexOf('const LONG_TAP_MS'),src.indexOf('/* -----'))+
    src.slice(src.indexOf('(function initGestures()'),src.indexOf('/* ----',src.indexOf('(function initGestures()'))),c);
const emit=(event,x=80,y=90)=>handlers['pointer'+event].forEach(f=>f({target:{id:'screen'},isPrimary:true,
    button:0,pointerId:1,pointerType:'touch',clientX:x,clientY:y,preventDefault(){}}));
emit('down');emit('move',130);emit('up');assert.equal(actions.length,0);
emit('down');width=410;emit('up');assert.equal(actions.length,0);
emit('down');emit('up',83,94);assert.equal(actions[0].type,'tap');assert.equal(actions[0].x,80/410);
emit('down');emit('up',80,104);assert.equal(actions[1].type,'swipe');
"""
    subprocess.run([require_node(), "-e", script, str(js)], check=True, timeout=10)


def test_each_jpeg_includes_next_part_headers_even_on_a_stationary_screen(monkeypatch):
    src = frames.FrameSource("static-screen")
    monkeypatch.setattr(frames, "_sources", {src.serial: src})
    monkeypatch.setattr(src, "_ensure_running", lambda: None)
    captures = iter([(b"still", 1), (b"still", 1), (b"changed", 2)])

    def capture(last_seq, timeout):
        src.alive_at = time.time() + 1
        return next(captures)

    monkeypatch.setattr(src, "wait_frame", capture)
    stream = frames.mjpeg(src.serial)
    header = b"--" + frames.BOUNDARY.encode() + b"\r\nContent-Type: image/jpeg\r\n\r\n"
    try:
        # A bare multipart boundary is insufficient to fire Chrome's image.onload.
        assert next(stream) == header + b"still\r\n" + header
        # Repeated captures remain suppressed, with no empty multipart sections.
        assert next(stream) == b"changed\r\n" + header
    finally:
        stream.close()
