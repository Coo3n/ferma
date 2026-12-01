import subprocess
from pathlib import Path

JS = Path(__file__).resolve().parents[2] / 'frontend/js'


def test_rendered_decisions_and_old_deviations_keep_wait_identity():
    script = r"""
const assert=require('assert'),vm=require('vm'),fs=require('fs');
const sent=[],toasts=[];
const ctx={S:{jobs:[{id:'j',status:'held',held_at:2}],deviations:[],view:'deviations'},
 esc:x=>String(x??''),t:x=>x,recIcon:()=>'',window:null,
 document:{querySelectorAll:()=>[]},post:async(path,body)=>{sent.push(body);return {ok:true}},
 pollJobs:()=>{},pollDeviations:()=>{},toast:x=>toasts.push(x)};
ctx.window=ctx;vm.createContext(ctx);
for(const name of ['jobs','deviations','repair'])vm.runInContext(fs.readFileSync(process.argv[1]+'/'+name+'.js','utf8'),ctx);
ctx.pollJobs=()=>{};ctx.pollDeviations=()=>{};
(async()=>{
 const html=ctx.heldChoiceHtml(ctx.S.jobs[0]);
 const action=html.match(/onclick="([^"]*decideJob[^\"]*)"/)[1];
 ctx.S.jobs[0].held_at=3;
 await vm.runInContext(action,ctx);
 assert.equal(sent[0].held_at,2,'rendered old choice must retain old wait');
 assert.equal(ctx.stillHeld({job_id:'j',held_at:2}),false,'old hold card cannot act on newer wait');
 assert.equal(ctx.stillHeld({job_id:'j',held_at:3}),true);
 ctx.post=async()=>{throw new Error('задача больше не ждёт решения')};
 assert.equal(await ctx.decideJob('j','retry',3),false,'failed resume must not report success');
 ctx.post=async(path,body)=>{sent.push(body);return {ok:true}};
 assert.equal(await ctx.decideJob('j','retry',3),true);
 assert.equal(sent.at(-1).held_at,3,'request must recover after failure');
})().catch(e=>{console.error(e);process.exitCode=1});
"""
    result = subprocess.run(['node', '-e', script, str(JS)], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
