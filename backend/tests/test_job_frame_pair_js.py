"""A before/after pair must be backed by two contiguous saved observations."""
import subprocess
from pathlib import Path
from _node import require_node


def test_only_consecutive_successful_frames_of_one_job_can_form_a_pair():
    script = r"""
const assert=require('node:assert/strict'), vm=require('node:vm');
const ctx={document:{},window:{},t:(k,p)=>k+':'+(p.n??p.label),esc:String};
vm.createContext(ctx);
vm.runInContext(require('node:fs').readFileSync(process.argv[1],'utf8'),ctx);
const make=()=>({
 id:'run',status:'passed',step_shots:true,artifacts:['step_01.jpg','step_02.jpg','step_03.jpg'],
 timeline:['Нажать «Поиск»','Ввод текста: термос','Свайп'].map((label,i)=>({
    i,uid:'u'+i,label,t0:100+i,secs:0.91,shot:'step_0'+(i+1)+'.jpg',status:'ok'
 }))
});
const job=make(), render=(j,i)=>ctx.jobStepEvidenceHtml(j,j.timeline[i],j.timeline[i].label);
for(const i of [1,2]){
 const html=render(job,i);
 assert(html.includes('job-step-pair'));
 assert(html.includes('jobs.before_step:'+(i+1)));
 assert(html.includes('jobs.after_step:'+i));
 assert(html.includes('jobs.after_step:'+(i+1)));
 assert.equal((html.match(/<img /g)||[]).length,2);
 assert.equal((html.match(/src="\/api\/jobs\/run\/artifacts\//g)||[]).length,2);
}
assert(!render(job,0).includes('job-step-pair'));
for(const edit of [
 j=>j.status='running',j=>j.status='failed',j=>j.step_shots=false,j=>j.resume={enabled:true},
 j=>j.artifacts.shift(),j=>j.timeline[0].status='skipped',j=>j.timeline[1].status='retried',
 j=>j.timeline[0].n=2,j=>j.timeline[1].n=2,j=>j.timeline[0].private_screen=true,
 j=>j.timeline[0].degraded=true,j=>j.timeline[0].expected='expected.jpg',
 j=>j.timeline[0].i=5,j=>j.timeline[0].label='Если на экране: Каталог',
 j=>j.timeline[0].label='Повтор: 2 раз',j=>j.timeline[0].open=101,
 j=>j.timeline[2].i=1,j=>j.timeline[2].shot='step_01.jpg',j=>j.timeline[0].uid='u1',
 j=>delete j.timeline[0].t0,j=>j.timeline[1].t0+=15,j=>j.timeline[1].t0-=1,
 j=>j.operator_actions=[{decision:'retry'}]
]) {
 const j=make();edit(j);
 assert(!render(j,1).includes('job-step-pair'),String(edit));
}
const branch=make();branch.timeline[0].label='Если на экране: Поиск';
assert(!render(branch,2).includes('job-step-pair'));
"""
    path = Path(__file__).resolve().parents[2] / "frontend/js/jobs.js"
    subprocess.run([require_node(), "-e", script, str(path)], check=True)
