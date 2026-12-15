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

// Preserve the suffix when operators have many nearly identical logins.
const longLogin = 'catalog-north-team-123456';
assert(c.accRowLogin(longLogin).includes('<span>123456</span>'));
assert.equal(c.accRowLogin(longLogin).replace(/<[^>]+>/g,''), longLogin);

// Both saved states remain filterable, including accounts not bound to a phone.
const source = [{id:'ready', status:'active'}, {id:'draft',status:'new'}, {id:'needs-login',status:'login'}];
A.status = 'active';
assert.deepEqual(c.accShownRows(source).map(row=>row.id), ['ready']);
A.status = 'new';
assert.deepEqual(c.accShownRows(source).map(row=>row.id), ['draft']);
A.status = '';
assert.equal(c.accShownRows(source).length,3);

// Select-all follows visible rows without discarding selected hidden records.
nodes.accFilters = {innerHTML:'',hidden:false};
nodes.accStatusFilter = {innerHTML:'',value:''};
c.setHTML = (el, html) => {el.innerHTML = html};
A.items = [{id:'visible', login:'alice', platform:'vk'}, {id:'filtered', login:'bob', platform:'vk'}];
A.sel = new Set(['visible', 'filtered', 'missing']);
A.query = 'missing login';
c.renderAccFilters(c.accBaseRows());
assert.equal(nodes.accFilters.hidden, true, 'no results must remove select-all');
assert.equal(nodes.accFilters.innerHTML, '');
assert.deepEqual([...A.sel], ['visible', 'filtered', 'missing']);
A.query = 'alice';
c.renderAccFilters(c.accBaseRows());
assert.equal(nodes.accFilters.hidden, false);
assert.ok(nodes.accFilters.innerHTML.includes('accounts.vybrat_vse_pokazannye (1)'), 'visible label explains selected scope');
assert.ok(nodes.accFilters.innerHTML.includes('checked'));
A.sel.delete('visible');
A.query = '';
c.renderAccFilters(c.accBaseRows());
assert.equal(nodes.accSelAll.indeterminate, true, 'partial visible selection stays mixed');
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
for (const id of ['accGroups','accRecipients']) {
  const disclosure = nodes[id] = {open:true,querySelector(){return {focus(){focused.push(id)}}}};
  emit('keydown',{key:'Escape',target:inside,preventDefault(){prevented++}});
  assert.equal(disclosure.open,false);
  assert.equal(focused.at(-1),id);
  disclosure.open=true;
  emit('click',{target:outside});
  assert.equal(disclosure.open,false);
}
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
