"""Панель «Каждому своё»: разбор строк файла и предпросмотр (bulk.js)."""
import subprocess
from pathlib import Path

import pytest

from _node import require_node

JS = Path(__file__).resolve().parents[2] / "frontend" / "js" / "bulk.js"

SCRIPT = r"""
const fs = require('fs'), vm = require('vm'), assert = require('assert');
const src = fs.readFileSync(process.argv[1], 'utf8');
const a = src.indexOf('/* строки: начало */'), b = src.indexOf('/* строки: конец */');
assert.ok(a > 0 && b > a, 'нет маркеров блока');
const ctx = {};
vm.createContext(ctx);
vm.runInContext(src.slice(a, b) + ';this.rows=bulkLinesRows;this.plan=bulkLinesPlan', ctx);
assert.deepStrictEqual(JSON.parse(JSON.stringify(ctx.rows(' a \n\nb\r\n c '))), ['a', 'b', 'c']);
assert.strictEqual(ctx.rows('x\n'.repeat(9000)).length, 5000);
const plan = ctx.plan(['Т1', 'Т2', 'Т3'], ['one', 'two'], 'order');
assert.deepStrictEqual(JSON.parse(JSON.stringify(plan)), [
  {name: 'Т1', text: 'one'}, {name: 'Т2', text: 'two'}, {name: 'Т3', text: null}]);
const cyc = ctx.plan(['Т1', 'Т2', 'Т3'], ['one', 'two'], 'cycle');
assert.deepStrictEqual(JSON.parse(JSON.stringify(cyc.map(x => x.text))), ['one', 'two', 'one']);
"""


def test_lines_helpers():
    node = require_node()
    out = subprocess.run([node, "-e", SCRIPT, str(JS)], capture_output=True, text=True)
    assert out.returncode == 0, out.stderr


RETRY_SCRIPT = r"""
const fs = require('fs'), vm = require('vm'), assert = require('assert');
const mode = process.argv[2], changeForm = process.argv[3] === 'true', calls = [];
const controls = {bulkLines: {value: 'alpha\nbeta'}, bulkLinesMode: {value: mode},
    bulkLinesSep: {value: ';'}, bulkLinesTpl: {value: '{1}'}, bulkLinesClear: {checked: true}};
const math = Object.create(Math); let random = 0;
math.random = () => [0, .9, 0][random++ % 3];
const ctx = {window: {}, Math: math, store: {get: () => ({})}, $: id => controls[id],
    S: {selected: new Set(['A', 'B']), devices: [{serial: 'A', online: true}, {serial: 'B', online: true}]},
    document: {addEventListener() {}, querySelectorAll: () => [], activeElement: null},
    setInterval: () => 1, clearInterval() {}, toast() {}, t: k => k,
    post: async (url, body) => {
        calls.push(JSON.parse(JSON.stringify(body)));
        return {done: 1, failed: 1, results: {A: {ok: true}, B: {ok: false, retryable: true}}};
    }};
vm.createContext(ctx);
vm.runInContext(fs.readFileSync(process.argv[1], 'utf8'), ctx);
ctx.bulkBox = () => ({}); ctx.bulkPaint = () => true; ctx.bulkReport = () => {};
(async () => {
    await ctx.bulkSendLines();
    assert.deepStrictEqual(calls[0].assignments, {A: 'alpha', B: 'beta'});
    const randomAfterFirstRun = random;
    if (changeForm) {
        controls.bulkLines.value = 'changed'; controls.bulkLinesMode.value = 'random';
        controls.bulkLinesSep.value = ':'; controls.bulkLinesTpl.value = 'changed'; controls.bulkLinesClear.checked = false;
    }
    ctx.bulkRetry();
    await Promise.resolve(); await Promise.resolve();
    const retry = calls[1];
    assert.deepStrictEqual(retry.serials, ['B']);
    assert.strictEqual(retry.assignments.B, 'beta', 'B must retain its first assigned row');
    assert.strictEqual(retry.separator, ';'); assert.strictEqual(retry.template, '{1}');
    assert.strictEqual(retry.clear, true);
    assert.deepStrictEqual(calls[0].lines, ['alpha', 'beta']);
    assert.strictEqual(random, randomAfterFirstRun, 'retry must not reroll random assignment');
})().catch(e => {console.error(e); process.exitCode = 1;});
"""


@pytest.mark.parametrize("mode", ["order", "cycle", "random"])
@pytest.mark.parametrize("change_form", [False, True])
def test_retry_keeps_original_assignment_and_form(mode, change_form):
    out = subprocess.run([require_node(), "-e", RETRY_SCRIPT, str(JS), mode, str(change_form).lower()],
                         capture_output=True, text=True)
    assert out.returncode == 0, out.stderr
