"""Structured environment rendering and late-result ownership, no browser/device."""
import subprocess
from pathlib import Path
from _node import require_node


def test_capability_report_escapes_data_and_ignores_replaced_or_cleared_dialog():
    root = Path(__file__).resolve().parents[2]
    script = r'''
const fs=require('fs'),vm=require('vm'),assert=require('assert');
const node=()=>({textContent:'',innerHTML:'',hidden:true,classList:{toggle(){},contains:()=>true}});
const nodes={devOut:node(),devOutput:node(),devCapabilityReport:node(),devDiagnosticStatus:node(),modal:node()};
const pending=[];
const c={$:id=>nodes[id],S:{active:'phone/a'},toolsRegister(){},encodeURIComponent,
esc:x=>String(x??'').replace(/[&<>"']/g,ch=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[ch])),
api:url=>new Promise((resolve,reject)=>pending.push({url,resolve,reject}))};
vm.createContext(c);vm.runInContext(fs.readFileSync(process.argv[1]+'/frontend/js/device-tools.js','utf8'),c);
const report={status:'partial',adb_uid:0,adb_shell_root:true,su_present:true,root_granted:null,
os:{release:'<img src=x onerror=alert(1)>',sdk:34},build:{type:'user',debuggable:false,tags:['release-keys']},
selinux:'enforcing',emulator:{status:'hints_found',hints:['qemu_property']},play_integrity:{status:'unknown'}};
(async()=>{
 const html=c.devCapabilitiesHtml(report);
 assert.ok(!html.includes('<img'),'untrusted values entered HTML');
 assert.ok(html.includes('&lt;img') && html.includes('Не проверено'));
 assert.ok(html.includes('Права root у приложения') && html.includes('Play Integrity'));
 let first=c.showCapabilities();assert.equal(pending[0].url,'/api/devices/phone%2Fa/capabilities');
 const newer=node();nodes.devCapabilityReport=newer;nodes.devOut=node();c.S.active='phone-b';
 pending[0].resolve(report);await first;assert.equal(newer.innerHTML,'','stale phone result');
 let second=c.showCapabilities();c.clearDevOut();pending[1].resolve(report);await second;
 assert.equal(newer.innerHTML,'','clear must cancel late report');
 let third=c.showCapabilities();pending[2].resolve(report);await third;
 assert.equal(newer.hidden,false);assert.equal(nodes.devOutput.hidden,false);assert.equal(nodes.devOut.hidden,true);
 c.clearDevOut();assert.equal(nodes.devOutput.hidden,true);assert.equal(newer.hidden,true);
})().catch(e=>{console.error(e);process.exit(1)});
'''
    result = subprocess.run([require_node(), '-e', script, str(root)], capture_output=True, text=True)
    assert result.returncode == 0, result.stdout + result.stderr
