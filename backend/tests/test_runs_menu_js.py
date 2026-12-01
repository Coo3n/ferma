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
const ctx={document,window:{innerWidth:390,innerHeight:700,addEventListener:(name,fn)=>handlers[name]=fn}};
vm.createContext(ctx);vm.runInContext(fs.readFileSync(process.argv[1],'utf8'),ctx);
function menu(rect,height=160){
 const style={setProperty:(key,value)=>style[key]=value};
 const summary={getBoundingClientRect:()=>rect,focus:()=>{focus.push(summary);document.activeElement=summary;}};
 const pop={style,offsetWidth:280,offsetHeight:height,getBoundingClientRect:()=>({left:rect.left,right:rect.left+280}),contains:target=>target===pop};
 const m={open:true,summary,pop,querySelector:s=>s==='summary'?summary:pop,
  contains:target=>target===summary||target===m.action,
  matches:s=>s==='details[data-runs-menu]'};
 m.action={disabled:false,getAttribute:()=>null,closest:s=>s==='button, a[href]'?m.action:m.open?m:null};
 summary.closest=s=>m.open?m:null;
 menus.push(m);return m;
}
const left=menu({left:-180,right:100,top:80,bottom:116}),right=menu({left:300,right:380,top:640,bottom:676});
ctx.runsMenuPlace(left);assert.equal(left.pop.style.left,'8px');assert.equal(left.pop.style.top,'122px');
ctx.runsMenuPlace(right);assert.equal(right.pop.style.left,'102px');assert.equal(right.pop.style.top,'474px','bottom menu opens above its trigger');
ctx.window.innerWidth=1280;handlers.resize();
assert.equal(right.pop.style.left,'300px','resize clears obsolete mobile correction');
left.summary.getBoundingClientRect=()=>({left:20,right:100,top:80,bottom:116});ctx.runsMenuPlace(left);
assert.equal(left.pop.style.left,'20px','reopening clears stale correction');
const tall=menu({left:20,right:100,top:360,bottom:396},900);ctx.runsMenuPlace(tall);
assert.equal(tall.pop.style.maxHeight,'346px','large menu scrolls within available viewport space');
assert.equal(tall.pop.style.top,'8px');tall.open=false;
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
left.open=true;handlers.scroll({target:left.pop});assert(left.open,'scrolling within a long popup keeps it open');
handlers.scroll({target:outside});assert(!left.open,'page scroll closes a popup whose trigger moved');
const info={closest:()=>null,matches:()=>false};
handlers.toggle({target:info});handlers.click({target:info});
assert.equal(focus.length,before,'informational details are not popup menus');
"""
    result = subprocess.run([require_node(), '-e', script, str(source)], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
