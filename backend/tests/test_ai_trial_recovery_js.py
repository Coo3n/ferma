"""Lost responses/reloads preserve the exact trial intent without real browser IO."""
import subprocess

from _node import require_node
from test_ai_wizard_async_js import JS, SCRIPT as HARNESS

SCRIPT = HARNESS.split('async function main(){')[0] + r'''
async function main(){
  reset();
  route=r=>r.path==='/api/ai/run'?Promise.reject(Error('lost response')):undefined;
  await f.aiRun(false);
  const first=requests.find(r=>r.path==='/api/ai/run').body;
  assert(first.command_id,'missing durable command identity');
  await f.aiRun(false);
  const retries=requests.filter(r=>r.path==='/api/ai/run');
  assert.equal(retries[1].body.command_id,first.command_id,'retry duplicated the command');

  // Recreate the JS application as a fresh browser load, retaining only storage.
  const fresh={...ctx};vm.createContext(fresh);
  vm.runInContext(fs.readFileSync(process.argv[1],'utf8')+`
    aiRender=()=>{};aiLive=()=>{};aiRefreshHead=()=>{};
    aiCall=(method,path,body)=>net(method,'/api/ai'+path,body);
    this.fresh={W,aiRecoverTrial,aiPendingTrials,aiRun};`,fresh);
  const restored=fresh.fresh;
  assert.equal(restored.aiPendingTrials()[0].command_id,first.command_id);
  Object.assign(restored.W,{open:true,key:'A',serial:'phoneA',version:'edited',dirty:true,steps:[]});
  route=r=>r.path==='/api/ai/run'?Promise.resolve({state:'accepted',run_id:'r1',job_id:'j1'}):undefined;
  await restored.aiRecoverTrial(first.command_id);
  assert.deepEqual(JSON.parse(JSON.stringify(requests.filter(r=>r.path==='/api/ai/run').at(-1).body)),JSON.parse(JSON.stringify(first)));
  assert.equal(restored.W.run.run_id,'r1');
  assert.equal(restored.aiPendingTrials().length,0);

  // After known acceptance, an explicit new trial receives a fresh identity.
  Object.assign(W,{run:{run_id:'r1'},dirty:false});
  await f.aiRun(false);
  const newer=requests.filter(r=>r.path==='/api/ai/run').at(-1).body;
  assert.notEqual(newer.command_id,first.command_id);

  // Unknown is retained and recovery never silently generates another ID.
  reset();route=r=>r.path==='/api/ai/run'?Promise.resolve({state:'unknown',run_id:'r2',job_id:null}):undefined;
  await f.aiRun(false);assert(!W.run,'unknown was presented as queued');
  const unknown=requests.find(r=>r.path==='/api/ai/run').body;
  await f.aiRun(false);assert.equal(requests.filter(r=>r.path==='/api/ai/run').at(-1).body.command_id,unknown.command_id);
  assert(W.runMsg);

  // Risk consent is retained through transport loss and retries unchanged.
  reset();route=r=>r.path==='/api/ai/run'?Promise.reject(Error('lost risky response')):undefined;
  await f.aiRun(true);await f.aiRun(false);
  const consent=requests.filter(r=>r.path==='/api/ai/run');
  assert.equal(consent.length,2);assert.equal(consent[0].body.confirm_risky,true);
  assert.deepEqual(consent[1].body,consent[0].body);

  // Recovery works while the selected device is offline and draft has changed.
  W.dirty=true;W.version='changed';ctx.S.devices[0].online=false;
  await f.aiRun(false);
  assert.deepEqual(requests.filter(r=>r.path==='/api/ai/run').at(-1).body,consent[0].body);
  ctx.S.devices[0].online=true;

  // Confirming risks for an explicit new trial must not recover an older unknown.
  reset();route=r=>r.path==='/api/ai/run'?Promise.resolve({state:'unknown',run_id:'old',job_id:null}):undefined;
  await f.aiRun(false);
  const old=requests.find(r=>r.path==='/api/ai/run').body.command_id;
  route=r=>r.path==='/api/ai/run'?(r.body.confirm_risky
    ?Promise.resolve({state:'accepted',run_id:'new',job_id:'new-job'})
    :Promise.reject(Object.assign(Error('risk'),{status:409,body:{risky:[{index:0}]}}))):undefined;
  await f.aiRun(false,true);
  vm.runInContext('this.trialClick=aiClick',ctx);
  await ctx.trialClick({target:{closest:()=>({dataset:{act:'risk-yes'}})}});
  const confirmed=requests.filter(r=>r.path==='/api/ai/run').at(-1).body;
  assert.notEqual(confirmed.command_id,old);assert.equal(confirmed.confirm_risky,true);

  // A stale history response cannot replace a newly recovered accepted trial.
  reset();route=r=>r.path==='/api/ai/run'?Promise.reject(Error('lost response')):undefined;
  await f.aiRun(false);
  const history=later();
  route=r=>r.path.endsWith('/runs/history')?history.promise:r.path==='/api/ai/run'
    ?Promise.resolve({state:'accepted',run_id:'recovered',job_id:'recovered-job'}):undefined;
  const opening=f.aiOpenRun('history');await f.aiRun(false);
  history.resolve({run_id:'history',status:'passed'});await opening;
  assert.equal(W.run.run_id,'recovered');

  // Corrupt local recovery data must not be overwritten by a blind new submit.
  reset();storage.set('farm.ai-trial-commands.v1','{broken');
  await f.aiRun(false);assert(!requests.some(r=>r.path==='/api/ai/run'));

  // If durable client storage is unavailable, no potentially unrecoverable submit.
  reset();ctx.localStorage.setItem=()=>{throw Error('quota')};
  await f.aiRun(false);assert(!requests.some(r=>r.path==='/api/ai/run'));
}
main().catch(e=>{console.error(e);process.exitCode=1});
'''


