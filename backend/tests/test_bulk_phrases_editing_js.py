"""Phrase-library controls stay behind explicit editing without sending to phones."""
import subprocess
from pathlib import Path

from _node import require_node

JS = Path(__file__).resolve().parents[2] / "frontend" / "js" / "bulk.js"

SCRIPT = r"""
const fs = require('fs'), vm = require('vm'), assert = require('assert');
const listeners = {}, nodes = {}, calls = [];
const makeNode = id => nodes[id] = {id, hidden: false, disabled: false, innerHTML: '', textContent: '',
    value: '', dataset: {}, attributes: {}, offsetParent: {}, setAttribute(k,v) {this.attributes[k] = v;},
    focus() {document.activeElement = this;}, select() {}, classList: {toggle() {}, remove() {}}};
['bulkPhrases', 'phTabs', 'phList', 'phHint', 'phFoot', 'phEditor', 'phEdit', 'phAdd', 'phAddBtn',
 'phCount', 'phDel', 'phSave', 'bulkText', 'bulkRemember'].forEach(makeNode);
const document = {getElementById: id => nodes[id] || null, querySelector: () => null,
    querySelectorAll: () => [], activeElement: null,
    addEventListener(type, cb) {(listeners[type] ||= []).push(cb);}};
const strings = JSON.parse(fs.readFileSync(process.argv[2], 'utf8'));
const ctx = {window: {}, store: {get: () => ({})}, document, $: id => nodes[id],
    CSS: {escape: String}, setTimeout: () => 1, clearTimeout() {}, setInterval() {},
    clearInterval() {}, toast() {}, phrCount: () => 1, esc: String,
    disableWithReason(el, disabled) {el.disabled = disabled;},
    t: (key, args = {}) => (strings[key] || key).replace(/\{(\w+)\}/g, (_, k) => args[k])};
vm.createContext(ctx);
vm.runInContext(fs.readFileSync(process.argv[1], 'utf8') + ';this.PH = PH;', ctx);
ctx.bulkAction = action => calls.push(JSON.parse(JSON.stringify(action)));
ctx.PH.state = {active: 'a', groups: [{id: 'a', name: 'Общие', items: ['Привет']},
    {id: 'b', name: 'Пустая', items: []}]};
const trigger = (type, closest, extra = {}) => {
    const event = {target: {closest}, preventDefault() {}, stopPropagation() {}, ...extra};
    listeners[type].forEach(cb => cb(event));
};

ctx.phrasesRender();
assert.strictEqual(nodes.phEditor.hidden, true, 'the library editor is hidden by default');
assert.strictEqual(nodes.phEdit.textContent, 'Редактировать фразы');
assert.strictEqual(nodes.phEdit.attributes['aria-expanded'], 'false');
assert.match(nodes.phTabs.innerHTML, /Общие/);
assert.match(nodes.phList.innerHTML, /class="ph-say"/);
assert.ok(!nodes.phList.innerHTML.includes('class="ph-x"'));
assert.ok(!nodes.phTabs.innerHTML.includes('id="phPlus"'));
assert.strictEqual(nodes.bulkRemember.hidden, true, 'empty text has no Remember action');
nodes.bulkText.value = '  '; ctx.bulkTextChanged();
assert.strictEqual(nodes.bulkRemember.hidden, true);
nodes.bulkText.value = 'Новая'; ctx.bulkTextChanged();
assert.strictEqual(nodes.bulkRemember.hidden, false);
ctx.phraseSave();
assert.deepStrictEqual(Array.from(ctx.PH.state.groups[0].items), ['Привет', 'Новая']);
assert.strictEqual(ctx.PH.editing, false, 'quick save keeps the send mode');

ctx.phrasesToggleEditing();
assert.strictEqual(nodes.phEditor.hidden, false);
assert.strictEqual(nodes.phEdit.textContent, 'Готово');
assert.strictEqual(nodes.phEdit.attributes['aria-expanded'], 'true');
assert.match(nodes.phList.innerHTML, /class="ph-x"/);
assert.ok(!nodes.phList.innerHTML.includes('class="ph-say"'), 'editing cannot send by clicking a phrase');
assert.match(nodes.phTabs.innerHTML, /id="phPlus"/);
trigger('keydown', () => null, {key: 'F1'});
assert.strictEqual(calls.length, 0, 'editing cannot send via F1');
const phraseTarget = selector => selector === '#bulkPhrases' ? nodes.bulkPhrases
    : selector === '.ph-say' ? {dataset: {i: '0'}} : null;
trigger('click', phraseTarget);
assert.strictEqual(calls.length, 0, 'stale phrase targets cannot send while editing');
nodes.phAdd.value = 'Из редактора'; ctx.phrasesAdd();
assert.strictEqual(ctx.PH.state.groups[0].items.at(-1), 'Из редактора');
ctx.phrasesSwitch('b');
assert.strictEqual(ctx.PH.editing, true, 'group switching keeps the editor open');
assert.strictEqual(nodes.phHint.hidden, false, 'editing still labels the selected group');
assert.match(nodes.phList.innerHTML, /Впишите первую/);
ctx.phrasesToggleEditing();
assert.strictEqual(nodes.phEditor.hidden, true);
assert.strictEqual(nodes.phHint.hidden, true, 'empty groups have no unused keyboard hint');
assert.ok(!nodes.phList.innerHTML.includes('Впишите первую в строке ниже'), 'no hidden-field instructions');
ctx.phrasesSwitch('a');
assert.strictEqual(nodes.phHint.hidden, false, 'the keyboard hint returns with saved phrases');
trigger('keydown', () => null, {key: 'F1'});
assert.deepStrictEqual(calls, [{type: 'text', value: 'Привет'}], 'send-mode hotkeys retain their behavior');
trigger('click', phraseTarget);
assert.strictEqual(calls.length, 2, 'send-mode phrase clicks still work');
const tab = {dataset: {id: 'a'}};
trigger('dblclick', selector => selector === '#phTabs .ph-tab' ? tab : null);
assert.strictEqual(ctx.PH.renaming, null, 'normal group navigation cannot enter rename implicitly');

ctx.PH.state = null; ctx.PH.error = ''; ctx.phrasesRender();
assert.strictEqual(nodes.phHint.hidden, false, 'loading feedback remains visible');
assert.strictEqual(nodes.phEditor.hidden, true);
assert.strictEqual(nodes.phEdit.hidden, true);
assert.match(nodes.phHint.innerHTML, /ph-skel/);
ctx.PH.error = 'Нет связи'; ctx.phrasesRender();
assert.match(nodes.phHint.innerHTML, /Нет связи/);
assert.match(nodes.phHint.innerHTML, /phrasesLoad\(\)/);
assert.strictEqual(nodes.bulkRemember.disabled, true, 'unloaded phrases cannot be saved');
"""


def test_bulk_phrases_explicit_edit_mode():
    result = subprocess.run(
        [require_node(), "-e", SCRIPT, str(JS), str(JS.parents[1] / "strings" / "ru.json")],
        capture_output=True, text=True,
    )
    assert result.returncode == 0, result.stderr
