import subprocess
from pathlib import Path

from _node import require_node


def test_block_editing_and_undo():
    script = r"""
const assert = require('node:assert/strict'), vm = require('node:vm'), fs = require('node:fs');
const c = {t:k=>k,esc:String,$:()=>null,confirm:()=>true,document:{querySelector:()=>null}};
vm.createContext(c);
vm.runInContext(fs.readFileSync(process.argv[1],'utf8') + ';this.state=W; aiRender=()=>{};', c);
const W=c.state;
const key = k=>({kind:'key',args:{name:k}}), frame=(span,more={})=>({kind:'loop',args:{span,times:3,...more}});
const tag = ()=>W.steps.map(s=>s.args.name||s.kind).join(',');
W.steps=[key('a'), frame(3), frame(1),key('b'),key('c'),key('d')];
c.aiMove(1,1);
assert.equal(tag(),'a,d,loop,loop,b,c');
c.aiMove(4,1);assert.equal(tag(),'a,d,loop,loop,b,c');
c.aiMove(3,1);assert.equal(tag(),'a,d,loop,c,loop,b');
c.aiDeleteSteps(5);assert.equal(tag(),'a,d,loop,c,loop,b');
c.aiDeleteSteps(4);assert.equal(tag(),'a,d,loop,c');
assert.equal(W.steps[2].args.span,1);
c.aiUndoEdit();assert.equal(tag(),'a,d,loop,c,loop,b');
assert.equal(W.steps[2].args.span,3);
assert.ok(c.aiApplyFix(W.steps,{op:'delete',index:2}).error);
assert.ok(c.aiApplyFix(W.steps,{op:'insert',index:3,step:key('x')}).error);
const arm = second=>({kind:'if_seen',args:{pair_id:'p',span:1,...(second?{otherwise:true}:{})}});
W.steps=[arm(false),key('a'),arm(true),key('b'),key('outside')];
c.aiMove(2,1);c.aiDeleteSteps(2);assert.equal(tag(),'if_seen,a,if_seen,b,outside');
c.aiMove(0,1);assert.equal(tag(),'outside,if_seen,a,if_seen,b');
c.aiDeleteSteps(1);assert.equal(tag(),'outside');
c.aiUndoEdit();assert.equal(tag(),'outside,if_seen,a,if_seen,b');
W.steps=[key('x'),frame(2),key('b')];c.aiMove(1,-1);assert.equal(tag(),'x,loop,b');
W.steps=[key('x'),{kind:'wait',args:{timeout:20,on_fail:'fail'},any:['text="yes", packageName="demo.app"']}];
c.aiMove(0,1);assert.equal(tag(),'x,wait');
"""
    path = Path(__file__).resolve().parents[2] / 'frontend/js/ai-wizard.js'
    subprocess.run([require_node(), '-e', script, str(path)], check=True)
