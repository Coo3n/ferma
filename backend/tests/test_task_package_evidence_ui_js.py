"""Package evidence prioritizes uncertainty without turning it into a launch verdict."""
from pathlib import Path
import subprocess
from _node import require_node


def test_package_evidence_disclosure_changes_and_safe_unknowns():
    source = Path(__file__).resolve().parents[2] / 'frontend/js/task-package.js'
    script = r'''
const fs=require('fs'),vm=require('vm'),assert=require('assert');
const c={console,window:{},Date,esc:s=>String(s).replaceAll('&','&amp;').replaceAll('<','&lt;').replaceAll('>','&gt;').replaceAll('"','&quot;')};
vm.createContext(c);vm.runInContext(fs.readFileSync(process.argv[1],'utf8'),c);
function render(devices,extra={}){
 const state={busy:false,preview:{valid:true,preview_revision:'v',rows:devices.map((d,i)=>({row_id:String(i),serial:d.serial}))},trial:'0'};
 state.readiness={key:c.tpReadinessScope(state,'accept').key,receivedAt:Date.now(),loading:false,devices,hasErrors:devices.some(d=>['error','offline'].includes(d.status)),...extra};
 return c.tpReadinessHtml(state,'accept');
}
const signal=(id,value,status='measured')=>({id,value,status,method:'id -u',confidence:status==='measured'?'high':'none',reason:status==='measured'?'observed_in_adb_shell':'unavailable_or_invalid',action:'Сопоставьте с конфигурацией.'});
const device=(serial,status='measured',signals=[],changes=[])=>({serial,status,checked_at:'2026-11-30T12:00:00Z',report:{status:status==='partial'?'partial':'complete',os:{release:'14',sdk:34},signals},history:{saved:true,changes}});
let html=render([device('COMPLETE','measured',[signal('adb_uid',2000)]),device('CHANGED','measured',[],[{signal_id:'os.release',before:'13',after:'14',before_status:'measured',after_status:'measured'}]),device('PARTIAL','partial',[signal('selinux',null,'unknown'),signal('play_integrity',null,'unknown')]),{serial:'OFFLINE',status:'offline',error:{message:'Нет подключения'}}]);
assert.ok(html.indexOf('<strong>OFFLINE')<html.indexOf('<strong>PARTIAL'),'offline must lead');
assert.ok(html.indexOf('<strong>PARTIAL')<html.indexOf('<strong>CHANGED'),'partial must precede complete changes');
assert.ok(html.indexOf('<strong>CHANGED')<html.indexOf('<strong>COMPLETE'),'changes must precede unchanged');
assert.match(html,/<details class="tp-readiness-details" open>/,'partial and changed devices must be exposed');
assert.ok(html.includes('Android: 13 → 14'),'change must name field and before/after');
assert.ok(html.includes('Не удалось измерить: SELinux'),'local unknowns must be concrete');
assert.ok(!html.includes('Не удалось измерить: SELinux, Play Integrity'),'integration unknown is not a failed local measurement');
assert.ok(html.includes('Данные получены частично'),'partial summary required');
assert.match(html,/<details class="tp-readiness-evidence-technical">/,'technical facts must start collapsed');
assert.ok(html.includes('Способ: id -u') && html.includes('Уверенность: высокая') && html.includes('Сопоставьте с конфигурацией.'));
assert.ok(html.includes('tpReadinessConsent'),'existing error acknowledgement retained');
html=render([device('PARTIAL','partial',[signal('selinux',null,'unknown')],[{signal_id:'selinux',before:'enforcing',after:null,before_status:'measured',after_status:'unknown'}])]);
assert.match(html,/<details class="tp-readiness-details" open>/);
assert.ok(html.includes('Потеря измерения') && html.includes('SELinux: enforcing → неизвестно'));
assert.ok(!html.includes('tpReadinessConsent'),'partial alone must not add error gate');
html=render([device('CHANGED','measured',[],[{signal_id:'os.sdk',before:33,after:34,before_status:'measured',after_status:'measured'}])]);
assert.match(html,/<details class="tp-readiness-details" open>/,'a complete changed device must be exposed');
assert.ok(html.includes('Уровень API: 33 → 34'));
html=render([device('OK','measured',[signal('play_integrity',null,'unknown')])]);
assert.match(html,/<details class="tp-readiness-details">/,'unchanged complete stays compact');
assert.ok(!html.includes('Данные получены частично'),'integration unknown alone must not mark partial');
html=render([device('<img src=x onerror=alert(1)>','constructor',[signal('__proto__','<script>','<img>')],[{signal_id:'<script>',before:'<img>',after:'<svg>',after_status:'<img>'}])]);
assert.ok(!html.includes('<img') && !html.includes('<script') && !html.includes('<svg'),'untrusted fields must not create markup');
assert.ok(!html.includes('undefined') && !html.includes('[object Object]'),'unknown enums need readable fallback');
const cached=device('CACHED');cached.cached=true;cached.history={saved:false,error_code:'storage_unavailable'};
html=render([cached]);assert.ok(html.includes('Из кеша') && html.includes('историю сохранить не удалось'));
console.log('DONE');
'''
    result = subprocess.run([require_node(), '-e', script, str(source)], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    assert 'DONE' in result.stdout
