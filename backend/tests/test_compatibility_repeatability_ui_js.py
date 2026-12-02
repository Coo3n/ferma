"""Repeat counts must not imply probability or turn missing history into success."""
from pathlib import Path
import subprocess

from _node import require_node


def test_repeatability_disclosure_counts_and_missing_states():
    root = Path(__file__).resolve().parents[2]
    script = r'''
const fs=require('fs'),vm=require('vm'),assert=require('assert');
const c={Date,esc:x=>String(x??'').replace(/[&<>"']/g,ch=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[ch])),t:x=>x};
vm.createContext(c);vm.runInContext(fs.readFileSync(process.argv[1],'utf8'),c);
const row={serial:'one',name:'Phone',online:true,state:'clean',tested_current:true,profile:{}};
const repeat={state:'available',total:5,counts:{clean:3,failed:2,intervened:0,cancelled:0,unknown:0},first_at:100,last_at:200,mixed:true,limited:false,max_attempts:20,retention:{truncated:false,history_reset:false},scope:'same_device_bundle_observed_environment'};
for(const value of [undefined,{state:'not_recorded'},{state:'uncomparable'},{...repeat,total:1,counts:{...repeat.counts,clean:1,failed:0}}]) {
 const html=c.compatibilityRowHtml({...row,repeatability:value},0);
 assert(!html.includes('cm-repeatability'),'no repeat panel for absent or single comparable attempt');
 assert(!html.includes('Без сбоя: 0'),'missing counts cannot be displayed as zero failures');
}
const html=c.compatibilityRowHtml({...row,repeatability:repeat},0);
assert(html.includes('Результаты повторов'),'use the bounded-history label');
assert(html.includes('Без сбоя: 3')&&html.includes('Сбой: 2'));
assert(html.includes('Разные результаты'));
assert(html.includes('параметры')&&html.includes('аккаунта'),'expose non-comparable context limits');
assert(html.includes('20')&&html.includes('5'),'show the window and actual attempt count');
assert(!html.includes('%')&&!html.includes('нестабил'),'no percentages or instability diagnosis');
assert(html.includes('<details class="cm-repeatability"'),'use a native keyboard-accessible disclosure');
const limited=c.compatibilityRowHtml({...row,repeatability:{...repeat,limited:true,retention:{truncated:true,history_reset:true}}},0);
assert(limited.includes('более старые попытки')&&limited.includes('сбрасывалась'),'distinguish window and storage retention');
const allKinds=c.compatibilityRowHtml({...row,repeatability:{...repeat,total:5,mixed:false,counts:{clean:1,failed:1,intervened:1,cancelled:1,unknown:1}}},0);
assert(allKinds.includes('С вмешательством: 1')&&allKinds.includes('Отменено: 1')&&allKinds.includes('Итог неизвестен: 1'));
const unavailable=c.compatibilityRowHtml({...row,repeatability:{state:'unavailable',counts:null,total:null}},0);
assert(unavailable.includes('role="alert"')&&unavailable.includes('Результаты повторов недоступны'));
assert(unavailable.includes('compatibilityRefresh()'),'unavailable history has a retry action');
assert(!unavailable.includes('Без сбоя: 0'));
for(const invalid of [{...repeat,total:null},{...repeat,counts:null},{...repeat,total:6},{...repeat,total:21}]) {
 assert(c.compatibilityRowHtml({...row,repeatability:invalid},0).includes('Результаты повторов недоступны'),'partial counts cannot masquerade as observations');
}
console.log('PASS');
'''
    out = subprocess.run([require_node(), '-e', script, str(root / 'frontend/js/compatibility-matrix.js')], capture_output=True, text=True)
    assert out.returncode == 0, out.stdout + out.stderr
