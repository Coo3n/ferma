"""Task 3 regressions: execute real UI functions with isolated DOM/API doubles."""
import subprocess
from pathlib import Path

import pytest

from _node import require_node

JS = Path(__file__).resolve().parents[2] / "frontend" / "js"

SCRIPT = r"""
const fs = require('fs'), vm = require('vm'), assert = require('assert');
const [dir, test] = process.argv.slice(1);
const nodes = {}, requests = [], notices = [], storage = new Map(); let commandSeq = 0;
const element = () => ({innerHTML: '', textContent: '', value: '', dataset: {}, style: {},
    attrs: {}, setAttribute(k, v) {this.attrs[k] = String(v);},
    removeAttribute(k) {delete this.attrs[k];}, getAttribute(k) {return this.attrs[k] ?? null;},
    hidden: false, disabled: false, focus() {}, querySelector() {return null;},
    querySelectorAll() {return [];}, classList: {contains: () => true}});
for (const id of ['mTitle', 'mBody', 'mActs', 'modal', 'rdRepeat', 'rdScen', 'rdGo', 'rdFormError', 'schParams', 'schName',
    'schForm', 'schScen', 'schSave', 'schGroup', 'schTag', 'schFrom', 'schTo', 'schRuns',
    'jobLive', 'jobHeld', 'jobRepair', 'jobSteps', 'jobLog', 'jobLogEmpty', 'jobArts']) nodes[id] = element();
nodes.rdRepeat.value = '1';
const select = {value: 'old', dataset: {group: 'g'}};
let groupSelects = [select], modalOpen = true, closeCalls = 0, navigationCalls = 0;
nodes.modal.classList.contains = () => modalOpen;
const cell = element();
const ctx = {window: {}, navigator: {locks: {request: async (key, fn) => fn()}}, crypto: {randomUUID: () => 'group-' + ++commandSeq},
    store: {get: (k,d) => storage.has(k) ? storage.get(k) : d, set: (k,v) => storage.set(k,v)},
    clearTimeout() {}, modalSheet() {}, S: {devices: [{serial: 'a', group: 'g', online: true}],
    hidden: new Set(), scenarios: [{key: 'available', name: 'Available', params: []}]},
    $: id => nodes[id], CSS: {escape: s => s},
    document: {querySelector: () => cell, querySelectorAll: () => groupSelects},
    esc: s => String(s).replaceAll('&', '&amp;').replaceAll('"', '&quot;').replaceAll('<', '&lt;'),
    t: (k, v) => k + (v ? JSON.stringify(v) : ''),
    setText: (el, text) => {el.textContent = text;},
    setHTML: (el, html) => {if (el) el.innerHTML = html;},
    disableWithReason: (el, disabled, reason) => {el.disabled = disabled; el.title = reason;},
    toast: (...args) => notices.push(args),
    closeModal() {closeCalls++; modalOpen = false;}, openModal() {modalOpen = true;},
    showRuns() {navigationCalls++;},
    paramsFormHtml: () => '', paramsRead: () => ({}), emptyBig: () => '<empty>',
    post: (url, body) => new Promise((resolve, reject) => requests.push({url, body, resolve: result => resolve(url === '/api/run' ? {ok:true,command_id:body.command_id,batch:'batch',jobs:result.jobs.map(j=>({...j,batch:'batch'}))} : result), reject})),
    api: (url, opts) => url.startsWith('/api/run/commands/') ? new Promise((resolve,reject)=>requests.push({url,resolve,reject})) : Promise.resolve([])};
vm.createContext(ctx);
for (const file of ['rundialog.js', 'schedule.js', 'jobs.js']) vm.runInContext(fs.readFileSync(dir + '/' + file, 'utf8'), ctx);
// These group handlers run after rdGroupsOpen in the browser. Preserve that
// mode when supplying its DOM directly; ordinary recovery has a different owner.
ctx.window.RD.mode = 'groups';
// Account preflight and submission races begin after Android readiness.
// The real readiness gate and scope races are covered in test_run_readiness_js.
ctx.rdReadinessFor = () => ({loading: false, hasErrors: false});
// jobs.js defines showRuns too; isolate navigation from its unrelated polling.
ctx.showRuns = () => {navigationCalls++;};
const ready = {counts: {ready: 1}, devices: {a: {status: 'ready'}}};
const blocked = {counts: {no_account: 1}, devices: {a: {status: 'no_account', platform: 'vk'}}};
const flush = async () => {for (let i = 0; i < 10; i++) await Promise.resolve();};
const noRun = () => assert.strictEqual(requests.filter(r => r.url === '/api/run').length, 0, 'unsafe run sent');
const start = () => ctx.rdGroupsGo({currentTarget: element()});
// Minimal select DOM: browser chooses selected option, otherwise first option.
function renderSelects() {
    for (const match of nodes.mBody.innerHTML.matchAll(/<select\b([^>]*)>([\s\S]*?)<\/select>/g)) {
        const id = /id="([^"]+)"/.exec(match[1])?.[1];
        if (!id) continue;
        const options = [...match[2].matchAll(/<option\b([^>]*)>([\s\S]*?)<\/option>/g)].map(m => ({
            value: /value="([^"]*)"/.exec(m[1])?.[1] ?? m[2], selected: /\bselected\b/.test(m[1]), text: m[2]}));
        nodes[id].options = options;
        nodes[id].value = (options.find(o => o.selected) || options[0] || {}).value || '';
    }
}
Object.defineProperty(nodes.mBody, 'innerHTML', {get() {return this.html || '';}, set(v) {this.html = v; renderSelects();}});
(async () => {
    if (test === 'reverse_responses') {
        const old = ctx.rdGroupCheck(select);
        select.value = 'new';
        const current = ctx.rdGroupCheck(select);
        requests[1].resolve(blocked); await current;
        requests[0].resolve(ready); await old;
        start(); await flush(); noRun();
        assert.ok(cell.innerHTML.includes('<b>0</b>'), 'stale response replaced current summary');
    } else if (test === 'run_before_response' || test === 'current_error') {
        const first = ctx.rdGroupCheck(select); requests[0].resolve(ready); await first;
        select.value = 'new';
        const pending = ctx.rdGroupCheck(select);
        if (test === 'current_error') {requests[1].reject(new Error('preflight failed')); await pending;}
        start(); await flush(); noRun();
        // The click's own retry must also fail closed, not restore the old cache.
        requests[requests.length - 1].reject(new Error('latest preflight failed'));
        await flush(); noRun();
        if (test === 'run_before_response') {requests[1].resolve(ready); await pending; noRun();}
    } else if (test === 'changed_phones' || test === 'changed_scenario_without_event') {
        const first = ctx.rdGroupCheck(select); requests[0].resolve(ready); await first;
        if (test === 'changed_phones') ctx.S.devices[0].online = false;
        else select.value = 'new';
        start(); await flush(); noRun();
    } else if (test === 'same_key_generation') {
        const old = ctx.rdGroupCheck(select), current = ctx.rdGroupCheck(select);
        requests[1].resolve(blocked); await current;
        requests[0].resolve(ready); await old;
        start(); await flush(); noRun();
    } else if (test === 'selection_changes_while_go_waits') {
        start(); await flush(); select.value = 'new';
        requests[0].resolve(ready); await flush(); noRun();
    } else if (test === 'close_during_preflight' || test === 'replacement_group_during_preflight') {
        const operation = start(); await flush();
        assert.strictEqual(requests[0].url, '/api/run/preflight');
        ctx.closeModal();
        if (test === 'replacement_group_during_preflight') {
            groupSelects = [{value: 'replacement', dataset: {group: 'g'}}];
            ctx.openModal();
        }
        requests[0].resolve(ready); await operation;
        noRun();
        assert.strictEqual(closeCalls, 1, 'old handler closed modal after user dismissal');
        assert.strictEqual(navigationCalls, 0, 'old handler navigated away');
        assert.strictEqual(notices.length, 0, 'old handler reported completion for dismissed dialog');
        assert.strictEqual(modalOpen, test === 'replacement_group_during_preflight');
    } else if (test === 'replacement_during_run' || test === 'replacement_during_run_error') {
        const second = {value: 'second', dataset: {group: 'g2'}};
        groupSelects.push(second);
        ctx.S.devices.push({serial: 'b', group: 'g2', online: true});
        const check = ctx.rdGroupCheck(select); requests[0].resolve(ready); await check;
        const operation = start(); await flush();
        assert.strictEqual(requests[1].url, '/api/run');
        ctx.closeModal(); groupSelects = []; ctx.openModal();
        if (test === 'replacement_during_run_error') requests[1].reject(new Error('run failed'));
        else requests[1].resolve({jobs: [{id: 'accepted'}]});
        await flush();
        assert.strictEqual(requests.length, 2, 'old handler sent work for remaining groups or cancelled accepted run');
        await operation;
        assert.strictEqual(closeCalls, 1, 'old handler closed replacement modal');
        assert.strictEqual(modalOpen, true, 'replacement form was closed');
        assert.strictEqual(navigationCalls, 0, 'old handler navigated away from replacement form');
        assert.strictEqual(notices.length, 0, 'old handler reported into replacement flow');
    } else if (test === 'later_group_changed_scenario' || test === 'later_group_gained_phone') {
        const second = {value: 'second', dataset: {group: 'g2'}};
        groupSelects.push(second);
        ctx.S.devices.push({serial: 'b', group: 'g2', online: true});
        const check = ctx.rdGroupCheck(select); requests[0].resolve(ready); await check;
        const operation = start(); await flush();
        assert.strictEqual(requests[1].url, '/api/run');
        if (test === 'later_group_changed_scenario') second.value = 'not-submitted';
        else ctx.S.devices.push({serial: 'new-phone', group: 'g2', online: true});
        requests[1].resolve({jobs: [{id: 'accepted'}]}); await flush();
        assert.strictEqual(requests.length, 2, 'later group expanded or changed after submission');
        await operation;
        assert.strictEqual(closeCalls, 1);
        assert.strictEqual(navigationCalls, 1, 'accepted first group must remain discoverable');
    } else if (test === 'group_double_submit' || test === 'group_reopen_during_submit') {
        nodes.rdGroupStart = element();
        const button = nodes.rdGroupStart;
        const operation = ctx.rdGroupsGo({currentTarget: button});
        requests[0].resolve(ready); await flush();
        assert.strictEqual(requests.filter(r => r.url === '/api/run').length, 1);
        if (test === 'group_double_submit') {
            assert.strictEqual(button.disabled, true, 'preflight re-enabled the submitting button');
            // Changing a selection during submission must not unlock another run.
            const check = ctx.rdGroupCheck(select);
            await ctx.rdGroupsGo({currentTarget: button});
            await ctx.rdGroupsGo();
            assert.strictEqual(requests.filter(r => r.url === '/api/run').length, 1);
            requests[2].resolve(ready); await check;
            requests[1].resolve({jobs: [{id: 'accepted'}]}); await operation;
        } else {
            ctx.closeModal();
            groupSelects = [{value: 'new', dataset: {group: 'g'}}];
            nodes.rdRepeat = element(); nodes.rdRepeat.value = '1';
            nodes.rdGroupStart = element(); ctx.openModal();
            const replacement = ctx.rdGroupsGo({currentTarget: nodes.rdGroupStart});
            await flush();
            assert.strictEqual(requests[2].url, '/api/run/commands/group-1');
            assert.strictEqual(requests.filter(r => r.url === '/api/run').length, 1, 'reopen duplicated the pending command');
            requests[1].resolve({jobs: [{id: 'old'}]}); await operation;
            assert.strictEqual(modalOpen, true, 'old completion closed recovery dialog');
            assert.strictEqual(navigationCalls, 0);
            requests[2].resolve({ok:true,command_id:'group-1',batch:'batch',jobs:[{id:'old',batch:'batch'}]}); await replacement;
        }
        assert.strictEqual(navigationCalls, 1);
    } else if (test === 'valid_group_runs') {
        const check = ctx.rdGroupCheck(select); requests[0].resolve(ready); await check;
        start(); await flush();
        const run = requests.find(r => r.url === '/api/run');
        assert.ok(run, 'current successful check must allow run');
        assert.deepStrictEqual(JSON.parse(JSON.stringify(run.body)), {scenario: 'old', serials: ['a'], repeat: 1, command_id:'group-1'});
        run.resolve({jobs: [{id: 'accepted'}]}); await flush();
        assert.strictEqual(closeCalls, 1, 'owned dialog must close normally');
        assert.strictEqual(navigationCalls, 1, 'owned operation must show its accepted run');
    } else if (test.startsWith('schedule_')) {
        const kind = test === 'schedule_missing_tag' ? 'tag' : 'group';
        ctx.S.devices[0].tags = ['first-tag'];
        vm.runInContext(`SCH.items = [{id: 's', name: 'shift', scenario: 'deleted', params: {},
            target: {kind: '${kind}', value: 'missing-target'}, days: [0],
            window: {from: '10:00', to: '14:00'}, runs_per_day: 1}]`, ctx);
        ctx.schEdit('s');
        if (test === 'schedule_missing_scenario') {
            assert.strictEqual(nodes.schScen.value, 'deleted', 'deleted scenario silently replaced');
            assert.ok(nodes.schScen.options.find(o => o.value === 'deleted').text.includes('schedule.scenario_missing'));
            assert.strictEqual(nodes.schSave.disabled, true);
            await ctx.schSave(nodes.schSave);
            assert.strictEqual(requests.length, 0, 'deleted scenario saved');
            nodes.schScen.value = 'available'; ctx.schParamsRender();
            assert.strictEqual(nodes.schSave.disabled, false, 'replacement scenario should unlock save');
        } else {
            const el = nodes[kind === 'tag' ? 'schTag' : 'schGroup'];
            assert.strictEqual(el.value, 'missing-target', 'missing target silently replaced');
            assert.ok(el.options.find(o => o.value === 'missing-target').text.includes('schedule.' + kind + '_missing'));
        }
    } else if (test === 'reset_details') {
        nodes.jobRepair.innerHTML = '<button>old repair</button>'; nodes.jobSteps.innerHTML = '<ol>old steps</ol>';
        ctx.S.job = 'old'; ctx.resetJobView();
        assert.strictEqual(nodes.jobRepair.innerHTML, '', 'repair from previous run remains');
        assert.strictEqual(nodes.jobSteps.innerHTML, '', 'steps from previous run remain');
        assert.strictEqual(ctx.S.job, null);
    } else throw Error('unknown test');
})().catch(e => {console.error(e); process.exitCode = 1;});
"""


@pytest.mark.parametrize("case", [
    "reverse_responses", "run_before_response", "current_error", "changed_phones",
    "changed_scenario_without_event", "same_key_generation", "selection_changes_while_go_waits",
    "valid_group_runs", "schedule_missing_scenario", "schedule_missing_group",
    "schedule_missing_tag", "reset_details",
    "close_during_preflight", "replacement_group_during_preflight",
    "replacement_during_run", "replacement_during_run_error",
    "later_group_changed_scenario", "later_group_gained_phone",
    "group_double_submit", "group_reopen_during_submit",
])
def test_task3_regression(case):
    res = subprocess.run([require_node(), "-e", SCRIPT, str(JS), case], capture_output=True, text=True)
    assert res.returncode == 0, res.stderr
