"""Client-side navigation and selection, without sending commands to phones."""
import subprocess
from pathlib import Path

from _node import require_node

JS = Path(__file__).resolve().parents[2] / "frontend" / "js"


def run_check(file, script):
    setup = r"""
const assert = require('node:assert/strict'), vm = require('node:vm');
const nodes = {};
const ui = {window:{}, document:{}, S:{}, $:id=>nodes[id], t:key=>key, jobStatusWord:s=>s,
    esc:value=>String(value).replaceAll('<','&lt;').replaceAll('"','&quot;')};
vm.createContext(ui);
vm.runInContext(require('node:fs').readFileSync(process.argv[1],'utf8'), ui);
"""
    result = subprocess.run([require_node(), "-e", setup + script, str(JS / file)],
                            capture_output=True, text=True)
    assert result.returncode == 0, result.stderr


def test_overview_keeps_whole_batches_and_opens_only_relevant_reports():
    run_check("jobs.js", r"""
const jobs = [
  {id:'one',scenario_name:'<test>',status:'failed',batch:'a'},
  {id:'two',scenario_name:'Other',status:'passed',batch:'a'},
  {id:'three',scenario_name:'Review',status:'held'},
  {id:'four',scenario_name:'Other',status:'cancelled'}
];
const html=ui.jobOverviewHtml(jobs);
assert.ok(html.indexOf('data-id="three"') < html.indexOf('data-id="one"'));
assert.ok(!html.includes('<test>') && html.includes('&lt;test>'));
assert.equal((html.match(/data-id=/g)||[]).length,2);
assert.equal((html.match(/<dd>1<\/dd>/g)||[]).length,4);
vm.runInContext("JOB_FILTER.status='failed'",ui);
const filtered=ui.jobOverviewHtml(ui.filteredJobs(jobs));
assert.ok(filtered.includes('<strong>2</strong>'));
assert.ok(!filtered.includes('data-id="three"'));
assert.equal(ui.jobOverviewHtml([]),'');
""")


def test_schedule_presets_replace_previous_selection_and_allow_manual_edits():
    run_check("schedule.js", r"""
const days = Array.from({length:7},(_,i)=>({dataset:{day:String(i)},
  classList:{toggle:(k,on)=>days[i].on=on,contains:()=>days[i].on},
  setAttribute:(name,value)=>days[i].pressed=String(value)}));
nodes.schDays={querySelectorAll:()=>days};
const selected=()=>days.filter(day=>day.on).map(day=>Number(day.dataset.day));
for(const [i,expected] of [[1,[0,1,2,3,4]],[2,[5,6]],[0,[0,1,2,3,4,5,6]]]) {
  ui.schPreset({dataset:{preset:String(i)}});
  assert.deepEqual(selected(),expected);
  assert.ok(days.every(day=>String(day.on)===day.pressed));
}
ui.schDay(days[2]);
assert.deepEqual(selected(),[0,1,3,4,5,6]);
""")



def test_saved_text_preserves_paragraphs_and_keeps_account_fields_private():
    run_check("scenarios.js", r"""
const raw='one\n\ntwo 😅';
ui.recLabel=s=>s.args.account ? 'Login' : 'Enter '+s.args.value;
const step={kind:'type',param:'body',args:{value:raw},stage:{id:'a',title:'<Stage>'}};
const html=ui.scStepText(step,null,{body:{default:'<Tag> '+raw}});
assert.ok(html.includes('&lt;Tag> '+raw) && html.includes('&lt;Stage>'));
assert.ok(!ui.scStepText(step,step,{}).includes('sc-stage-name'));
const account=ui.scStepText({...step,args:{...step.args,account:'tg'}},null,{});
assert.ok(!account.includes(raw) && !account.includes('scCopyText'));
let copied='';
ui.navigator={clipboard:{writeText:async text=>{copied=text;}}};
ui.toast=()=>{};
ui.scCopyText({previousElementSibling:{textContent:raw}}).then(()=>assert.equal(copied,raw));
""")
