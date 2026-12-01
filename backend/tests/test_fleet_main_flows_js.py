"""Regression coverage for fleet invalidation and clearing all filters."""
import subprocess
from pathlib import Path

import pytest
from _node import require_node

JS = Path(__file__).resolve().parents[2] / "frontend" / "js"

SCRIPT = r"""
const fs = require('fs'), vm = require('vm'), assert = require('assert');
const root = process.argv[1], scenario = process.argv[2];
const ctx = {S: {active: null, selected: new Set(), hidden: new Set(), query: '',
    devices: [{serial: 'A', name: 'A', online: true, warnings: [], group: 'real', tags: ['real']}]},
    FLEET: {filter: 'all', group: '', tag: ''}, window: {},
    document: {addEventListener() {}}, store: {get: () => 'm'},
    t: key => JSON.parse(fs.readFileSync(root + '/../strings/ru.json', 'utf8'))[key],
    $: id => controls[id] || null};
const controls = {devSearch: {value: 'query'}, groupFilter: {value: 'missing'}, tagFilter: {value: 'missing'}};
vm.createContext(ctx);
vm.runInContext(fs.readFileSync(root + '/devices.js', 'utf8'), ctx);
const fleet = fs.readFileSync(root + '/fleet.js', 'utf8');
// Evaluate real declarations without starting observers or event wiring.
for (const name of ['passesFilter', 'emptyArt', 'emptyFiltered', 'resetFleetFilters', 'setFleetFilter']) {
    const start = fleet.indexOf('function ' + name + '(');
    const end = fleet.indexOf('\n}', start) + 2;
    vm.runInContext(fleet.slice(start, end), ctx);
}
ctx.renderFleet = () => {};
if (scenario.startsWith('signature:')) {
    const field = scenario.split(':')[1];
    const d = ctx.S.devices[0];
    d.screen = {on: true, locked: false}; d.charging = false; d.width = 720; d.height = 1280;
    const before = ctx.deviceSignature([d]);
    if (field === 'on' || field === 'locked') d.screen[field] = !d.screen[field];
    else d[field] = field === 'charging' ? true : 1080;
    assert.notStrictEqual(ctx.deviceSignature([d]), before, field + ' must invalidate fleet');
} else if (scenario === 'reset') {
    Object.assign(ctx.FLEET, {filter: 'busy', group: 'missing', tag: 'missing'}); ctx.S.query = 'query';
    ctx.resetFleetFilters();
    assert.strictEqual(ctx.S.query, '');
    assert.deepStrictEqual(JSON.parse(JSON.stringify(ctx.FLEET)), {filter: 'all', group: '', tag: ''});
    for (const control of Object.values(controls)) assert.strictEqual(control.value, '');
    assert.strictEqual(ctx.passesFilter(ctx.S.devices[0]), true);
} else {
    ctx.FLEET[scenario] = 'missing';
    assert.ok(ctx.emptyFiltered().includes('resetFleetFilters()'), 'empty group/tag needs a reset action');
    assert.ok(!ctx.emptyFiltered().includes('Все телефоны скрыты'));
}
"""


@pytest.mark.parametrize("scenario", ["signature:on", "signature:locked", "signature:charging",
                                      "signature:width", "signature:height", "reset", "group", "tag"])
def test_fleet_main_flows(scenario):
    out = subprocess.run([require_node(), "-e", SCRIPT, str(JS), scenario], capture_output=True, text=True)
    assert out.returncode == 0, out.stderr
