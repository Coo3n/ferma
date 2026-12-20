"""Loop headers count exit checks. Animate only newly selected saved frames."""
import subprocess
from pathlib import Path
from _node import require_node


def test_visit_counts_and_user_only_motion():
    script = r"""
const assert = require('node:assert/strict'), vm = require('node:vm');
let reduced=false,hasImage=true;
const animations=[];
const panel={querySelector:s=>hasImage&&s==='.job-step-image img'?{}:null,
             animate:(frames,options)=>animations.push(options.duration)};
const box={querySelector:s=>s.startsWith('#job-step-evidence-')?panel:null};
const ctx={S:{job:'run'},document:{},$:id=>id==='jobSteps'?box:null,
 t:key=>key,esc:String,matchMedia:query=>({matches:!reduced&&query.includes('no-preference')})};
ctx.window=ctx;
vm.createContext(ctx);
vm.runInContext(require('node:fs').readFileSync(process.argv[1],'utf8'),ctx);
const job={id:'run',status:'passed',step_index:1,timeline:[
 {i:0,status:'ok',label:'Повтор: 2 раз',n:3,secs:0,shot:'step_01.jpg'},
 {i:1,status:'ok',label:'Свайп',n:2,secs:1.9,shot:'step_02.jpg'}
]};
for(const header of ['Повтор: 2 раз','Повтор: 1.5 мин','Пока не найдёшь: Поиск','Пока не найдёшь','Повтор: 2 раз — Тест']){
 job.timeline[0].label=header;
 const html=ctx.jobVisualStepsHtml(job);
 assert(!html.includes('Проходов: 3')&&!html.includes('>0 с<'));
 assert(html.includes('Проходов: 2')&&html.includes('1.9 с'));
}
assert(ctx.jobLoopHeader({kind:'while',label:'Поиск'}));
assert(!ctx.jobLoopHeader({label:'Ввод текста: Повтор: 2 раз'}));
assert(!ctx.jobLoopHeader({kind:'type',label:'Повтор: 2 раз'}));
job.timeline[1].n=3;
assert.equal(ctx.jobVisualStepsHtml(job).split('Проходов: 3').length,2,'keep actual visits on the body');
ctx.paintJobSteps=j=>ctx.jobVisualStepsHtml(j);
ctx.paintJobSteps(job);
assert.equal(animations.length,0);
ctx.jobStepSelect('run',0,1);
assert.deepEqual(animations,[140]);
ctx.paintJobSteps(job);
ctx.jobStepSelect('run',0,1);
ctx.jobStepSelect('stale',1);
assert.equal(animations.length,1);
reduced=true;ctx.jobStepSelect('run',1,1);
assert.equal(animations.length,1);
reduced=false;ctx.jobStepSelect('run',0,0);
assert.equal(animations.length,1,'keyboard selection stays immediate');
hasImage=false;ctx.jobStepSelect('run',1,1);ctx.jobStepSelect('run',0,1);
assert.equal(animations.length,1);
"""
    path = Path(__file__).resolve().parents[2] / "frontend/js/jobs.js"
    subprocess.run([require_node(), "-e", script, str(path)], check=True)
