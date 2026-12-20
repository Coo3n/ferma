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


def test_preparation_links_only_eligible_devices():
    js = Path(__file__).resolve().parents[2] / "frontend/js/prepare-session.js"
    source = r"""
const assert=require("node:assert/strict"), fs=require("fs"), vm=require("vm");
const nodes={}, $=key=>nodes[key]??={parentElement:{},classList:{contains:()=>true,toggle(){}},
  querySelector:k=>k==='#prepMode'?$('prepMode'):null, querySelectorAll:()=>[]};
const S={devices:['first','second','lab'].map(serial=>({serial,lab_only:serial==='lab',online:true})),scenarios:['one']};
const calls=[], ctx={S,$,window:{},t:key=>key,esc:String,recIcon:()=>'',appDistinct:a=>a,appLabel:x=>x,
 modalSheet(){},openModal(){},closeModal(){},toast(){},openRunDialog:o=>calls.push(o),
 api:async path=>({rows:[{key:'screen_off_timeout',status:'same',before:60000}],inspection:{
    current:'test.app',visible:['test.app'],complete:true,versions:path.includes('second')?{}:{'test.app':'102'}}})};
vm.runInNewContext(fs.readFileSync(process.argv[1],"utf8"),ctx);
(async()=>{
 const center={mount(tab){assert.equal(tab,'prepare')},profile:'run'};
 ctx.prepareSession(['first','second','lab'],{handoff:true,center});
 await new Promise(resolve=>setImmediate(resolve));
 assert.equal($('prepApps').value,'test.app');
 assert.equal(ctx.prepAppState({versions:{}},'test.app'),'no_inventory');
 assert.equal(ctx.prepAppState({versions:{},complete:true},'test.app'),'not_installed');
 $('prepNextStep').onclick();
 assert.deepEqual(Array.from(calls[0].serials),['first']);
 assert.equal(calls[0].preparedApp.version,'102');
 assert.deepEqual(Array.from(calls[0].preparedApp.serials),['first']);
 S.devices.push({serial:'optional',online:true});
 const preview=ctx.api;
 ctx.api=async path=>{
   const info=await preview(path);
   if(path.includes('optional')){info.rows[0].status='change';info.token='preview';}
   return info;
 };
 ctx.prepareSession(['first','optional','second','lab'],{handoff:true});
 await new Promise(resolve=>setImmediate(resolve));
 assert.equal($('prepNextStep').hidden,false);
 $('prepNextStep').onclick();
 assert.deepEqual(Array.from(calls[1].serials),['first','optional']);
 calls[1].onPrepare();
 await new Promise(resolve=>setImmediate(resolve));
 assert.equal($('prepApps').value,'test.app');
 assert.equal(calls.length,2,'return must not launch');

 // A background poll can observe the preview's own idle_action lease.
 // The first click after the preview must use the post-lease snapshot.
 const phone={serial:'optional',online:true};
 ctx.api=async path=>{
   S.devices=[{...phone,busy_action:true}];
   return {...await preview(path),token:'preview',rows:[{key:'screen_off_timeout',status:'change'}]};
 };
 for(const [latest,expectedOpens] of [[{},1],[{busy_action:true},0],[{busy_job:'other'},0],[{online:false},0]]){
   const before=calls.length;
   S.devices=[phone];
   ctx.pollDevices=async()=>{S.devices=[{...phone,...latest}]};
   ctx.prepareSession(['optional'],{handoff:true,center});
   await new Promise(resolve=>setImmediate(resolve));
   assert.equal($('prepNextStep').hidden,false);
   assert.equal(calls.length,before);
   $('prepNextStep').onclick();
   assert.equal(calls.length,before+expectedOpens);
 }

})().catch(err=>{console.error(err);process.exitCode=1});
"""
    subprocess.run([require_node(), "-e", source, str(js)], check=True, timeout=15)
