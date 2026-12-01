"""Real action rendering and ordinary-run handoff, without implicit execution."""
from pathlib import Path
import subprocess
from _node import require_node


def test_rollout_actions_update_current_panel_and_closed_dialog_stays_closed():
    source = Path(__file__).resolve().parents[2] / 'frontend/js/repair-rollout.js'
    script = r'''
const assert=require('assert'),vm=require('vm'),fs=require('fs');
let panel=null,shown=true,requests=[],pending,launches=[];
const body={};Object.defineProperty(body,'innerHTML',{set(value){this.html=value;panel={};},get(){return this.html;}});
const nodes={mBody:body,mTitle:{},mActs:{},modal:{classList:{contains:()=>shown}}};
const c={id:'abc',scenario_name:'Demo',step_index:0,state:'candidate',representative:'aaaaaa',
 trial:{state:'unverified'},cases:[{job_id:'aaaaaa',serial:'phone',name:'Phone',state:'unknown',reason:'fresh needed'}]};
const ctx={window:{},console,Set,JSON,encodeURIComponent,
 $:id=>id==='rroPanel'?panel:nodes[id],esc:x=>String(x||''),t:k=>k,store:{get:()=>'',set:()=>{}},
 modalSheet:()=>{},openModal:()=>{shown=true},toast:()=>{},loadScenarios:async()=>{},openRunDialog:o=>launches.push(o),
 api:async(url,options)=>{requests.push({url,options});return new Promise(resolve=>pending=resolve)}};
ctx.window=ctx;vm.createContext(ctx);vm.runInContext(fs.readFileSync(process.argv[1],'utf8'),ctx);
ctx.fixture=c;vm.runInContext('RRO.data=fixture;repairRolloutPaint()',ctx);
(async()=>{
 const action=ctx.repairRolloutAction('probe',{job_id:'aaaaaa'});
 assert.equal(JSON.parse(requests[0].options.body).job_id,'aaaaaa');
 const next=JSON.parse(JSON.stringify(c));next.cases[0].state='compatible';next.cases[0].reason='Fresh target';
 pending(next);await action;
 assert(body.innerHTML.includes('Совместим на момент проверки'),'completed probe must repaint the current panel');
 assert.equal(vm.runInContext('RRO.busy',ctx),false);
 await ctx.repairRolloutApply();assert.equal(requests.length,1,'locator match alone cannot apply');
 const stage=ctx.repairRolloutAction('stage');shown=false;panel=null;
 pending({...next,state:'staged',copy:{key:'repair_copy'}});await stage;
 assert.equal(shown,false,'late stage must not reopen closed modal');
 vm.runInContext('repairRolloutPaint()',ctx);
 const launch=ctx.repairRolloutLaunch(false);shown=false;panel=null;
 pending({scenario:'repair_copy',serials:['phone'],params:{}});await launch;
 assert.equal(launches.length,0,'closing before preflight handoff cancels navigation');
 assert(requests.every(r=>!r.url.startsWith('/api/run')),'rollout never submits jobs');
})().catch(e=>{console.error(e);process.exitCode=1});
'''
    result = subprocess.run([require_node(), '-e', script, str(source)], capture_output=True, text=True)
    assert result.returncode == 0, result.stdout + result.stderr
