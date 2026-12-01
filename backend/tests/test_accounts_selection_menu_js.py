"""Selection disclosure must keep keyboard recovery and the full account scope."""
import subprocess
from pathlib import Path

from _node import require_node

JS = Path(__file__).resolve().parents[2] / 'frontend/js/accounts.js'


def test_selection_disclosure_focus_and_scope():
    script = r'''
const fs = require('fs'), vm = require('vm'), assert = require('assert');
const listeners = {}, nodes = {}, focused = [];
const menu = nodes.accMore = {open: true};
nodes.btnAccMore = {focus(){focused.push('more')}};
nodes.accSelAll = {focus(){focused.push('selection')}};
nodes.accAddMenu = {hidden: true};
nodes.btnAccAdd = {setAttribute(){}};
const outside = {closest(){return null}};
const inside = {closest(selector){return selector === '#accMore' ? menu : null}};
const c = {
  window: {addEventListener(){}},
  document: {activeElement: outside, addEventListener(type, cb){(listeners[type] ||= []).push(cb)}},
  $: id => nodes[id], t: key => key, esc: String, PLATFORM_NAMES: {vk:'VK'},
  S: {view:'accounts', devices:[]}, setInterval(){},
};
vm.createContext(c);
vm.runInContext(fs.readFileSync(process.argv[1], 'utf8'), c);
const A = c.window.ACC;
// Initial and failed device loading must not claim a saved phone is missing.
assert.equal(c.accDeviceName('phone-1'), 'Загружаем телефон…');
c.S.devicesLoaded = true;
c.S.devicesError = true;
assert.equal(c.accDeviceName('phone-1'), 'Телефон не проверен');
c.S.devicesError = false;
assert.equal(c.accDeviceName('phone-1'), 'accounts.telefon_ne_v_ferme');
c.S.devices = [{serial:'phone-1', name:'Телефон 1'}];
assert.equal(c.accDeviceName('phone-1'), 'Телефон 1');

A.sel = new Set(['visible', 'filtered', 'missing']);
const emit = (type, event) => (listeners[type] || []).forEach(fn => fn(event));
let prevented = 0;
emit('keydown', {key:'Escape', target:inside, preventDefault(){prevented++}});
assert.equal(menu.open, false, 'Escape leaves no expanded secondary actions');
assert.deepEqual(focused, ['more'], 'Escape returns focus to the disclosure');
assert.equal(prevented, 1);
assert.deepEqual([...A.sel], ['visible', 'filtered', 'missing'], 'closing never narrows selection');
menu.open = true;
emit('focusout', {target:inside, relatedTarget:inside});
assert.equal(menu.open, true, 'Tab between actions must retain disclosure');
emit('focusout', {target:inside, relatedTarget:null});
assert.equal(menu.open, true, 'DOM replacement must not close a focused disclosure');
emit('focusout', {target:inside, relatedTarget:outside});
assert.equal(menu.open, false, 'Tab out closes secondary actions');
assert.deepEqual(focused, ['more'], 'Tab out must not take focus back');
menu.open = true;
emit('click', {target:outside});
assert.equal(menu.open, false, 'outside click closes secondary actions');
assert.deepEqual(focused, ['more'], 'outside click keeps intentional focus');
// Clearing explicitly removes the entire scope, including filtered/missing IDs,
// and moves keyboard focus to a surviving list control.
c.document.activeElement = {closest(){return {id:'accSelBar'}}};
let renders = 0;
c.renderAccounts = () => {renders++};
A.bulkResult = {error:true, message:'old failure'};
c.accSelClear();
assert.equal(A.sel.size, 0);
assert.equal(A.bulkResult, null);
assert.equal(renders, 1);
assert.equal(focused.at(-1), 'selection');
console.log('DONE');
'''
    result = subprocess.run([require_node(), '-e', script, str(JS)], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    assert 'DONE' in result.stdout
