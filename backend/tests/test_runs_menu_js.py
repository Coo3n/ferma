"""Popup-only dismissal/focus and viewport clamping, using real jobs.js handlers."""
import subprocess
from pathlib import Path

from _node import require_node


def test_runs_toolbar_menu_boundaries_and_focus():
    source = Path(__file__).resolve().parents[2] / 'frontend/js/jobs.js'
    script = r"""
const fs=require('fs'),vm=require('vm'),assert=require('assert');
const handlers={},focus=[],menus=[];
let modal=false;
const document={activeElement:null,
 addEventListener:(name,fn)=>handlers[name]=fn,
 querySelector:selector=>selector==='#modal.on'&&modal?{}:null,
 querySelectorAll:selector=>{assert.equal(selector,'details[data-runs-menu][open]');return menus.filter(m=>m.open);}};
const ctx={document,window:{innerWidth:390,addEventListener:(name,fn)=>handlers[name]=fn}};
vm.createContext(ctx);vm.runInContext(fs.readFileSync(process.argv[1],'utf8'),ctx);
function menu(rect){
 const style={setProperty:(key,value)=>style[key]=value};
 const summary={focus:()=>{focus.push(summary);document.activeElement=summary;}};
 const pop={style,getBoundingClientRect:()=>rect};
 const m={open:true,summary,pop,querySelector:s=>s==='summary'?summary:pop,
  contains:target=>target===summary||target===m.action,
  matches:s=>s==='details[data-runs-menu]'};
 m.action={disabled:false,getAttribute:()=>null,closest:s=>s==='button, a[href]'?m.action:m.open?m:null};
 summary.closest=s=>m.open?m:null;
 menus.push(m);return m;
}
const left=menu({left:-180,right:100}),right=menu({left:300,right:580});
ctx.runsMenuPlace(left);assert.equal(left.pop.style['--runs-menu-shift'],'188px');
ctx.runsMenuPlace(right);assert.equal(right.pop.style['--runs-menu-shift'],'-198px');
ctx.window.innerWidth=1280;handlers.resize();
assert.equal(right.pop.style['--runs-menu-shift'],'0px','resize clears obsolete mobile correction');
ctx.runsMenuPlace(left);left.pop.getBoundingClientRect=()=>({left:20,right:300});ctx.runsMenuPlace(left);
assert.equal(left.pop.style['--runs-menu-shift'],'0px','reopening clears stale correction');
const outside={closest:()=>null};document.activeElement=outside;
handlers.pointerdown({target:outside});
assert(!left.open&&!right.open);assert.equal(document.activeElement,outside);assert.equal(focus.length,0);
left.open=true;document.activeElement=left.summary;
handlers.pointerdown({target:left.summary});assert(left.open,'inside pointer does not close');
let prevented=0,stopped=0;
const escape={key:'Escape',target:left.action,preventDefault:()=>prevented++,stopImmediatePropagation:()=>stopped++};
modal=true;handlers.keydown(escape);assert(left.open,'modal owns Escape');
modal=false;handlers.keydown({...escape,defaultPrevented:true});assert(left.open);
handlers.keydown({...escape,target:outside});assert(left.open,'unrelated Escape cannot steal focus');
handlers.keydown(escape);assert(!left.open);assert.equal(document.activeElement,left.summary);
assert.equal(prevented,1);assert.equal(stopped,1);
left.open=true;document.activeElement=left.action;left.action.disabled=true;
handlers.click({target:left.action});assert(left.open,'disabled action does not dismiss');
left.action.disabled=false;handlers.click({target:left.action});
assert(!left.open);assert.equal(document.activeElement,left.summary,'action returns to visible origin before modal opens');
left.open=true;document.activeElement=outside;const before=focus.length;
handlers.click({target:left.action});assert(!left.open);assert.equal(focus.length,before,'do not overwrite focus owned elsewhere');
const info={closest:()=>null,matches:()=>false};
handlers.toggle({target:info});handlers.click({target:info});
assert.equal(focus.length,before,'informational details are not popup menus');
"""
    result = subprocess.run([require_node(), '-e', script, str(source)], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
