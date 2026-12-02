from pathlib import Path
import subprocess
from _node import require_node


def test_unknown_power_does_not_notify_recovery_or_false_low_but_confirmed_rest_does():
    script = r'''
const fs=require('fs'),vm=require('vm'),assert=require('assert'),messages=[];
const c={document:{title:'Farm',hidden:false,addEventListener(){}},window:{},t:(k,v)=>k+JSON.stringify(v),toast:t=>messages.push(t)};
vm.createContext(c);vm.runInContext(fs.readFileSync(process.argv[1],'utf8'),c);
function send(state,extra={}){c.notifyPower([{serial:'a',name:'A',online:true,power:{state,level:15},...extra}]);}
send('ok');send('critical',{power_observation_error:'power_poll_failed',power:{state:'critical',level:null}});
assert.equal(messages.length,0,'unknown power is not new critical evidence');
send('rest',{power_observation_error:'power_observation_incomplete',rest:'перегрев 47°C',power:{state:'rest',level:null}});
assert.equal(messages.length,1);assert.ok(messages[0].includes('power.t_rest'));
send('ok',{online:false});send('ok',{power_observation_error:'power_poll_failed'});
assert.equal(messages.length,1,'disconnect or failed read cannot announce recovery');
send('ok');assert.equal(messages.length,2);assert.ok(messages[1].includes('power.t_back'));
'''
    js = Path(__file__).resolve().parents[2] / 'frontend/js/notify.js'
    run = subprocess.run([require_node(), '-e', script, str(js)], capture_output=True, text=True, timeout=10)
    assert run.returncode == 0, run.stderr
