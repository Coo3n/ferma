"""Marquee selection follows its current bounds and preserves modifier baselines."""
import subprocess
from pathlib import Path

from _node import require_node

JS = Path(__file__).resolve().parents[2] / 'frontend/js/fleet.js'


def test_marquee_shrink_modifiers_cancel_and_release_position():
    script = r"""
const fs=require('fs'),vm=require('vm'),assert=require('assert');
const source=fs.readFileSync(process.argv[1],'utf8'),handlers={},areaHandlers={};
const tiles=['A','B','offline'].map((serial,i)=>({dataset:{serial},classList:{toggle(_,value){this.selected=value}},getBoundingClientRect:()=>({left:10+i*30,right:30+i*30,top:10,bottom:40})}));
const ctx={S:{selected:new Set(),devSig:''},MARQUEE:{start:null,box:null,base:null,preview:null},MARQUEE_THRESHOLD:6,
 shownTiles:()=>tiles,selectable:s=>s!=='offline',renderFleet(){},fleetDeselect(){ctx.S.selected.clear()},
 document:{createElement:()=>({style:{},remove(){}}),body:{appendChild(){},classList:{add(){},remove(){}}}},
 window:{addEventListener:(name,fn)=>handlers[name]=fn},$:()=>({addEventListener:(name,fn)=>areaHandlers[name]=fn}),requestAnimationFrame(){},setTimeout(){}};
vm.createContext(ctx);
const start=source.indexOf('function marqueeRect('),end=source.indexOf('\n})();',start)+6;
vm.runInContext(source.slice(start,end),ctx);
const point=(x,mods={})=>({clientX:x,clientY:x,button:0,target:{closest:()=>false},...mods});
areaHandlers.pointerdown(point(0));handlers.pointermove(point(100));
assert.deepEqual([...ctx.MARQUEE.preview],['A','B']);
handlers.pointermove(point(35));assert.deepEqual([...ctx.MARQUEE.preview],['A'],'shrinking must remove B');
handlers.pointerup(point(35));assert.deepEqual([...ctx.S.selected],['A']);
for(const key of ['shiftKey','ctrlKey','metaKey']){
 ctx.S.selected=new Set(['B']);areaHandlers.pointerdown(point(0,{[key]:true}));handlers.pointermove(point(100));handlers.pointermove(point(35));
 assert.deepEqual([...ctx.MARQUEE.preview],['B','A']);assert.deepEqual([...ctx.MARQUEE.base],['B'],'baseline mutated');
 handlers.pointerup(point(5));assert.deepEqual([...ctx.S.selected],['B'],'release must use final coordinates');
}
ctx.S.selected=new Set(['A']);areaHandlers.pointerdown(point(0));handlers.pointermove(point(100));handlers.pointercancel();
assert.deepEqual([...ctx.S.selected],['A']);assert.equal(ctx.MARQUEE.preview,null);assert.equal(ctx.MARQUEE.box,null);
"""
    result = subprocess.run([require_node(), '-e', script, str(JS)], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
