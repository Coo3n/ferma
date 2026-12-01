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
let html=ctx.jobVisualStepsHtml(job);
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
 assert(continued.includes('В этом продолжении: 2 шагов'));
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
