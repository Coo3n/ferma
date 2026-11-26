"""Trial report outcomes and failed-request recovery on the same button."""
import subprocess
from pathlib import Path

import pytest
from _node import require_node

ROOT = Path(__file__).resolve().parents[2]


@pytest.mark.parametrize('action', ['release', 'cancel'])
def test_trial_report_error_then_in_place_retry(action):
    script = r"""
const fs=require('fs'),vm=require('vm'),assert=require('assert');
const root=process.argv[1],action=process.argv[2];
const strings=JSON.parse(fs.readFileSync(root+'/frontend/strings/ru.json','utf8'));
const notices=[],requests=[];let polls=0,fail=true;
const trial={state:'failed',job:'trial-job',rest:3,started:0,device_name:'Телефон 4',job_status:'failed'};
const ctx={console,window:{},S:{},esc:String,
 t:(key,values)=>{let out=strings[key]||key;for(const [k,v] of Object.entries(values||{}))out=out.replaceAll('{'+k+'}',v);return out;},
 toast:(message,tone)=>notices.push({message,tone}),pollJobs:()=>polls++,
 post:async url=>{requests.push(url);if(fail)throw Error('offline');trial.state=action==='release'?'forced':'dropped';trial.started=action==='release'?3:0;return {trial};}};
ctx.window=ctx;vm.createContext(ctx);
vm.runInContext(fs.readFileSync(root+'/frontend/js/rundialog.js','utf8'),ctx);
(async()=>{
 const jobs=[{id:'trial-job',batch:'trial-batch',status:'failed',trial}];
 const before=ctx.rdTrialBarHtml(jobs);
 assert(before.includes('rdTrialRelease'));assert(before.includes('rdTrialDrop'));
 assert(!before.includes('run.vse_ravno_zapustit'),'translations must be loaded');
 const button={disabled:false};
 await ctx.rdTrialAct('trial-batch',button,action);
 assert.equal(trial.state,'failed');assert.equal(notices.at(-1).tone,'bad');assert.equal(polls,1);
 assert.equal(button.disabled,false,'failed request must allow retry without reload');
 fail=false;
 await ctx.rdTrialAct('trial-batch',button,action);
 assert.equal(requests.length,2);assert(requests.every(u=>u==='/api/run/trial/trial-batch/'+action));
 assert.equal(polls,2);
 const after=ctx.rdTrialBarHtml(jobs);
 assert(!after.includes('rdTrialRelease'));assert(!after.includes('rdTrialDrop'));
 assert(after.includes(action==='release'?'запущено на остальных 3':'остальные 3 не запускали'));
 assert.equal(notices.at(-1).message,action==='release'?'запущено на остальных 3':'остальные 3 не запускали');
 let finish,sent=0;
 ctx.post=()=>{sent++;return new Promise(resolve=>finish=resolve)};
 const sibling={disabled:false},busyButton={disabled:false,closest:()=>({querySelectorAll:()=>[busyButton,sibling]})};
 const pending=ctx.rdTrialAct('pending-batch',busyButton,'release');
 assert(busyButton.disabled&&sibling.disabled,'both conflicting decisions are locked');
 await ctx.rdTrialAct('pending-batch',sibling,'cancel');
 assert.equal(sent,1,'opposite action cannot race while batch is pending');
 finish({trial});await pending;
 assert(!busyButton.disabled&&!sibling.disabled);
})().catch(e=>{console.error(e);process.exitCode=1});
"""
    result = subprocess.run([require_node(), '-e', script, str(ROOT), action], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
