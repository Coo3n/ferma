"""Failure guidance stays beside its recovery, before saved evidence and diagnostics."""
from pathlib import Path
import subprocess
from _node import require_node


def test_failed_result_recovery_and_terminal_report():
    source = Path(__file__).resolve().parents[2] / 'frontend/js/jobs.js'
    script = r'''
const assert=require('assert'),vm=require('vm'),fs=require('fs');
const nodes={};
const ctx={document:{},S:{job:'aaaaaa',deviations:[{id:'dev-a',job_id:'aaaaaa',kind:'fail',shot:'99_failure.jpg',step_index:1}]},
 $:id=>nodes[id]??={innerHTML:'',style:{}},t:(k,p)=>k==='jobs.replay_step'?`Шаг ${p.n}: ${p.label}`:k,esc:v=>String(v??'').replace(/</g,'&lt;'),
 setHTML:(n,h)=>n.innerHTML=h,setText:(n,h)=>n.textContent=h,
 deviationRepairButton:()=>'<button class="sm accent" onclick="repair()">Repair</button>'};
ctx.window=ctx;vm.createContext(ctx);vm.runInContext(fs.readFileSync(process.argv[1],'utf8'),ctx);
const job={id:'aaaaaa',serial:'phone',scenario_name:'Demo',scenario_key:'demo',status:'failed',step_index:1,
 error_info:{kind:'not_found'},artifacts:['99_failure.jpg','failure_hierarchy.xml','failure_size.json'],
 timeline:[{i:0,status:'ok',label:'Open'},{i:1,status:'failed',label:'Continue',shot:'99_failure.jpg'}]};
const retry=ctx.rerunFailedButton('batch',[job,{status:'passed',serial:'other'}]);
assert(retry.includes('Повторить сценарий · 1 тел. со сбоем'),'repeat scope is visible in the action');
let html=ctx.jobVisualStepsHtml(job);
assert(html.includes('class="job-failure-card"'),'failed run has one focused failure card');
assert(html.includes('Шаг 2: Continue'),'card names the failed step');
assert.equal(html.split('src="/api/jobs/aaaaaa/artifacts/99_failure.jpg"').length,3,'saved frame appears once in card and once in timeline');
const repair=html.indexOf('onclick="repair()"'),evidence=html.indexOf('id="job-step-evidence-1"');
assert(repair>html.indexOf('class="jerr') && repair<evidence,'cause and recovery precede evidence');
assert(evidence<html.indexOf('id="jobComparison"'),'saved evidence precedes analysis');
assert.equal(html.split('id="job-step-evidence-1"').length,2,'selected evidence has one owner');
assert.equal(html.split('onclick="repair()"').length,2,'one recovery action');
ctx.repairRolloutStartForJob=()=>{};
html=ctx.jobVisualStepsHtml(job);
assert(html.includes('repairRolloutStartForJob(&#39;') || html.includes('repairRolloutStartForJob('),
  'single failed run enters checked repair memory');
assert(!html.includes('onclick="repair()"'),'one primary repair action, not duplicated manual repair');
delete ctx.repairRolloutStartForJob;
for(const kind of ['operation_uncertain','operation_unavailable']){
 html=ctx.jobVisualStepsHtml({...job,error_info:{kind,title:'Unknown',hint:'Reconcile'}});
 assert(!html.includes('repair()')&&!html.includes('id="jobReplay"'),'external uncertainty cannot offer screen repair');
 assert(html.includes('Reconcile'));
}
html=ctx.jobVisualStepsHtml({...job,artifacts:[],timeline:[{i:1,status:'failed',label:'Continue'}]});
assert(!html.includes('<img'),'missing evidence must never create imagery');
assert(!html.includes('job-failure-frame'),'missing frame does not create an empty panel');
assert(html.includes('job-failure-card without-evidence'),'failure retains its actionable card');
html=ctx.jobVisualStepsHtml({...job,artifacts:[],timeline:[{i:1,status:'failed',label:'Continue',shot:'missing.jpg'}]});
assert(!html.includes('src="/api/jobs/aaaaaa/artifacts/missing.jpg"'),'unlisted artifact must not create a broken image in the failure card');
assert(!html.includes('job-failure-frame'),'unlisted artifact cannot create an empty frame');
html=ctx.jobVisualStepsHtml({...job,artifacts:[],timeline:[{i:1,status:'failed',label:'Continue'}]});
assert(html.includes('editScenario')&&!html.includes('repair()'),'no tree offers the existing editor path');
assert(!html.includes('Снимок не сохранён'),'missing screens do not create repeated empty blocks');
assert(!html.includes('jobStepSelect(')&&!html.includes('job-step-chevron'),'empty steps are not actions');
assert(!/<details[^>]* open/.test(html),'empty saved evidence starts collapsed');
ctx.jobResumeButton=j=>j.resume?.enabled?'<button onclick="continueRun()">Продолжить</button>':'';
html=ctx.jobVisualStepsHtml({...job,resume:{enabled:true}});
assert(html.indexOf('continueRun()')<html.indexOf('repair()'),'continuation is the next action');
assert(html.indexOf('data-job-detail="diagnostics"')<html.indexOf('repair()'),'editing is available in a secondary disclosure');
assert(html.includes('99_failure.jpg'),'available screenshot stays present');
assert(html.indexOf('id="job-step-evidence-1"')<html.indexOf('data-job-detail="diagnostics"'),'real evidence stays outside the collapsed group');
assert.equal(html.split('data-job-detail="diagnostics"').length,2,'one managed disclosure owns all secondary diagnostics');
assert.equal(html.split('onclick="repair()"').length,2,'secondary action is not duplicated');
vm.runInContext("jobComparisonState={job:'aaaaaa',data:{state:'no_comparable',message:'No retained baseline'}}",ctx);
let diagnostic=ctx.jobComparisonHtml('aaaaaa');
assert.equal(diagnostic,'','absent comparison has no fake expandable menu');
vm.runInContext("jobComparisonState={job:'aaaaaa',error:true}",ctx);
diagnostic=ctx.jobComparisonHtml('aaaaaa');
assert(diagnostic.includes('role="alert"')&&diagnostic.includes('jobComparisonLoad'));
assert(!diagnostic.includes('<details'),'failed request is not an empty comparison');
const body={textContent:'',querySelector:()=>null};
const group={open:false,hidden:false,querySelector:()=>body};
ctx.jobDiagnosticsVisibility({closest:()=>group});assert(group.hidden,'empty asynchronous mounts cannot create an empty panel');
body.textContent='Network failed';ctx.jobDiagnosticsVisibility({closest:()=>group});assert(!group.hidden,'useful asynchronous content reveals panel');
nodes.jobComparison={innerHTML:'',closest:selector=>selector==='.job-failure-diagnostics'?group:null};
ctx.jobComparisonPaint('aaaaaa');assert(group.open,'async comparison errors reveal their parent immediately');
group.open=false;
nodes.jobReplay={innerHTML:'',closest:()=>group};
vm.runInContext("jobReplayState={job:'aaaaaa',error:'Network failed'}",ctx);
ctx.jobReplayPaint('aaaaaa');assert(group.open,'async replay errors reveal their parent immediately');


vm.runInContext("jobReplayState={job:'aaaaaa',data:{state:'absent',step:{index:1,label:'Continue'},checks:[{label:'secret-selector',matches:0}]}}",ctx);
html=ctx.jobReplayHtml('aaaaaa');
assert(html.indexOf('jobs.replay_absent')<html.indexOf('<details>'),'screen finding appears without another disclosure');
assert(html.indexOf('<details>')<html.indexOf('secret-selector'),'selector analysis starts collapsed');
assert(!/<details[^>]* open/.test(html));
ctx.jobStatusWord=s=>s;ctx.api=async()=>job;ctx.syncJobLive=()=>{};ctx.paintJobSteps=()=>{};ctx.jobReplaySync=()=>{};ctx.jobComparisonSync=()=>{};
(async()=>{
 for(const status of ['passed','failed','cancelled','running']){
  ctx.api=async()=>({...job,status});await ctx.refreshJobLog();
  const terminal=status!=='running';
  assert.equal(nodes.jobSummary.innerHTML.includes('/report.html"'),terminal,'report belongs beside terminal outcome');
  assert(!nodes.jobArts.innerHTML.includes('/report.html'),'footer cannot duplicate report or its download');
  assert(!ctx.reportLinks({...job,status}).includes('download=1'),'one report entry point');
  assert.equal(nodes.jobRepair.innerHTML,'','old external recovery slot stays empty');
  assert.equal(nodes.jobSummary.innerHTML.includes('jobs.proof_steps_only'),terminal,'only terminal runs explain missing proof');
  assert(!nodes.jobSummary.innerHTML.includes('Ожидаемый текст найден'),'legacy status cannot imply screen proof');
 }
})().catch(e=>{console.error(e);process.exitCode=1;});
'''
    result = subprocess.run([require_node(), '-e', script, str(source)], capture_output=True, text=True)
    assert result.returncode == 0, result.stdout + result.stderr
