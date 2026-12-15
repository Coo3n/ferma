"""A refresh, search or page change must respect the operator's disclosure choices."""
import subprocess
from pathlib import Path

from _node import require_node


def test_preparation_preserves_closed_and_open_devices():
    js = Path(__file__).resolve().parents[2] / "frontend/js/prepare-session.js"
    source = r"""
const assert=require("node:assert/strict"), fs=require("fs"), vm=require("vm");
const devices=Array.from({length:12},(_,i)=>({serial:"device"+i,online:true}));
const nodes={}, $=id=>nodes[id]??={parentElement:{},classList:{contains:()=>true},
    querySelectorAll:()=>[]};
let visible=[], version=0;
nodes.prepRows={
    querySelectorAll:()=>visible,
    set innerHTML(html){
        version++;
        visible=Array.from(html.matchAll(/<details (open)? data-prep-key="([^"]+)"/g),
            match=>({open:!!match[1],dataset:{prepKey:match[2]}}));
    }
};
let status="same";
const ctx={window:{},S:{devices,scenarios:[]},$,esc:String,recIcon:()=>"",modalSheet(){},openModal(){},
    api:async()=>({rows:[{key:"screen_off_timeout",status,before:30000,after:60000}]})};
vm.runInNewContext(fs.readFileSync(process.argv[1],"utf8"),ctx);
(async()=>{
    ctx.prepareSession(["device0"]);
    await $("prepRead").onclick();
    assert.equal(visible[0].open,true);
    visible[0].open=false;
    const pending=$("prepRead").onclick();
    assert.equal(visible.length,1);
    await pending;
    assert.equal(visible[0].open,false);
    const revisions=version;
    await $("prepRead").onclick();
    assert.equal(version,revisions);
    status="change";
    await $("prepRead").onclick();
    assert.equal(visible[0].open,false);

    ctx.prepareSession(devices.map(d=>d.serial));
    await $("prepRead").onclick();
    visible[1].open=true;
    $("prepNext").onclick();
    assert.equal(visible.length,2);
    assert.equal(visible[1].open,false);
    $("prepPrev").onclick();
    assert.equal(visible[1].open,true);
    $("prepFind").oninput({target:{value:"device1"}});
    assert.equal(visible[0].dataset.prepKey,"device1");
    assert.equal(visible[0].open,true);
    assert.equal(visible[1].open,false);
    status="same";
    await $("prepRead").onclick();
    assert.equal(visible[0].open,true);
})().catch(err=>{console.error(err);process.exitCode=1});
"""
    subprocess.run([require_node(), "-e", source, str(js)], check=True, timeout=15)
