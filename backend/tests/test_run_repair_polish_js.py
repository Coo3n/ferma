"""Regression checks for notification decisions and repair availability."""
import subprocess
from pathlib import Path

from _node import require_node

JS = Path(__file__).resolve().parents[2] / "frontend" / "js"


def test_run_notification_and_creation_actions():
    script = r"""
const fs = require('fs'), vm = require('vm'), assert = require('assert');
const dir = process.argv[1], calls = [];
const strings = JSON.parse(fs.readFileSync(dir + '/../strings/ru.json', 'utf8'));
const elements = Object.fromEntries(['mBody','mTitle','mActs'].map(k => [k, {}]));
const ctx = {console, S:{jobs:[], deviations:[]}, window:{}, document:{addEventListener(){}},
  $:id=>elements[id], t:(k,v)=> (strings[k] || k).replace(/\{(\w+)\}/g, (m,n)=>v?.[n] ?? m),
  esc:s=>String(s ?? '').replaceAll('<','&lt;'), closeModal:()=>calls.push('close'),
  openModal:()=>calls.push('open'), modalSheet(){},
  openRunDialog:o=>calls.push(o), recNew:x=>calls.push(['record',x]), aiOpen:()=>calls.push('ai')};
ctx.window=ctx;
vm.createContext(ctx);
for (const f of ['jobs','inbox','scenarios']) vm.runInContext(fs.readFileSync(dir+'/'+f+'.js','utf8'),ctx);
vm.runInContext(`
  S.jobs=[{id:'failed', status:'failed', finished_at:Date.now()/1000,
    scenario_key:'vk',serial:'phone', params:{n:2},
    error:"StepFailed: цель не найдена ни одним слоем: sel=[{'resourceId':'secret'}]"}];
  inboxRerun('failed');
`,ctx);
assert.equal(vm.runInContext('inboxCount()',ctx),1,'opening/cancelling preflight must not dismiss a failure');
assert.equal(calls.at(-1).scenario,'vk');
const html=vm.runInContext('inboxHtml()',ctx);
assert(html.includes(strings['job.target_missing']));
assert(!html.includes('<details class="job-error-details">'),'technical error belongs in the run report');
assert(html.includes('inboxOpenRun('),'steps stay directly available');
assert(html.includes('Убрать из списка'));
assert(!html.includes('StepFailed'));
ctx.deviationRepairButton=()=>'<repair>';
ctx.S.deviations=[{job_id:'failed',kind:'fail'}];
assert(!ctx.jobRepairHtml({...ctx.S.jobs[0], artifacts:['99_failure.jpg']}).includes('<repair>'));
assert(ctx.jobRepairHtml({...ctx.S.jobs[0], artifacts:['99_failure.jpg']}).includes('Открыть сценарий'));
assert.equal(ctx.jobRepairHtml({...ctx.S.jobs[0], artifacts:['99_failure.jpg','failure_hierarchy.xml','failure_size.json']}),'<repair>');
ctx.scenarioCreateOpen();
assert(elements.mBody.innerHTML.includes(strings['scen.create_record']));
assert(elements.mBody.innerHTML.includes(strings['scen.create_ai']));
assert(elements.mBody.innerHTML.includes("scenarioCreateChoose('record')"));
assert(elements.mBody.innerHTML.includes("scenarioCreateChoose('ai')"));
ctx.scenarioCreateChoose('record');
assert.deepEqual(calls.at(-1),['record',false]);
ctx.scenarioCreateChoose('ai');
assert.equal(calls.at(-1),'ai');
const n=calls.length; ctx.scenarioCreateChoose('bad'); assert.equal(calls.length,n);
"""
    result = subprocess.run([require_node(), "-e", script, str(JS)], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
