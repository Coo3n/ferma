"""Preparation hands off only available phones. The demo has no device access."""
import subprocess
from pathlib import Path

from _node import require_node


def test_preparation_js():
    source = r"""
const assert=require("node:assert/strict"), fs=require("fs"), vm=require("vm");
const nodes={}, timers=new Map(), calls=[], opens=[];
const $=id=>nodes[id]??={parentElement:{},classList:{toggle(){},contains(){return true}},
    querySelectorAll(){return []}};
const s={devices:[{serial:"a",online:true},{serial:"b",online:true,busy_job:"job"},
    {serial:"c",online:true}],scenarios:["one"]};
const ctx={window:{},S:s,$,modalSheet(){},openModal(){},closeModal(){},esc:v=>v,recIcon:()=>"",
    api:async path=>{calls.push(path);return {rows:[{key:"screen_off_timeout",status:"same"}]}},
    openRunDialog:({serials})=>opens.push(Array.from(serials)),toast:()=>{},
    setTimeout:fn=>{timers.set(fn,fn);return fn},clearTimeout:fn=>timers.delete(fn)};
vm.runInNewContext(fs.readFileSync(process.argv[1],"utf8"),ctx);
(async()=>{
    // A draft caller supplies its own back button, no automatic preview or navigation.
    ctx.prepareSession(["a"]);
    assert.equal(calls.length,0);
    assert.doesNotMatch($("mBody").innerHTML,/prepLab/);
    await $("prepRead").onclick();
    assert.equal($("prepNextStep").hidden,true);
    ctx.prepareSession(["a","a","b","c"],{handoff:true});
    await $("prepRead").onclick();
    assert.equal(calls.length,3);
    assert.ok(!calls.some(path=>path.includes("/b/")));
    s.devices[0].online=false;
    $("prepNextStep").onclick();
    assert.deepEqual(opens,[]);
    s.devices[0].online=true;
    $("prepNextStep").onclick();
    assert.deepEqual(opens,[["a","c"]]);
    // No API stubs available during the simulation. Check all outcomes and cancellation.
    delete ctx.api;
    const host={open:true};
    const flush=()=>{while(timers.size){const fn=timers.values().next().value;timers.delete(fn);fn()}};
    ctx.window.FARM_LAB_DEMO="true";
    ctx.prepLabMount(host,()=>true);
    assert.equal(host.innerHTML,undefined);
    ctx.window.FARM_LAB_DEMO=true;
    ctx.prepLabMount(host,()=>true);
    assert.match($("labAccess").textContent,/закрыт/);
    $("labStart").onclick();flush();
    assert.match($("labAccess").textContent,/открыт/);
    assert.match($("labResult").textContent,/возвращены все 12/);
    $("labReset").onclick();
    $("labBackup").checked=false;
    $("labStart").onclick();flush();
    assert.match($("labResult").textContent,/Потеряно 12/);
    $("labReset").onclick();
    $("labAvailable").checked=false;
    $("labStart").onclick();flush();
    assert.match($("labResult").textContent,/Сброс отменён/);
    assert.match($("labAccess").textContent,/закрыт/);
    $("labReset").onclick();
    $("labStart").onclick();
    $("labReset").onclick();flush();
    assert.equal($("labProgress").value,0);
    assert.match($("labAccess").textContent,/закрыт/);
    assert.equal($("labStart").disabled,false);
})().catch(err=>{console.error(err);process.exitCode=1});
"""
    js = Path(__file__).resolve().parents[2] / "frontend/js/prepare-session.js"
    subprocess.run([require_node(), "-e", source, str(js)], check=True, timeout=15)
