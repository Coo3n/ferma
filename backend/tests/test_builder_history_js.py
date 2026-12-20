"""Navigation between the phone and its draft never replays device actions."""
import subprocess
from pathlib import Path

from _node import require_node

JS = Path(__file__).resolve().parents[2] / "frontend" / "js"

HARNESS = r"""
const fs = require('fs'), vm = require('vm'), assert = require('node:assert/strict');
const entries = [{hash:'#fleet',state:null}], events = {}, keys = {};
let index = 0, ids = 0, pauses = 0, starts = 0, selected = [];
const location = {get hash(){return entries[index].hash;}};
function travel(delta) {
    const old = location.hash;
    index += delta;
    if (location.hash !== old) events.hashchange();
}
const history = {
    get state(){return entries[index].state;},
    pushState(state, title, hash){entries.splice(++index, Infinity, {hash, state});},
    replaceState(state, title, hash){entries[index] = {hash, state};},
    back(){travel(-1);}, forward(){travel(1);},
};
const el = {classList:{contains:()=>false,remove(){}},addEventListener(){}};
const S = {view:'fleet',active:null};
const REC = {builder:false, on:false, editRequest:0, steps:[{value:'private text'}]};
const ctx = {S, REC, history, location, $:()=>el, addEventListener:(k,f)=>events[k]=f,
    document:{documentElement:el,querySelectorAll:()=>[],querySelector:()=>null,
        addEventListener:(k,f)=>keys[k]=f},
    setInterval(){}, setTimeout(){}, setHTML(){}, setText(){}, api:async()=>({}), toast(){}, syncAreaNav(){},
    loadScenarios(){}, renderFleet(){}, syncInteractive(){}, recAutoAnchorOn:()=>false,
    pollDevices(){},pollJobs(){},setActive:s=>{S.active=s;selected.push(s);},
    recStepUid:()=>String(++ids), recRender(){}, recPause(){pauses++;REC.on=false;},
    recStart(){starts++;REC.on=true;}, recNew(){REC.editRequest++;REC.builder=true;ctx.showView('device');}
};
ctx.window=ctx;
vm.createContext(ctx);
for (const file of ['pult.js','app.js']) {
    vm.runInContext(fs.readFileSync(process.argv[1]+'/'+file,'utf8'),ctx);
}
ctx.pultSync=()=>{};
function phone(serial='A') { S.active=serial; REC.builder=false; ctx.showView('device'); }
"""


def run_js(script):
    result = subprocess.run(
        [require_node(), "-e", HARNESS + script, str(JS)],
        capture_output=True, text=True,
    )
    assert result.returncode == 0, result.stderr


def test_record_back_forward_keeps_changes_without_restart_or_serializing_steps():
    run_js(r"""
phone('wifi:5555'); REC.steps=[]; ctx.recBegin();
assert.equal(REC.on,true);
assert.equal(location.hash,'#device/wifi%3A5555/builder');
REC.steps = [...REC.steps, {kind:'tap',value:'private text'}]; // e.g. undo replaces the array
const steps = REC.steps;
assert.ok(!JSON.stringify(entries).includes('private text'));
history.back();
assert.equal(location.hash,'#device/wifi%3A5555');
assert.equal(S.active,'wifi:5555');
assert.equal(REC.builder,false); assert.equal(REC.on,false);
history.forward();
assert.equal(REC.builder,true); assert.equal(REC.on,false);
assert.equal(REC.steps,steps); assert.equal(starts,1); assert.equal(pauses,1);
assert.equal(entries.length,3);
""")


def test_return_button_and_escape_do_not_push_duplicate_phone_entries():
    run_js(r"""
phone(); REC.edit={key:'my-story'}; ctx.recBegin();
assert.equal(location.hash,'#device/A/builder');
ctx.pultBack();
assert.equal(index,1); assert.equal(REC.builder,false);
history.forward();
assert.equal(REC.builder,true);
keys.keydown({key:'Escape',target:{tagName:'BUTTON',closest:()=>null}});
assert.equal(index,1); assert.equal(REC.builder,false);
history.back(); assert.equal(S.view,'fleet');
assert.equal(starts,0);
""")


def test_stale_builder_does_not_restore_replaced_draft_or_switch_phones():
    run_js(r"""
phone(); ctx.recBegin(); ctx.showView('scen');
REC.editRequest++; REC.edit={key:'another'};
history.back();
assert.equal(REC.builder,false); assert.equal(REC.edit.key,'another');
assert.equal(location.hash,'#device/A');
ctx.recBegin(); phone('B'); selected=[];
history.back();
assert.equal(S.active,'B'); assert.deepEqual(selected,[]);
assert.equal(S.view,'fleet');
history.forward(); assert.equal(location.hash,'#device/B'); assert.equal(REC.builder,false);
""")


def test_copied_builder_link_and_opening_editor_from_list():
    run_js(r"""
history.pushState(null,'','#device/A/builder');
events.hashchange();
assert.equal(S.active,null); assert.equal(S.view,'fleet');
S.active='A'; ctx.showView('scen'); ctx.recNew();
ctx.pultBack();
assert.equal(location.hash,'#device/A');
history.back(); assert.equal(S.view,'scen');
""")


def test_back_during_teaching_pauses_and_keeps_the_pending_demonstration():
    run_js(r"""
let pending=0;
ctx.situationActive=()=>true;
ctx.situationPending=()=>pending++;
phone(); REC.situationSession='demo-1'; ctx.recBegin();
const steps=REC.steps;
history.back();
assert.equal(pending,1); assert.equal(REC.on,false);
assert.equal(S.view,'fleet'); assert.equal(REC.situationSession,'demo-1');
history.forward();
assert.equal(S.view,'device'); assert.equal(REC.builder,true);
assert.equal(REC.on,false); assert.equal(REC.steps,steps);
""")


def test_resume_unsaved_draft_from_phone_keeps_recording_paused():
    run_js(r"""
phone(); const draft=REC.steps;
ctx.recBegin(); ctx.pultBack(); ctx.recBegin();
assert.equal(REC.builder,true);
assert.equal(REC.steps,draft); assert.equal(REC.on,false); assert.equal(starts,0);
""")


def test_escape_closes_trial_before_leaving_the_builder():
    run_js(r"""
phone(); ctx.recBegin(); REC.runOpen=true;
const escape=()=>keys.keydown({key:'Escape',target:{tagName:'BUTTON',closest:()=>null}});
let focused=false;
el.focus=()=>{focused=true};
ctx.recRunClose=()=>{REC.runOpen=false};
escape();assert.equal(REC.builder,true);assert.equal(REC.runOpen,false);assert.equal(focused,true);
escape();assert.equal(REC.builder,false);assert.equal(location.hash,'#device/A');
""")
