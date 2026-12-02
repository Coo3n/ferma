"""Execute navigation and gallery key handlers together without a browser."""
import subprocess
from pathlib import Path

import pytest

from _node import require_node

JS = Path(__file__).resolve().parents[2] / "frontend" / "js"

HARNESS = r"""
const fs = require('fs'), vm = require('vm'), assert = require('assert');
const listeners = {}, changes = [], nodes = {};
function element() {
  const classes = new Set();
  return {checked:false, classList:{contains:x=>classes.has(x),
    remove:x=>classes.delete(x), toggle:(x,on)=>on?classes.add(x):classes.delete(x)},
    focus(){this.focused=true;}};
}
const ctx = {
  S:{view:'fleet',active:null}, location:{hash:'#fleet'},
  document:{readyState:'loading', hidden:false, documentElement:element(),
    addEventListener:(type,fn)=>(listeners[type] ||= []).push(fn),
    querySelectorAll:()=>[]},
  addEventListener:()=>{}, $:id=>nodes[id] ||= element(),
  setInterval:()=>1, clearInterval:()=>{}, setTimeout:()=>1,
  api:async()=>({}), setHTML:()=>{}, setText:()=>{}, toast:()=>{},
  syncAreaNav:()=>{}, syncInteractive:()=>{}, recAutoAnchorOn:()=>false,
  renderFleet:()=>{}, loadAccounts:()=>{}, apkShow:()=>{},
  pollDevices:()=>{}, pollJobs:()=>{}, pollDeviations:()=>{}, loadScenarios:()=>{},
  setActive:serial=>{ctx.S.active=serial;},
};
ctx.window=ctx;
ctx.history={pushState:(_,__,hash)=>{changes.push(['push',hash]);ctx.location.hash=hash;},
  replaceState:(_,__,hash)=>{changes.push(['replace',hash]);ctx.location.hash=hash;}};
vm.createContext(ctx);
vm.runInContext(fs.readFileSync(process.argv[1]+'/gallery.js','utf8'),ctx);
vm.runInContext(fs.readFileSync(process.argv[1]+'/app.js','utf8'),ctx);
ctx.galleryShow=()=>{};
changes.length=0;
function key(value, extra={}) {
  return {key:value,target:{tagName:'DIV',closest:()=>null},defaultPrevented:false,
    preventDefault(){this.defaultPrevented=true;},...extra};
}
function dispatch(event) {for (const fn of listeners.keydown) fn(event);}
"""


def run_js(script):
    result = subprocess.run(
        [require_node(), "-e", HARNESS + script, str(JS)],
        capture_output=True, text=True,
    )
    assert result.returncode == 0, result.stderr


@pytest.mark.parametrize("fragment", ["%", "%ZZ", "%E0%A4%A"])
def test_malformed_device_hash_recovers_and_navigation_still_works(fragment):
    run_js(f"ctx.location.hash='#device/{fragment}';" + r"""
ctx.applyHash();
assert.equal(ctx.S.view,'fleet');
assert.equal(ctx.S.active,null,'bad address must not select a phone');
assert.equal(ctx.location.hash,'#fleet');
ctx.location.hash='#jobs'; ctx.applyHash();
assert.equal(ctx.S.view,'jobs');
""")


def test_gallery_open_key_does_not_bubble_into_problems_navigation():
    run_js(r"""
vm.runInContext("GALLERY.list=[{key:'story',added:true}];",ctx);
const card={dataset:{key:'story'}};
ctx.document.querySelectorAll=selector=>selector.startsWith('#galList')?[card]:[];
let opened=0;
ctx.galleryOpenMine=()=>{opened++;ctx.showView('scen');};
for (const value of ['o','O']) {
  ctx.S.view='gallery';
  const ev=key(value,{target:{tagName:'ARTICLE',closest:s=>s.startsWith('.gal-card')?card:null}});
  ctx.galleryKey(ev);
  assert.equal(ev.defaultPrevented,true);
  dispatch(ev);
  assert.equal(ctx.S.view,'scen','handled gallery O must not open deviations');
}
assert.equal(opened,2);
""")


