import subprocess
from pathlib import Path
from _node import require_node

JS = Path(__file__).resolve().parents[2] / 'frontend/js/scenario-comparison.js'
SCRIPT = r'''
const fs = require('fs'), vm = require('vm'), assert = require('assert');
let response;
const requests = [];
const dialog = {open:true, innerHTML:'', querySelector:()=>({focus(){}}), close(){this.open=false;}};
const ctx = {
  esc: x => String(x).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;'),
  aiStepLabel: step => { if (step.kind === 'old_branch') throw Error('old shape'); return step.args?.text || step.kind; },
  aiWhen: () => 'today',
  document: {getElementById: () => dialog},
  api: (...args) => { requests.push(args); return new Promise(resolve => {response=resolve;}); }
};
vm.createContext(ctx);
vm.runInContext(fs.readFileSync(process.argv[1], 'utf8') + ';this.state=SCENARIO_COMPARE;',ctx);
const result = {scope:'ai_saved_steps',counts:{added:1,removed:0,changed:0,unchanged:0},changes:[
  {kind:'added',before:null,after:{kind:'type',args:{text:'<img src=x onerror=alert(1)>'}},before_index:null,after_index:0,fields:[]} ]};
const html = ctx.scenarioComparisonResult(result);
assert(!html.includes('<img'));
assert(html.includes('&lt;img'));
assert(html.includes('Добавлен'));
assert(ctx.scenarioComparisonLabel({kind:'old_branch'}).includes('old_branch'));
assert(ctx.scenarioComparisonValue(null,false).includes('отсутствует'));
const changed = {counts:{added:0,removed:0,changed:1,unchanged:0}, changes:[{
  kind:'changed', before_index:0, after_index:0, before:{kind:'sleep',args:{seconds:3}},after:{kind:'sleep',args:{seconds:1}},
  fields:[
    {path:['<empty>'],before_present:false,after_present:true,before:null,after:[]},
    {path:['args','seconds'],before_present:true,after_present:true,before:3,after:1},
    {path:['enabled'],before_present:false,after_present:true,before:null,after:false},
    {path:['limit'],before_present:false,after_present:true,before:null,after:0},
    {path:['note'],before_present:false,after_present:true,before:null,after:''},
    {path:['text'],before_present:true,after_present:true,before:'<script>',after:'value'}
  ]}]};
const grouped = ctx.scenarioComparisonResult(changed);
assert(grouped.includes('<details class="scmp-empty-fields"><summary>Изменения пустых полей · 2</summary>'));
assert(grouped.indexOf('Секунды') < grouped.indexOf('Изменения пустых полей'));
assert(grouped.indexOf('enabled') < grouped.indexOf('Изменения пустых полей'),'false remains visible');
assert(grouped.indexOf('limit') < grouped.indexOf('Изменения пустых полей'),'zero remains visible');
assert(grouped.includes('&lt;empty&gt;') && grouped.includes('&lt;script&gt;'));
assert(!grouped.includes('<script>'));
assert(html.indexOf('<details>') < html.indexOf('<pre>'),'added JSON starts collapsed');
for (const [n,text] of [[1,'1 шаг'],[2,'2 шага'],[5,'5 шагов'],[11,'11 шагов'],[21,'21 шаг'],[22,'22 шага']])
  assert.strictEqual(ctx.scenarioComparisonStepCount(n),text);
Object.assign(ctx.state,{key:'raw_key',name:'<Название>',listed:true,versions:[{version:'v1',label:'name',steps_count:1}]});
ctx.scenarioComparisonPaint();
assert(dialog.innerHTML.includes('Сценарий: &lt;Название&gt;'));
assert(dialog.innerHTML.includes('<details class="scmp-scope"><summary>Что сравнивается</summary>'));
assert(!dialog.innerHTML.includes('1 шагов'));
async function main() {
  Object.assign(ctx.state, {key:'demo', before:'111111111111', after:'222222222222',listed:true});
  const pending = ctx.scenarioComparisonRun();
  assert.strictEqual(requests.length,1);
  assert.strictEqual(requests[0].length,1,'GET only; no mutation options');
  ctx.state.seq++; ctx.state.after='333333333333';
  response(result); await pending;
  assert.strictEqual(ctx.state.result,null,'late response discarded');
  ctx.state.busy=false;
  const second = ctx.scenarioComparisonRun();
  ctx.scenarioComparisonClose(); response(result); await second;
  assert.strictEqual(ctx.state.result,null,'closed dialog discards response');
  assert.strictEqual(dialog.open,false);
}
main().catch(error => { console.error(error); process.exitCode=1; });
'''


def test_comparison_escaping_and_late_response():
    res = subprocess.run([require_node(), '-e', SCRIPT, str(JS)], capture_output=True, text=True)
    assert res.returncode == 0, res.stderr
