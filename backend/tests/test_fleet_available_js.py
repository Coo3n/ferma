"""The existing phone filter should show devices free for a first trial."""
import subprocess
from pathlib import Path

from _node import require_node


JS = Path(__file__).resolve().parents[2] / "frontend/js/fleet.js"
SCRIPT = r"""
const fs = require('fs'), vm = require('vm'), assert = require('assert');
const source = fs.readFileSync(process.argv[1], 'utf8');
const ctx = {S:{hidden:new Set(), devices:[]},FLEET:{filter:'online',group:'',tag:''},BATTERY_LOW:20,
 PLATFORM_NAMES:{telegram:'Telegram'},t:key=>key,deviceHeld:d=>!!d.held};
vm.createContext(ctx);
for (const name of ['powerReason','attentionReason','fleetAvailable','passesFilter','fleetStats','statusWord']) {
 const start=source.indexOf('function '+name+'(');
 assert(start>=0,'missing '+name);
 vm.runInContext(source.slice(start,source.indexOf('\n}',start)+2),ctx);
}
const base={online:true,enabled:true,warnings:[],battery:85,accounts:[]};
const ready={...base,serial:'ready'},busy={...base,serial:'busy',busy_job:'job'},
 problem={...base,serial:'warn',accounts:[{status:'login',platform:'telegram'}]},
 offline={...base,serial:'offline',online:false},
 disabled={...base,serial:'disabled',enabled:false};
ctx.S.devices=[ready,busy,problem,offline,disabled];
assert.equal(ctx.fleetAvailable(ready),true);
for(const device of [busy,problem,offline,disabled])assert.equal(ctx.fleetAvailable(device),false);
assert.equal(ctx.passesFilter(ready),true);
for(const device of [busy,problem,offline,disabled])assert.equal(ctx.passesFilter(device),false);
const filter=ctx.fleetStats().find(card=>card.key==='online');
assert.equal(filter.label,'Свободны');assert.equal(filter.num,1);
assert.equal(ctx.statusWord(ready),'свободен');
assert.equal(ctx.statusWord(busy),'занято запуском');
const missing={...base,power:{state:'critical',level:null,grace_left:0}};
assert.ok(ctx.powerReason(missing).includes('проверить заряд'),'reconnect must not announce an unmeasured countdown');
assert.equal(ctx.fleetAvailable(missing),false);
assert.ok(ctx.powerReason({...missing,power_observation_error:'power_poll_failed'}).includes('проверить заряд'));
assert.equal(ctx.powerReason({...missing,power:{state:'rest',level:null}}),'power.otdyhaet');
"""


def test_fleet_available_filter_excludes_busy_and_problem_devices():
    result = subprocess.run([require_node(), "-e", SCRIPT, str(JS)], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