def test_ai_trial_response_loss_and_reload():
    run = subprocess.run([require_node(), '-e', SCRIPT, str(JS)], capture_output=True, text=True)
    assert run.returncode == 0, run.stdout + run.stderr


def test_ai_capacity_refusal_clears_only_known_rejection():
    script = HARNESS.split('async function main(){')[0] + r'''
async function main(){
 reset();
 const refusal=()=>Object.assign(Error('Очередь заполнена'),{status:429,body:{detail:{code:'queue_capacity_exceeded',submission_state:'not_enqueued'}}});
 route=r=>r.path==='/api/ai/run'?Promise.reject(refusal()):undefined;
 await f.aiRun(false);const first=requests.find(r=>r.path==='/api/ai/run').body.command_id;
 await f.aiRun(false);assert.notEqual(requests.filter(r=>r.path==='/api/ai/run').at(-1).body.command_id,first);
 reset();route=r=>r.path==='/api/ai/run'?Promise.reject(Error('lost')):undefined;
 await f.aiRun(false);const pending=requests.find(r=>r.path==='/api/ai/run').body.command_id;
 route=r=>r.path==='/api/ai/run'?Promise.reject(refusal()):undefined;
 await f.aiRun(false);assert.equal(requests.filter(r=>r.path==='/api/ai/run').at(-1).body.command_id,pending);
 await f.aiRun(false);assert.notEqual(requests.filter(r=>r.path==='/api/ai/run').at(-1).body.command_id,pending);
 reset();route=r=>r.path==='/api/ai/run'?Promise.reject(Object.assign(Error('rate limited'),{status:429})):undefined;
 await f.aiRun(false);const unknown=requests.find(r=>r.path==='/api/ai/run').body.command_id;
 await f.aiRun(false);assert.equal(requests.filter(r=>r.path==='/api/ai/run').at(-1).body.command_id,unknown);
}
main().catch(e=>{console.error(e);process.exitCode=1});
'''
    run = subprocess.run([require_node(), '-e', script, str(JS)], capture_output=True, text=True, timeout=15)
    assert run.returncode == 0, run.stderr
