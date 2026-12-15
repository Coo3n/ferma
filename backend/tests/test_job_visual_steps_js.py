"""Run steps preserve recorded evidence, truthful status and operator selection."""
from pathlib import Path
import subprocess

from _node import require_node


def test_visual_steps_and_contextual_stop():
    source = Path(__file__).resolve().parents[2] / 'frontend/js/jobs.js'
    script = r'''
const assert=require('assert'),vm=require('vm'),fs=require('fs');
const nodes={jobSteps:{innerHTML:''},jobArts:{innerHTML:'',style:{}}};
const ctx={window:{},document:{},S:{job:'run'},$:(id)=>nodes[id],
 t:(key)=>key,esc:v=>String(v??'').replace(/</g,'&lt;').replace(/"/g,'&quot;'),
 setHTML:(n,h)=>n.innerHTML=h,jobLabelWords:s=>s};
ctx.window=ctx;vm.createContext(ctx);vm.runInContext(fs.readFileSync(process.argv[1],'utf8'),ctx);
const job={id:'run',status:'running',step_index:1,step_total:3,timeline:[
 {i:0,status:'ok',label:'Открыть приложение',shot:'step_0.jpg',secs:1},
 {i:1,status:'ok',label:'Нажать <Продолжить>',open:1}],artifacts:['step_0.jpg']};
for(const status of ['queued','held','running','cancelled']) {
 const empty={id:'empty',status,step_total:3,step_index:0,timeline:[]};
 assert.equal(ctx.jobVisualStepsHtml(empty),'','step totals do not invent activity');
}
const failure=ctx.jobVisualStepsHtml({id:'failed',status:'failed',step_total:3,timeline:[],error_info:{title:'Device disconnected'}});
assert(failure.includes('Device disconnected'),'failure remains visible before first step');
assert(!failure.includes('job-steps-heading'),'no fabricated empty timeline');
ctx.S.jobs=[{id:'one',status:'held',batch:'a'},{id:'two',status:'held',batch:'b'},job];
ctx.S.runBatch='a';
assert.deepEqual(ctx.jobWaitingInView().map(j=>j.id),['one']);
ctx.S.runBatch='';
assert.equal(ctx.jobWaitingInView().length,2);
let html=ctx.jobVisualStepsHtml(job);
assert(html.includes('Выполнено 1 из 3'));
assert(ctx.jobVisualStepsHtml({...job,status:'passed',step_total:2}).includes('Выполнено 2 из 2'));
assert(ctx.jobVisualStepsHtml({...job,status:'passed',timeline:[...job.timeline,{i:2,status:'skipped'}]}).includes('Выполнено 2 из 3'));
assert(html.includes('Нажать &lt;Продолжить>'));
assert(html.includes('Выполняется'),'open timeline entry must not claim completion');
assert(html.includes('step_0.jpg'),'actual recorded shot is visible');
assert(!html.includes('step_1.jpg'),'missing screen must not be invented');
assert(!html.includes('Снимок не сохранён'));
assert(!/data-job-step="1"/.test(html),'a step with no useful evidence is not a control');
assert(html.includes('class="job-step-static"'),'empty step stays a plain timeline row');
ctx.jobStepSelect('run',1);
assert(!/data-job-step="1"/.test(ctx.jobVisualStepsHtml(job)),'programmatic selection of empty step does nothing');
for(const resume of [{enabled:true,attempt_id:'attempt'}, {enabled:true,outcome:{coverage:'suffix'}}]) {
 const continued=ctx.jobVisualStepsHtml({...job,status:'passed',step_total:5,resume});
 assert(continued.includes('Шагов в продолжении · 2'));
 assert(!continued.includes('Выполнено 2 из 5'));
 assert(!continued.includes('из 5 шагов начато'));
 assert(continued.includes('class="job-step-number">2.</span>'),'original step indices are preserved');
}

ctx.jobStepSelect('run',0);
html=ctx.jobVisualStepsHtml({...job,step_index:2,timeline:[...job.timeline,{i:2,status:'ok',label:'Проверить',open:2}]});
assert(/data-job-step="0"[^>]*aria-pressed="true"/.test(html),'poll keeps manually selected evidence');
ctx.jobStepSelect('other',1);
assert(/data-job-step="0"[^>]*aria-pressed="true"/.test(ctx.jobVisualStepsHtml(job)),'stale click cannot select another run');
const cancelled=ctx.jobVisualStepsHtml({id:'cancelled',status:'cancelled',step_index:0,timeline:[{i:0,status:'ok',label:'Ожидать'}]});
assert(cancelled.includes('Прерван'),'interrupted step must not show completed');
ctx.S.job='run';assert.equal(ctx.jobCardAction(job),'','selected run owns stop in detail heading');
assert(ctx.jobCardAction({...job,id:'other'}).includes('cancelJob'));
ctx.renderArtifacts(job);assert(!nodes.jobArts.innerHTML.includes('cancelJob'),'files footer must not duplicate stop');
'''
    result = subprocess.run([require_node(), '-e', script, str(source)], capture_output=True, text=True)
    assert result.returncode == 0, result.stdout + result.stderr


def test_failed_log_node_survives_step_refresh_and_returns_for_other_statuses():
    source = Path(__file__).resolve().parents[2] / 'frontend/js/jobs.js'
    script = r'''
const assert=require('assert'),vm=require('vm'),fs=require('fs');
const log={hidden:false,open:true,scrollTop:90,textContent:'saved log',parentNode:null};
const outside={};
let body;
const box={innerHTML:'',contains:n=>n===log&&log.parentNode===body,
 after:n=>{n.parentNode=outside;},querySelectorAll:()=>[],
 querySelector:s=>s==='.job-failure-diagnostics-body'?body:null};
const c={document:{},S:{job:'aaaaaa'},$:id=>id==='jobSteps'?box:id==='jobLogDetails'?log:null,
 t:k=>k,esc:String,setHTML:(n,h)=>{assert.notStrictEqual(log.parentNode,body,'log must leave before replacing HTML');n.innerHTML=h;body={appendChild:n=>{n.parentNode=body;}};}};
c.window=c;vm.createContext(c);vm.runInContext(fs.readFileSync(process.argv[1],'utf8'),c);
// Isolate DOM ownership from report rendering: re-rendering cannot clone the log.
c.jobVisualStepsHtml=()=>'<details></details>';
c.paintJobSteps({id:'aaaaaa',status:'failed',timeline:[]});
assert.equal(log.parentNode,body,'failed run log belongs to the single diagnostic disclosure');
c.paintJobSteps({id:'aaaaaa',status:'failed',timeline:[]});
assert.equal(log.parentNode,body);assert.equal(log.open,true);assert.equal(log.scrollTop,90);assert.equal(log.textContent,'saved log');
c.paintJobSteps({id:'aaaaaa',status:'passed',timeline:[]});
assert.equal(log.parentNode,outside,'terminal nonfailure log remains reachable outside failure diagnostics');
c.paintJobSteps({id:'aaaaaa',status:'failed',timeline:[]});
c.jobLogPark();assert.equal(log.parentNode,outside,'reset can clear steps without destroying the permanent log');
'''
    result = subprocess.run([require_node(), '-e', script, str(source)], capture_output=True, text=True)
    assert result.returncode == 0, result.stdout + result.stderr
