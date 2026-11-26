"""Preset insertion restores only its own span links, not the existing recipe."""
import json
import subprocess
from pathlib import Path

import pytest

from _node import require_node
from farm.recorder.presets import PRESETS
from farm.recorder.steps import check_blocks

JS = Path(__file__).resolve().parents[2] / "frontend" / "js"


@pytest.mark.parametrize("inside", [False, True])
def test_scroll_feed_preset_keeps_children_and_existing_links(inside):
    preset = next(p for p in PRESETS if p["key"] == "scroll_feed_minutes")
    script = r"""
const fs = require('fs'), vm = require('vm'), assert = require('assert');
const ctx = {document: {addEventListener() {}, querySelector() { return null; }}, toast() {}, closeModal() {}, addStepRecentPush() {}};
ctx.window = ctx;
vm.createContext(ctx);
for (const name of ['recorder.js', 'blocks.js'])
    vm.runInContext(fs.readFileSync(process.argv[1] + '/' + name, 'utf8'), ctx);
vm.runInContext('recRender = () => recBlocksFix(); recSave = () => {};', ctx);
ctx.preset = JSON.parse(process.argv[2]);
const inside = process.argv[3] === 'true';
vm.runInContext(`REC.steps = [
    {id: 1, kind: 'chance', parent: null, args: {percent: 20}},
    {id: 2, kind: 'sleep', parent: 1, args: {seconds: 2}},
    {id: 3, kind: 'sleep', parent: 1, args: {seconds: 3}},
    {id: 4, kind: 'sleep', parent: null, args: {seconds: 4}}
]; REC.nextId = 5; REC.insertAfter = ${inside ? '2' : 'null'};`, ctx);
const existing = ctx.REC.steps.slice();
const before = JSON.stringify(existing);
vm.runInContext("recLibAdd(preset, {minutes: '7'})", ctx);
const added = ctx.REC.steps.filter(s => s.id >= 5);
assert.deepStrictEqual(Array.from(added, s => s.kind), ['loop', 'swipe', 'sleep']);
const [head, swipe, pause] = added;
assert.strictEqual(swipe.parent, head.id, 'swipe must belong to preset loop');
assert.strictEqual(pause.parent, head.id, 'pause must belong to preset loop');
assert.strictEqual(head.parent ?? null, inside ? 1 : null);
assert.ok(!('span' in head.args), 'editor uses parent, not stale span');
assert.strictEqual(JSON.stringify(existing), before, 'existing steps must stay untouched');
const payload = vm.runInContext('recPayload({})', ctx);
const at = ctx.REC.steps.indexOf(head);
assert.strictEqual(payload.steps[at].args.span, 2);
assert.strictEqual(payload.steps[at].args.minutes, 7);
assert.strictEqual(payload.steps[0].args.span, inside ? 5 : 2);
if (inside) assert.strictEqual(ctx.REC.insertAfter, pause.id);
"""
    res = subprocess.run(
        [require_node(), "-e", script, str(JS), json.dumps(preset), json.dumps(inside)],
        capture_output=True, text=True,
    )
    assert res.returncode == 0, res.stderr


@pytest.mark.parametrize("depth", [2, 3])
def test_scroll_feed_preset_depth_limit_is_atomic(depth):
    preset = next(p for p in PRESETS if p["key"] == "scroll_feed_minutes")
    script = r"""
const fs = require('fs'), vm = require('vm'), assert = require('assert');
const ctx = {document: {addEventListener() {}, querySelector() { return null; }},
    t: k => k, toast() {}, closeModal() {}, addStepRecentPush() {}};
ctx.window = ctx;
vm.createContext(ctx);
for (const name of ['recorder.js', 'blocks.js'])
    vm.runInContext(fs.readFileSync(process.argv[1] + '/' + name, 'utf8'), ctx);
vm.runInContext(`this.renders = 0; this.saves = 0;
    recRender = () => { renders++; recBlocksFix(); }; recSave = () => { saves++; };`, ctx);
ctx.preset = JSON.parse(process.argv[2]);
const depth = Number(process.argv[3]);
vm.runInContext(`REC.steps = [
    {id: 1, kind: 'if_seen', parent: null, args: {negate: false}, any: ['text="A"']},
    {id: 2, kind: 'loop', parent: 1, args: {times: 2}},
    ${depth === 3 ? "{id: 3, kind: 'chance', parent: 2, args: {percent: 10}}," : ''}
    {id: 4, kind: 'sleep', parent: ${depth === 3 ? 3 : 2}, args: {seconds: 1}}
]; REC.nextId = 5; REC.insertAfter = 4; REC.open = 1;`, ctx);
const before = JSON.stringify(ctx.REC);
const existing = ctx.REC.steps.slice();
vm.runInContext("recLibAdd(preset, {minutes: '7'})", ctx);
if (depth === 3) {
    assert.strictEqual(JSON.stringify(ctx.REC), before, 'refusal must leave recorder state unchanged');
    assert.strictEqual(ctx.renders, 0, 'refusal must not render partial state');
    assert.strictEqual(ctx.saves, 0, 'refusal must not save a draft');
} else {
    const [head, swipe, pause] = ctx.REC.steps.slice(3);
    assert.strictEqual(head.parent, 2);
    assert.strictEqual(swipe.parent, head.id);
    assert.strictEqual(pause.parent, head.id);
    assert.strictEqual(ctx.REC.insertAfter, pause.id);
    assert.strictEqual(ctx.REC.nextId, 8);
}
existing.forEach((s, i) => assert.strictEqual(ctx.REC.steps[i], s));
process.stdout.write(JSON.stringify(vm.runInContext('recPayload({}).steps', ctx)));
"""
    res = subprocess.run(
        [require_node(), "-e", script, str(JS), json.dumps(preset), str(depth)],
        capture_output=True, text=True,
    )
    assert res.returncode == 0, res.stderr
    check_blocks(json.loads(res.stdout))
