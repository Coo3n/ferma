"""Measured emulator evidence remains distinguishable in current and saved UI."""
import subprocess
from pathlib import Path
from _node import require_node


def test_emulator_reasons_survive_diff_and_history_without_raw_ids():
    root = Path(__file__).resolve().parents[2]
    script = r'''
const fs=require('fs'),vm=require('vm'),assert=require('assert');
const c={window:{},esc:v=>String(v??'').replaceAll('&','&amp;').replaceAll('<','&lt;').replaceAll('>','&gt;')};
vm.createContext(c);
for(const name of ['device-tools','task-package'])vm.runInContext(fs.readFileSync(process.argv[1]+'/frontend/js/'+name+'.js','utf8'),c);
const before={status:'hints_found',hints:['qemu_property']};
const after={status:'hints_found',hints:['emulator_hardware']};
for(const format of [c.devSignalValue,c.tpReadinessEvidenceValue]){
 assert.notEqual(format(before,'measured'),format(after,'measured'));
 assert.ok(format(before,'measured').includes('QEMU'));
 assert.ok(format(after,'measured').toLowerCase().includes('оборудование'));
 assert.ok(!format(after,'unknown').toLowerCase().includes('оборудование'));
 const untrusted=format({status:'hints_found',hints:['<img src=x onerror=alert(1)>','constructor','__proto__','qemu_property','qemu_property']},'measured');
 assert.ok(!untrusted.includes('<img') && !untrusted.includes('function') && !untrusted.includes('[object'));
 assert.equal((untrusted.match(/QEMU/g)||[]).length,1);
}
const change={signal_id:'emulator',before,after,before_status:'measured',after_status:'measured'};
const device={serial:'TEST',status:'measured',checked_at:'2026-12-01T10:00:00Z',age_ms:0,
 history:{changes:[change]},report:{signals:[{id:'emulator',status:'measured',value:after,confidence:'medium',method:'allowlisted getprop emulator hints'}]}};
const batch=c.tpReadinessEvidenceDevice(device,{measured:'Измерено'});
const named=c.tpReadinessEvidenceDevice(device,{measured:'Измерено'},false,'Телефон <02>');
assert.ok(named.includes('<strong>Телефон &lt;02&gt;</strong>'));
assert.ok(named.includes('data-tp-key="device:TEST"'));
const history=c.tpHistoryDeviceHtml('TEST',device);
assert.ok(batch.includes('QEMU') && batch.toLowerCase().includes('оборудование'));
assert.ok(history.toLowerCase().includes('оборудование'));
const single=c.devCapabilityChangesHtml([change],1);
assert.ok(single.includes('QEMU') && single.toLowerCase().includes('оборудование'));
assert.ok(c.devCapabilityChangesHtml([{...change,after:null,after_status:'unknown'}],1).includes('Потеря наблюдения'));
'''
    result = subprocess.run([require_node(), '-e', script, str(root)], capture_output=True, text=True)
    assert result.returncode == 0, result.stdout + result.stderr
