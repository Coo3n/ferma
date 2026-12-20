"""First-frame recovery with a stalled native MJPEG decoder and a virtual clock."""
from pathlib import Path
import subprocess

from _node import require_node


def test_first_frame_without_load_or_decode_completion():
    js = Path(__file__).resolve().parents[2] / "frontend/js/screen.js"
    script = r"""
const assert = require('node:assert/strict'), vm = require('vm'), fs = require('fs');
const src = fs.readFileSync(process.argv[1], 'utf8');
const timers = new Map(), ticks = new Map(), els = {};
let now = 0, token = 0, calls = 0, finishDecode;
const node = () => ({
    dataset:{}, style:{}, classList:{add(){},remove(){}}, querySelector(){return {}},
    replaceWith(img){els.screen=img}, append(){}, removeAttribute(){},
    naturalWidth:0, naturalHeight:0,
    decode(){calls++;return new Promise(resolve=>{finishDecode=resolve})}
});
const device = {serial:'A',online:true};
const ctx = {
    $:id=>els[id]??=node(), document:{createElement:node}, window:{dispatchEvent(){}},
    S:{active:'A',view:'device',streaming:true,devices:[device]}, Event:class{},
    crypto:{getRandomValues:a=>a.fill(++token)}, Date:{now:()=>now}, canInteract:()=>true,
    syncInteractive(){}, setText:(el,text)=>el.textContent=text, t:k=>k,
    act(){throw Error('recovery must never send input')},
    setTimeout:(f,n)=>{timers.set(++token,{f,n});return token}, clearTimeout:id=>timers.delete(id),
    setInterval:f=>{ticks.set(++token,f);return token}, clearInterval:id=>ticks.delete(id)
};
vm.runInNewContext(src.slice(src.indexOf('function streamUrl()'),src.indexOf('function syncStreamBtn()')),ctx);
function tick(ms){now+=ms; assert.equal(ticks.size,1); [...ticks.values()][0]()}
function retry(delay){
    assert.equal(timers.size,1);
    const {f,n}=[...timers.values()][0];
    assert.equal(n,delay); now+=n; f();
    assert.match(els.screen.src,/retry=1/);
}
const viewer=()=>new URL(els.screen.src,'http://example.test').searchParams.get('viewer');
const frame=img=>Object.assign(img,{naturalWidth:360,naturalHeight:800});
(async()=>{
    ctx.startStream();
    const first=els.screen;
    assert.notEqual(first.style.visibility,'hidden');
    assert.equal(first.style.pointerEvents,'none');
    assert.equal(first.loading,'eager');
    tick(1500);tick(1000);assert.equal(calls,1);
    frame(first);tick(200); // no load event or resolved decode promise
    assert.equal(els.scrLoad.hidden,true);
    assert.equal(first.style.pointerEvents,'');
    assert.equal(ticks.size,0);

    ctx.startStream();
    const pending=els.screen, id=viewer();
    device.mirror={viewer:'other',state:'live'};
    tick(6000);assert.equal(timers.size,0);
    device.mirror.viewer=id;
    ctx.document.hidden=true;tick(200);assert.equal(timers.size,0);
    ctx.document.hidden=false;ctx.mirrorCheck();
    assert.equal(ticks.size,0);
    retry(900);assert.equal(viewer(),id);
    frame(pending);finishDecode();await Promise.resolve();
    assert.equal(els.scrLoad.hidden,false,'late decode must not enable a replacement image');
    assert.equal(els.screen.style.pointerEvents,'none');
    tick(6000);assert.equal(timers.size,0,'retry gets the full deadline');
    tick(65000);retry(2200);
    tick(65000);retry(5000);
    tick(65000);ctx.mirrorCheck();
    assert.equal(timers.size,0);assert.equal(ticks.size,0);
    assert.equal(els.scrEmptyTitle.textContent,'mirror.failed');

    ctx.startStream();
    els.screen.decode=()=>Promise.reject(Error('unsupported multipart image'));
    tick(1500);await Promise.resolve();
    frame(els.screen);ctx.mirrorCheck();
    assert.equal(els.scrLoad.hidden,true);assert.equal(timers.size,0);
})().catch(err=>{console.error(err);process.exitCode=1});
"""
    subprocess.run([require_node(), "-e", script, str(js)], check=True, timeout=10)
