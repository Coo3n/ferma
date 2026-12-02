"""AI uses its own fetch wrapper; successful trials must reach journey metrics."""
import subprocess
from pathlib import Path
from _node import require_node

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = r'''
const fs=require('fs'),vm=require('vm'),assert=require('assert');
const sent=[];let response={ok:true,status:200,body:{job_id:'trial1'}},failNetwork=false;
const ctx={console,URLSearchParams,crypto:require('crypto').webcrypto,performance:require('perf_hooks').performance,
 location:{search:'?measure=candidate&case=screen-result'},
 document:{createElement:()=>({style:{}}),body:{append(){}},addEventListener(){}},
 addEventListener(){},setInterval:()=>1,clearInterval(){},t:k=>k,
 api:async(path,options)=>{sent.push({path,body:options?JSON.parse(options.body):null});return {id:'journey1'}},
 fetch:async()=>{if(failNetwork)throw Error('offline');return {...response,json:async()=>response.body}}};
ctx.window=ctx;vm.createContext(ctx);
vm.runInContext(fs.readFileSync(process.argv[1]+'/frontend/js/journey.js','utf8'),ctx);
vm.runInContext(fs.readFileSync(process.argv[1]+'/frontend/js/ai-wizard.js','utf8'),ctx);
const flush=()=>new Promise(resolve=>setImmediate(resolve));
(async()=>{
 await flush();
 const result=await ctx.aiCall('POST','/run',{scenario_key:'saved'});await flush();
 assert.equal(result.job_id,'trial1');
 let submissions=sent.filter(r=>r.body?.kind==='submitted');
 assert.equal(submissions.length,1,'AI trial was absent from journey');
 assert.equal(submissions[0].body.job_id,'trial1');
 assert.equal(submissions[0].path,'/api/journey/journey1/events');
 // Non-run responses and rejected/network-lost requests are not accepted jobs.
 await ctx.aiCall('GET','/runs?scenario=saved');
 response={ok:false,status:409,body:{job_id:'not-accepted',detail:'rejected'}};
 await assert.rejects(ctx.aiCall('POST','/run',{}));
 failNetwork=true;await assert.rejects(ctx.aiCall('POST','/run',{}));await flush();
 assert.equal(sent.filter(r=>r.body?.kind==='submitted').length,1);
 // A lost original POST response can be recovered through a GET receipt.
 ctx.journeyObserveResponse('/api/run/commands/receipt-1',
   {ok:true,command_id:'receipt-1',batch:'batch-1',jobs:[{id:'recovered1',batch:'batch-1'}]});
 await flush();
 assert.equal(sent.filter(r=>r.body?.kind==='submitted'&&r.body.job_id==='recovered1').length,1,
   'recovered accepted run was absent from journey');
 const count=sent.filter(r=>r.body?.kind==='submitted').length;
 ctx.journeyObserveResponse('/api/run/commands/',{jobs:[{id:'invalid-path'}]});
 ctx.journeyObserveResponse('/api/run/commands/receipt-1/extra',{jobs:[{id:'invalid-path'}]});
 ctx.journeyObserveResponse('/api/jobs/recovered1',{id:'recovered1'});
 await flush();assert.equal(sent.filter(r=>r.body?.kind==='submitted').length,count);
 // A batch receipt records every accepted suffix attempt, never the source jobs.
 ctx.journeyObserveResponse('/api/jobs/resume-batch',{items:[
   {source_job_id:'failed1',attempt_id:'suffix1'},
   {source_job_id:'failed2',attempt_id:'suffix2'}]});
 await flush();
 const batchIds=sent.filter(r=>r.body?.kind==='submitted').slice(count).map(r=>r.body.job_id);
 assert.deepEqual(batchIds,['suffix1','suffix2']);
 ctx.journeyObserveResponse('/api/jobs/resume-batch/extra',{items:[{attempt_id:'not-accepted'}]});
 await flush();assert.equal(sent.filter(r=>r.body?.kind==='submitted').length,count+2);
 // Metrics errors must never turn an accepted trial into a UI failure/retry.
 failNetwork=false;response={ok:true,status:200,body:{job_id:'trial2'}};
 ctx.journeyObserveResponse=()=>{throw Error('metrics failure')};
 assert.equal((await ctx.aiCall('POST','/run',{})).job_id,'trial2');
 delete ctx.journeyObserveResponse;
 assert.equal((await ctx.aiCall('POST','/run',{})).job_id,'trial2');
})().catch(error=>{console.error(error);process.exitCode=1});
'''

def test_ai_trial_reaches_enabled_journey_collector():
    result = subprocess.run([require_node(), '-e', SCRIPT, str(ROOT)], capture_output=True, text=True)
    assert result.returncode == 0, result.stdout + result.stderr
