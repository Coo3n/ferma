"""Remote gestures retain their phone and clean up cancelled input."""
import subprocess
from pathlib import Path

import pytest
from _node import require_node

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = r"""
const fs=require('fs'),vm=require('vm'),assert=require('assert');
const kind=process.argv[1], root=process.argv[2];
function target(){const handlers={};return {handlers,addEventListener:(k,f)=>{(handlers[k]??=[]).push(f)},emit(k,e){for(const f of handlers[k]||[])f(e)}}}
const stage=target(),win=target(),doc=target(),actions=[],timers=new Map();let tid=0,captured=null;
const image={getBoundingClientRect:()=>({left:0,top:0,width:100,height:200})};
Object.assign(stage,{getBoundingClientRect:image.getBoundingClientRect,setPointerCapture:id=>captured=id,hasPointerCapture:id=>captured===id,releasePointerCapture:()=>captured=null});
doc.querySelector=()=>stage;doc.hidden=false;
const c={window:win,document:doc,S:{active:'a',view:'device'},Date,Math,Set,Promise,
 $:id=>id==='screen'?image:{classList:{contains:()=>false}},
 canInteract:()=>true,activeOffline:()=>false,offerScrcpy:()=>{},act:p=>{actions.push(p);return Promise.resolve()},
 gestureTrailStart:()=>({remove(){}}),gestureTrailMove(){},gestureTrailEnd(){},tapRipple(){},
 setTimeout:f=>{timers.set(++tid,f);return tid},clearTimeout:id=>timers.delete(id),
 LONG_TAP_MS:600,LONG_TAP_DURATION:.8,SWIPE_MIN_DISTANCE:.03,SWIPE_MIN_DURATION:.1,SWIPE_MAX_DURATION:.8};
vm.createContext(c);
const src=fs.readFileSync(root+'/frontend/js/screen.js','utf8');
vm.runInContext(src.slice(src.indexOf('(function initGestures()'),src.indexOf('/* ------------------------------------------------------------ живая клавиатура')),c);
function emit(k,more={}){const e={pointerId:1,isPrimary:true,button:0,target:{id:'screen'},clientX:50,clientY:150,preventDefault(){},...more};win.emit(k,e);if(k==='pointerdown')stage.emit(k,e)}
function fireTimers(){for(const f of [...timers.values()])f();timers.clear()}
emit('pointerdown');
if(kind==='swipe'){emit('pointermove',{clientY:50});emit('pointerup',{clientY:50});assert.equal(actions[0].type,'swipe');assert.equal(actions[0].y2,.25)}
if(kind==='tap'){emit('pointerup');assert.equal(actions[0].type,'tap')}
if(kind==='long'){fireTimers();emit('pointerup');assert.equal(actions.length,1);assert.equal(actions[0].type,'long_tap')}
if(kind==='cancel'){emit('pointercancel');fireTimers();emit('pointerup');assert.equal(actions.length,0)}
if(kind==='switch'){c.S.active='b';fireTimers();emit('pointerup');assert.equal(actions.length,0)}
if(kind==='navigate'){c.S.view='fleet';fireTimers();emit('pointerup');assert.equal(actions.length,0)}
if(kind==='multitouch'){emit('pointerdown',{pointerId:2,isPrimary:false});emit('pointerup');emit('pointerup',{pointerId:2});fireTimers();assert.equal(actions.length,0)}
if(kind==='blur'){win.emit('blur');fireTimers();emit('pointerup');assert.equal(actions.length,0)}
if(kind==='replace'){win.cancelScreenGesture();fireTimers();emit('pointerup');assert.equal(actions.length,0)}
assert.equal(captured,null);assert.equal(timers.size,0);
"""


@pytest.mark.parametrize('kind', ['swipe', 'tap', 'long', 'cancel', 'switch', 'navigate', 'multitouch', 'blur', 'replace'])
def test_pointer_gesture_lifecycle(kind):
    subprocess.run([require_node(), '-e', SCRIPT, kind, str(ROOT)], check=True, capture_output=True, text=True)


def test_health_natural_order_and_priority():
    script = r"""
const fs=require('fs'),vm=require('vm'),assert=require('assert');
const c={toolsRegister(){},t:k=>k};vm.createContext(c);
vm.runInContext(fs.readFileSync(process.argv[1]+'/frontend/js/tool-health.js','utf8'),c);
const rows=c.healthRows([10,2,1,20].map(n=>({online:true,serial:'s'+n,name:'Телефон '+n,battery:n===20?5:80})));
assert.deepEqual(Array.from(rows,r=>r.serial),['s20','s1','s2','s10']);
"""
    subprocess.run([require_node(), '-e', script, str(ROOT)], check=True, capture_output=True, text=True)
