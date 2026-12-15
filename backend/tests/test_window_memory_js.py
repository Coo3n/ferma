"""Recognize recurring layouts, keep distinct apps and sensitive input apart."""
from pathlib import Path
import subprocess
from _node import require_node

JS = Path(__file__).resolve().parents[2] / "frontend/js/window-memory.js"


def test_repeated_layout_and_anchor_order():
    test = r"""
const assert=require("node:assert/strict"),fs=require("fs"),vm=require("vm");
const memory=vm.runInNewContext(fs.readFileSync(process.argv[1],"utf8")+";windowMemory");
const dump=(ids=['header','list','confirm','close'],y=0)=>({width:400,height:800,nodes:ids.map((k,i)=>({
    package:'demo.app',resourceId:'demo.app:id/'+k,class:'Button',bounds:[.1,i*.14+y,.5,i*.14+y+.10]
}))});
const first=dump();
assert.equal(memory.observe('A',first).seen,1);
const same=dump(['header','list','confirm','title'],.02);
same.nodes[0].text='Updated';
const repeat=memory.observe('A',same);
assert.equal(repeat.seen,2);
assert.equal(repeat.stable,3);
const keys=['resourceId="demo.app:id/title"', "resourceId='demo.app:id/list'"];
assert.equal(memory.rank(same,keys)[0],keys[1]);
assert.equal(memory.rank(first,keys)[0],keys[0]);
assert.notEqual(memory.observe('A',dump(undefined,.27)).id,repeat.id);
assert.notEqual(memory.observe('B',dump()).id,repeat.id);
assert.equal(memory.observe('A',dump(['header','list','list'])),null);
const privateWindow=dump(); privateWindow.nodes[2].password=true;
assert.equal(memory.observe('A',privateWindow),null);
const overlay=dump();overlay.nodes[0].package='unknown.app';
assert.equal(memory.observe('A',overlay),null);
assert.equal(memory.observe('A',null),null);
"""
    result = subprocess.run([require_node(), "-e", test, str(JS)], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
