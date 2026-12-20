"""Pointer events record bounded, deterministic bends in the screen's coordinate system."""
import subprocess
from pathlib import Path

import pytest
from _node import require_node

ROOT = Path(__file__).resolve().parents[2]

SCRIPT = r"""
const assert = require('node:assert/strict'), vm=require('vm'), fs=require('fs');
const src=fs.readFileSync(process.argv[1]+'/frontend/js/screen.js','utf8');
const mode=process.argv[2], actions=[], timers=new Map();
let tid=0, capture=null, clock=0, preview=[];
const emitter=()=>({handlers:{},addEventListener(key,fn){this.handlers[key]=fn}});
const win=emitter(),doc=emitter(),stage=emitter();
const screen={getBoundingClientRect:()=>({left:20,top:50,width:400,height:800})};
Object.assign(stage,{getBoundingClientRect:screen.getBoundingClientRect,
    setPointerCapture:id=>capture=id,hasPointerCapture:id=>capture===id,releasePointerCapture(){capture=null}});
win.REC={on:true};
doc.querySelector=()=>stage;
const ctx={window:win,document:doc,S:{view:'device',active:'demo'},Date:{now:()=>clock},
 $:key=>key==='screen'?screen:{classList:{contains:()=>false}},activeOffline:()=>false,canInteract:()=>true,
 setTimeout:fn=>{timers.set(++tid,fn);return tid},clearTimeout:id=>timers.delete(id),
 act:action=>actions.push(JSON.parse(JSON.stringify(action))),
 gestureTrailStart:()=>({remove(){}}),gestureTrailMove(el,start,end,bends){preview=JSON.parse(JSON.stringify(bends))},
 gestureTrailEnd(){},tapRipple(){}};
vm.createContext(ctx);
vm.runInContext(src.slice(src.indexOf('const LONG_TAP_MS'),src.indexOf('/* ------------------------------------------------------------------ просмотр'))+
 src.slice(src.indexOf('(function initGestures()'),src.indexOf('/* ------------------------------------------------------------ живая клавиатура')),ctx);
const pt=(x,y)=>({clientX:20+x*400,clientY:50+y*800});
function send(name,x,y,extra={}){
 const ev={...pt(x,y),pointerId:1,isPrimary:true,button:0,target:{id:'screen'},preventDefault(){},...extra};
 win.handlers[name](ev);
 if(name==='pointerdown')stage.handlers[name](ev);
}
send('pointerdown',.1,.1);
if(mode==='curve'){
 send('pointermove',.8,.1); send('pointermove',.8,.45); clock=1234; send('pointerup',.8,.9);
 assert.deepEqual(actions,[{type:'swipe',x1:.1,y1:.1,x2:.8,y2:.9,path:[[.8,.1]],duration:1.234}]);
 assert.deepEqual(preview,[{x:320,y:80}]);
}else if(mode==='loop'){
 send('pointermove',.9,.1); send('pointermove',.9,.9); send('pointermove',.1,.9);
 send('pointerup',.1,.1);
 assert.deepEqual(actions[0].path,[[.9,.1],[.9,.9],[.1,.9]]);
 assert.equal(actions[0].x1,actions[0].x2);
 assert.equal(actions[0].y1,actions[0].y2);
}else if(mode==='coalesced'){
 send('pointermove',.9,.9,{getCoalescedEvents:()=>[pt(.1,.45),pt(.1,.9),pt(.9,.9)]});
 send('pointerup',.9,.9); assert.deepEqual(actions[0].path,[[.1,.9]]);
}else if(mode==='direct'){
 for(let i=2;i<=8;i++)send('pointermove',i/10,i/10+.0002);
 send('pointerup',.9,.9);assert.deepEqual(actions,[{type:'swipe',x1:.1,y1:.1,x2:.9,y2:.9,duration:.1}]);
}else if(mode==='many'){
 for(let i=1;i<=1800;i++)send('pointermove',.1+.8*i/1801,i%2?1.02:-.05);
 send('pointerup',.9,.9);const path=actions[0].path;
 assert.equal(path.length,16);
 for(const [i,pair] of path.entries()){
   assert.equal(pair.length,2);
   assert(pair.every(v=>Number.isFinite(v)&&v>=0&&v<=1));
   if(i)assert(pair[0]>path[i-1][0]);
 }
}else if(mode==='cancel'){
 send('pointermove',.9,.1);send('pointercancel',.9,.3);send('pointerup',.9,.8);
 assert.deepEqual(actions,[]);send('pointerdown',.1,.1);send('pointerup',.9,.9);
 assert.equal(actions.length,1);assert(!('path' in actions[0]));
}else if(mode==='invalid'){
 send('pointermove',.1,.5,{getCoalescedEvents:()=>[pt(NaN,.45),pt(.1,.45)]});
 send('pointerup',.9,.5);assert.deepEqual(actions[0].path,[[.1,.5]]);
}
assert.equal(capture,null);assert.equal(timers.size,0);
"""


@pytest.mark.parametrize('mode', ['curve', 'loop', 'coalesced', 'direct', 'many', 'cancel', 'invalid'])
def test_recorded_swipe_path(mode):
    p = subprocess.run([require_node(), '-e', SCRIPT, str(ROOT), mode], text=True,
                       capture_output=True, timeout=15)
    assert p.returncode == 0, p.stderr
