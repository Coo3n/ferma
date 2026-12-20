"""Журнал показывает статусы и фильтрует без изменения группы запуска."""
import subprocess
from pathlib import Path

from _node import require_node


def test_overview_status_toggles_preserve_query_and_batch_totals():
    script = r"""
const assert = require('node:assert/strict'), vm = require('node:vm');
const nodes = {jobStatusFilter:{value:''}, jobList:{scrollTop:400},jobBatch:{}};
let focused;
const ui = {window:{},document:{querySelector:selector=>({focus:()=>focused=selector})},
    S:{runBatch:'b'},$:id=>nodes[id],t:key=>key,jobStatusWord:s=>s,esc:String,
    setHTML:(node,html)=>node.innerHTML=html};
vm.createContext(ui);
vm.runInContext(require('node:fs').readFileSync(process.argv[1],'utf8'), ui);
const jobs = ['running','queued','held','failed','parked','cancelling','cancelled','passed'].map((status,i)=>({
    id:'job'+i,batch:'b',serial:'phone'+i,status,scenario_name:'Ёлка',scenario_key:'tree'
}));
ui.S.jobs=jobs;
ui.rerunFailedButton=()=>'';ui.renderJobs=()=>{};
ui.renderBatchBar(jobs);
const header=nodes.jobBatch.innerHTML;
assert.match(header,/<b>2<\/b> в работе/);
assert.match(header,/jobs.batch_waiting · <b>1<\/b>/);
assert.match(header,/jobs.batch_stopping · <b>1<\/b>/);
assert.match(header,/jobs.batch_cancelled · <b>1<\/b>/);
const html=ui.jobOverviewHtml(jobs);
assert.doesNotMatch(html,/jobs.rest_count/);
assert.equal((html.match(/class="job-status-hit"/g)||[]).length,8);
assert(!ui.jobOverviewHtml([jobs[0]]).includes('job-status-hit'),'no redundant action');
ui.setJobFilter('query','елка');
assert.equal(ui.filteredJobs(jobs,true).length,8);
ui.jobOverviewFilter('queued');
assert.equal(nodes.jobStatusFilter.value,'queued');
assert.equal(nodes.jobList.scrollTop,0);
assert.deepEqual(Array.from(ui.filteredJobs(jobs,true),j=>j.id),['job1']);
assert.equal(ui.filteredJobs(jobs).length,8,'batch totals preserved');
assert.match(focused,/queued/);
assert.match(ui.jobOverviewHtml(ui.filteredJobs(jobs,true)),/aria-pressed="true"/);
ui.jobOverviewFilter('queued');
assert.equal(nodes.jobStatusFilter.value,'');
assert.equal(vm.runInContext('JOB_FILTER.query',ui),'елка');
ui.setJobFilter('query','phone0');
vm.runInContext('JOB_FILTER.direct=false',ui);
assert(!ui.jobOverviewHtml(ui.filteredJobs(jobs)).includes('job-status-hit'),
    'whole-batch totals must not link to filtered-out devices');
assert(ui.jobMatches({...jobs[7],finished_at:10,expected_outcome:{scope:'screen',state:'confirmed'}},
    ui.jobSearchTerms('экран подтвержден'),''));
"""
    path = Path(__file__).resolve().parents[2] / "frontend/js/jobs.js"
    subprocess.run([require_node(), "-e", script, str(path)], check=True)
