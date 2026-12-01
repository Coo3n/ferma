"""Run-to-table handoff freezes selection without coercing common values."""
from pathlib import Path
import subprocess
from _node import require_node


def test_run_handoff_exact_selection_and_repeats():
    path = Path(__file__).resolve().parents[2] / 'frontend/js'
    script = r'''
const fs=require('fs'),vm=require('vm'),assert=require('assert');
const nodes={rdScen:{value:'demo'},rdRepeat:{value:'2'},rd_message:{value:'true'},rd_number:{value:'9007199254740991.1'},rdFormError:{},rdTableConfirm:{},rdTableLink:{setAttribute(){}},rdTableContinue:{focus(){}}};
const c={window:{},console,t:x=>x,Set,clearTimeout(){},S:{scenarios:[{key:'demo',params:{message:{type:'string'},number:{type:'number'}}}],devices:[{serial:'A',online:true,group:'G'},{serial:'B',online:false,group:'G'}],hidden:new Set()},$:id=>nodes[id],tpOpen:(...args)=>{c.opened=args;}};
vm.createContext(c);const draft=process.argv[1]+'/task-package-draft.js';if(fs.existsSync(draft))vm.runInContext(fs.readFileSync(draft,'utf8'),c);
vm.runInContext(fs.readFileSync(process.argv[1]+'/rundialog.js','utf8'),c);const rd=c.window.RD;
rd.picked=new Set(['A','B','GONE']);rd.who='phones';c.rdOpenTable();
assert.ok(c.opened,'handoff did not open table');assert.deepEqual(Array.from(c.opened[1].handoff.serials),['A','B','GONE']);
assert.equal(c.opened[1].handoff.values.message,'true');assert.equal(c.opened[1].handoff.values.number,'9007199254740991.1');assert.equal(c.opened[1].handoff.repeat,2);
rd.picked.clear();c.rdOpenTable();assert.deepEqual(Array.from(c.opened[1].handoff.serials),[]);
rd.who='group';rd.group='G';c.rdOpenTable();const captured=c.opened[1].handoff;c.S.devices.push({serial:'LATE',online:true,group:'G'});assert.deepEqual(Array.from(captured.serials),['A']);
c.opened=null;nodes.rdRepeat.value='201';c.rdOpenTable();assert.equal(c.opened,null);assert.match(nodes.rdFormError.textContent,/200/);assert.equal(nodes.rdFormError.hidden,false);assert.equal(nodes.rd_message.value,'true');
'''
    result = subprocess.run([require_node(), '-e', script, str(path)], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
