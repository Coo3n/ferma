"""Large account and phone selections keep their scope across filters."""
import subprocess
from pathlib import Path

from _node import require_node


def test_large_account_search_selection_and_phone_status():
    script = r"""
const fs = require('fs'), vm = require('vm'), assert = require('assert');
const devices = Array.from({length:220}, (_,i) => ({
    serial:'s'+i, name:'Студия '+i, group:'Утро', tags:['Съёмка'], online:true
}));
const c = {
    S:{devices}, setInterval(){}, window:{}, document:{addEventListener(){}},
    PLATFORM_NAMES:{tg:'Телеграм',vk:'VK'}, t:k=>k, esc:String,
    attentionReason:d=>d.reason || ''
};
vm.createContext(c);
vm.runInContext(fs.readFileSync('accounts.js','utf8'),c);
const a = c.window.ACC;
a.items = Array.from({length:1200},(_,i)=>({
    id:'a'+i, login:'Автор_'+i, platform:i%2?'vk':'tg', serial:'s'+(i%220),
    password:'hiddenpassword',proxy:'hiddenproxy'
}));
a.query = 'ТЕЛЕГРАМ  Автор_1198   УТРО съёмка';
assert.deepEqual(Array.from(c.accShownRows(),item=>item.id),['a1198']);
a.query = 'hiddenpassword';assert.equal(c.accShownRows().length,0);
a.query = 'hiddenproxy';assert.equal(c.accShownRows().length,0);
a.query = '';a.sel = new Set(['a1199','a42','removed']);a.status = 'selected';
assert.deepEqual(Array.from(c.accShownRows(),item=>item.id),['a42','a1199']);
a.platform = 'vk';assert.deepEqual(Array.from(c.accShownRows(),item=>item.id),['a1199']);
c.renderAccounts=()=>{};
c.accSelAll(false);
assert.deepEqual([...a.sel],['a42','removed']);
const code=fs.readFileSync('fleet.js','utf8');
vm.runInContext(code.slice(code.indexOf('function fleetPickStatus('),code.indexOf('function fleetSelectionOpen(')),c);
assert.equal(c.fleetPickStatus(), 'Нет связи');
assert.equal(c.fleetPickStatus({online:true, enabled:false}), 'picks.disabled');
assert.equal(c.fleetPickStatus({online:true, reason:'бан'}), 'бан');
assert.equal(c.fleetPickStatus({online:true, busy_job:2}), 'Занят');
assert.equal(c.fleetPickStatus({online:true}), 'Свободен');
"""
    src = Path(__file__).resolve().parents[2] / "frontend/js"
    result = subprocess.run([require_node(), "-e", script], cwd=src, text=True, capture_output=True)
    assert result.returncode == 0, result.stderr
