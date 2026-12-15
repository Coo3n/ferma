"""Transport observations only. No farm, requests or phones."""
from test_mode_regressions_js import run_js


def check(body):
    run_js(["fleet-links.js"], r"""
const monitor=createFleetLinkMonitor();
let now=100000;
const phone=(serial,on)=>({serial, state:on?'device':'offline', online:on});
const hidden=new Set();
function observe(devices, count=2, interval=2500){
    for(let i=0;i<count;i++)monitor.observe(devices,hidden,now+=interval);
    return monitor.snapshot(hidden);
}
const both=on=>[phone('A',on),phone('B',on)];
""" + body)


def test_no_incident_on_first_poll_missing_devices_or_unconfirmed_changes():
    check("""
assert.equal(observe(both(false)),null);
assert.equal(observe(both(true)),null);
assert.equal(observe(both(false),1),null);
assert.equal(observe(both(true)),null);
assert.equal(observe(both(false),4,100),null);
assert.equal(observe([]),null);
assert.equal(observe(both(false)),null);
assert.equal(observe(both(true)),null);
assert.equal(observe(both(false),1),null);
monitor.reset();
assert.equal(observe(both(false)),null);
assert.equal(observe(both(true)),null);
now+=14000;
assert.equal(observe(both(false)),null);
""")


def test_independent_gaps_not_combined_and_hidden_or_disabled_ignored():
    check("""
observe(both(true));
assert.equal(observe([phone('A',false),phone('B',true)],4),null);
assert.equal(observe(both(false)),null);
observe(both(true));
monitor.reset();
hidden.add('A');
observe(both(true));
assert.equal(observe(both(false)),null);
hidden.clear();
monitor.reset();
observe(both(true));
assert.equal(observe([phone('A',false),{...phone('B',false),enabled:false}]),null);
monitor.reset();
observe(both(true));
assert.equal(observe([phone('A',false),{...phone('B',false),state:'unauthorized'}]),null);
""")


def test_nearby_losses_and_two_observations_per_recovery():
    check("""
observe(both(true));
assert.equal(observe([phone('A',false),phone('B',true)]),null);
const signal=observe([phone('A',false),{...phone('B',false),transport:'tcp'}]);
assert.equal(signal.offline,2);
assert.equal(signal.common,true);
assert.equal(signal.transport,'mixed');
assert.equal(observe([phone('A',true),phone('B',false)],1).offline,2);
assert.equal(observe([phone('A',true),phone('B',false)],1).offline,1);
assert.equal(observe(both(true)).offline,0);
assert.equal(observe(both(true),13),null);
""")


def test_repeat_loss_not_duplicate_readings_and_expires():
    check("""
const up=[phone('A',true)], down=[phone('A',false)];
observe(up);
assert.equal(observe(down,7),null);
observe(up);
const signal=observe(down,7);
assert.equal(signal.rows[0].count,2);
assert.equal(signal.common,false);
assert.equal(signal.offline,1);
assert.equal(observe(up,130),null);
assert.equal(observe(down),null);
""")


def test_delayed_poll_cannot_undo_newer_observation_or_trigger_false_alarm():
    run_js(["devices.js"], """
const pending=[], calls=[];
api=()=>new Promise((resolve,reject)=>pending.push({resolve,reject}));
S.view='fleet';S.devicesLoaded=true;S.devices=[];
window.fleetLinks={update:list=>calls.push(list)};
renderFleet=()=>{};deviceSignature=()=>'';
syncDeviceNav=()=>{};autoSelectFirst=()=>{};deviceHeld=()=>false;
const older=pollDevices(),olderFailure=pollDevices(),newer=pollDevices();
const devices=[{serial:'demo',online:true}];
pending[2].resolve(devices);await newer;
pending[1].reject(Error('timeout'));await olderFailure;
pending[0].resolve([]);await older;
assert.equal(calls.length,1);assert.strictEqual(S.devices,devices);
const fail=pollDevices();pending[3].reject(Error('503'));await fail;
assert.deepEqual(calls,[devices,null]);
""")