def test_header_announces_only_the_priority_status():
    run_js(r"""
const nav={attrs:{},setAttribute(key,value){this.attrs[key]=value;}};
nodes.navRunsButton=nav;
ctx.setText=(node,value)=>{node.textContent=String(value);};
ctx.setHTML=(node,value)=>{node.innerHTML=value;};
let state={jobs:{running:2,queued:1,held:0},deviations_unseen:0};
ctx.api=async()=>state;
async function check() {
  await ctx.pollStatus();
  assert.equal(nodes.navJobs.hidden,false);
  assert.equal(nodes.navDeviations.hidden,true);
  assert.equal(nav.attrs['aria-label'],'Запуски. Активных запусков: 3');
  state={jobs:{running:2,queued:1,held:0},deviations_unseen:4};
  await ctx.pollStatus();
  assert.equal(nodes.navJobs.hidden,true);
  assert.equal(nodes.navDeviations.hidden,false);
  assert.equal(nav.attrs['aria-label'],'Запуски. Требуют внимания: 4');
}
check().catch(error=>{console.error(error);process.exitCode=1;});
""")


def test_hash_canonicalization_does_not_push_history_during_back_navigation():
    run_js(r"""
for (const hash of ['#device/192.168.1.20%3A5555','#unknown']) {
  ctx.location.hash=hash;
  changes.length=0;
  ctx.applyHash();
  assert.ok(changes.every(([kind])=>kind==='replace'),
    'applying a history entry must not push another entry and trap Back');
}
assert.equal(ctx.S.active,'192.168.1.20:5555');
assert.equal(ctx.S.view,'fleet');
""")


def test_navigation_shortcuts_guards_and_history_remain_functional():
    run_js(r"""
for (const extra of [{ctrlKey:true},{altKey:true},{metaKey:true},
  {target:{tagName:'INPUT'}},{target:{tagName:'TEXTAREA'}},{target:{tagName:'SELECT'}},
  {defaultPrevented:true}]) {
  ctx.S.view='fleet'; dispatch(key('o',extra)); assert.equal(ctx.S.view,'fleet');
}
ctx.$('modal').classList.toggle('on',true);
dispatch(key('o')); assert.equal(ctx.S.view,'fleet');
ctx.$('modal').classList.toggle('on',false);
ctx.canInteract=()=>true;ctx.$('kbCapture').checked=true;
dispatch(key('o')); assert.equal(ctx.S.view,'fleet');
ctx.$('kbCapture').checked=false;
dispatch(key('o')); assert.equal(ctx.S.view,'deviations');
assert.deepEqual(changes.at(-1),['push','#deviations']);
dispatch(key('/'));assert.equal(ctx.S.view,'fleet');assert.ok(ctx.$('devSearch').focused);
ctx.S.active='usb-phone';ctx.showView('device');
dispatch(key('Escape'));assert.equal(ctx.S.view,'fleet');
ctx.S.active=null;dispatch(key('d'));assert.equal(ctx.S.view,'fleet');
ctx.location.hash='#device/usb-phone';ctx.applyHash();
assert.equal(ctx.S.active,'usb-phone');assert.equal(ctx.S.view,'device');
const count=changes.length;ctx.applyHash();assert.equal(changes.length,count);
""")


def test_switch_phone_updates_route_without_losing_editor():
    run_js(r"""
vm.runInContext(fs.readFileSync(process.argv[1]+'/devices.js','utf8'),ctx);
ctx.S.active='phone-a';ctx.S.view='device';ctx.location.hash='#device/phone-a';
ctx.REC={on:true,steps:[{kind:'home'}],dump:{old:true}};
ctx.recPause=()=>{ctx.REC.on=false};ctx.recRender=()=>{};ctx.t=k=>k;
ctx.setActive=serial=>{ctx.S.active=serial};
ctx.syncDeviceNav=()=>{};
ctx.pickPhone=(title,then)=>then('phone-b');
ctx.switchPhone();
assert.equal(ctx.location.hash,'#device/phone-b','reload must reopen the phone actually selected');
assert.equal(ctx.REC.steps.length,1);assert.equal(ctx.REC.on,false);assert.equal(ctx.REC.dump,null);
""")
