"""Bulk commands retain target identity and require a receipt from every phone."""
import subprocess
from pathlib import Path

import pytest

from _node import require_node

JS = Path(__file__).resolve().parents[2] / "frontend" / "js" / "bulk.js"

SCRIPT = r"""
const fs = require('fs'), vm = require('vm'), assert = require('assert');
const scenario = process.argv[2], calls = [], notices = [];
let resolveRequest, rejectRequest, visible = true;
const box = {dataset: {}, innerHTML: '', hidden: true, scrollIntoView() {}, querySelector: () => null};
const nodes = {modal: {classList: {contains: () => visible}}, bulkResult: box};
const strings = JSON.parse(fs.readFileSync(process.argv[3], 'utf8'));
const ctx = {window: {}, store: {get: () => ({})}, $: id => nodes[id],
    S: {selected: new Set(['A', 'B']), devices: ['A', 'B', 'C'].map(serial => ({serial, online: true}))},
    document: {addEventListener() {}, querySelectorAll: () => [], activeElement: null},
    setInterval: () => 1, clearInterval() {}, disableWithReason() {}, esc: String,
    declOfNum: (n, words) => words[0], deviceLabel: s => `Phone ${s}`,
    toast: (text, kind) => notices.push({text, kind}),
    t: (key, args = {}) => (strings[key] || key).replace(/\{(\w+)\}/g, (_, k) => args[k]),
    post: (url, body) => {
        calls.push(JSON.parse(JSON.stringify({url, body})));
        return new Promise((resolve, reject) => {resolveRequest = resolve; rejectRequest = reject;});
    }};
vm.createContext(ctx);
vm.runInContext(fs.readFileSync(process.argv[1], 'utf8'), ctx);
(async () => {
    if (scenario === 'mixed_unknown') ctx.S.selected.add('C');
    const pending = ctx.bulkAction({type: 'text', value: 'hello'}, 'Текст');
    if (scenario === 'double_click') {
        await ctx.bulkAction({type: 'text', value: 'hello'}, 'Текст');
        assert.strictEqual(calls.length, 1, 'one click in flight must own the command');
    }
    if (scenario === 'mixed_unknown') {
        resolveRequest({results: {A: {ok: true}, B: {ok: false, reason: 'offline'},
            C: {ok: false, reason: 'outcome_unknown', retryable: false}}});
    } else if (scenario === 'http_413' || scenario === 'http_422') {
        rejectRequest(Object.assign(new Error('файл больше 1024 МБ'), {status: Number(scenario.slice(5))}));
    } else if (scenario === 'http_500') {
        rejectRequest(Object.assign(new Error('Ответ сервера потерян'), {status: 500}));
    } else if (scenario === 'network_unknown') {
        rejectRequest(new Error('Failed to fetch'));
    } else if (scenario === 'empty') {
        resolveRequest({ok: true, done: 2, results: {}});
    } else if (scenario === 'malformed') {
        resolveRequest({ok: true, done: 2, results: {A: {ok: 'true'}, B: null}});
    } else if (scenario === 'partial') {
        resolveRequest({ok: true, done: 2, results: {A: {ok: true}, C: {ok: true}}});
    } else if (scenario === 'closed_retarget') {
        visible = false;
        ctx.S.selected = new Set(['C']);
        resolveRequest({done: 1, failed: 1, results: {A: {ok: true}, B: {ok: false, reason: 'offline'}}});
    } else {
        resolveRequest({done: 1, failed: 1, results: {A: {ok: true}, B: {ok: false, reason: 'offline'}}});
    }
    await pending;
    assert.strictEqual(notices.at(-1).kind, 'bad', 'missing receipt must never become success');
    if (scenario === 'mixed_unknown') {
        assert.match(notices.at(-1).text, /готово на 1, с ошибкой 1, результат неизвестен на 1/);
        assert.match(box.innerHTML, /role="status">Готово на 1 из 3[^<]*с ошибкой 1[^<]*результат неизвестен на 1/);
        assert.match(box.innerHTML, /aria-label="Телефоны с ошибкой"/);
        assert.match(box.innerHTML, /aria-label="Телефоны с неизвестным результатом"/);
        return;
    }
    if (scenario === 'http_413' || scenario === 'http_422') {
        assert.match(box.innerHTML, /файл больше 1024 МБ/);
        assert.ok(!box.innerHTML.includes('Результат неизвестен'));
        assert.ok(box.innerHTML.includes('onclick="bulkRetry()"'), 'proven rejection before execution permits retry');
        return;
    }
    if (scenario === 'http_500') assert.match(box.innerHTML, /<span>[^<]*Ответ сервера потерян/);
    if (scenario === 'closed_retarget') {
        assert.ok(!box.innerHTML.includes('Готово'), 'closed panel must not be updated');
        visible = true;
        ctx.bulkPaint();
    }
    assert.strictEqual(box.dataset.st, 'bad');
    assert.match(box.innerHTML, /Phone B/, 'the requested phone must remain visible');
    if (['empty', 'malformed', 'network_unknown', 'http_500', 'partial'].includes(scenario)) {
        assert.match(box.innerHTML, /неизвестен/i);
        assert.match(notices.at(-1).text, /результат неизвестен на/);
        assert.ok(!notices.at(-1).text.includes('с ошибкой'));
        assert.match(box.innerHTML, /aria-label="Телефоны с неизвестным результатом"/);
        assert.ok(!box.innerHTML.includes('aria-label="Телефоны с ошибкой"'));
        assert.match(box.innerHTML, scenario === 'partial' ? /Готово на 1 из 2/ : /Готово на 0 из 2/);
        assert.ok(!box.innerHTML.includes('onclick="bulkRetry()"'), 'unknown results must not offer blind replay');
        ctx.bulkRetry();
        assert.strictEqual(calls.length, 1, 'unknown outcome must not resend a possibly completed command');
        assert.ok(!box.innerHTML.includes('Phone C'), 'unrequested receipts must not enter this result');
    } else {
        assert.match(box.innerHTML, /Готово на 1 из 2/);
        ctx.bulkRetry();
        assert.deepStrictEqual(calls[1].body.serials, ['B'], 'retry only the failed original target');
        assert.deepStrictEqual(calls[1].body.action, {type: 'text', value: 'hello'});
        resolveRequest({done: 1, failed: 0, results: {B: {ok: true}}});
        await new Promise(setImmediate);
        assert.strictEqual(notices.at(-1).kind, 'ok');
    }
})().catch(error => {console.error(error); process.exitCode = 1;});
"""


@pytest.mark.parametrize("scenario", ["partial", "empty", "malformed", "network_unknown", "http_413", "http_422", "http_500", "mixed", "mixed_unknown", "double_click", "closed_retarget"])
def test_bulk_result_journey(scenario):
    result = subprocess.run(
        [require_node(), "-e", SCRIPT, str(JS), scenario, str(JS.parents[1] / "strings" / "ru.json")],
        capture_output=True, text=True,
    )
    assert result.returncode == 0, result.stderr
