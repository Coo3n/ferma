"""An accepted ordinary run opens its own phone, without another execution."""
from test_run_command_recovery_js import run_js


def test_accepted_single_trial_multi_and_late_receipt_navigation():
    run_js(r'''
function jobsView(a) {
 const c=a.c,seen=[];
 a.nodes.jobLogEmpty={innerHTML:''};
 vm.runInContext(fs.readFileSync(process.argv[1]+'/jobs.js','utf8'),c);
 c.resetJobView=()=>{c.S.job=null;seen.push('reset')};
 c.refreshJobLog=()=>seen.push(c.S.job);
 c.pollJobs=()=>{};
 c.showView=view=>{c.S.view=view};
 c.S.job='old-job';
 return seen;
}
(async()=>{
 for(const trial of [false,true]) {
  const a=make(),seen=jobsView(a);a.open();
  const before=requests.length,run=a.c.rdGo();await tick();
  assert.equal(requests.length,before+1);
  const reply=receipt(requests.at(-1).data.command_id);
  if(trial)reply.trial={job:'job-one',serial:'a',rest:20,state:'running'};
  requests.at(-1).resolve(reply);await run;
  assert.equal(a.c.S.job,'job-one','old phone remained selected after accepted run');
  assert.equal(a.c.S.runBatch,'batch-one');assert.equal(a.c.S.view,'jobs');
  assert(seen.includes('job-one'),'exact job screen was not requested');
  assert.equal(requests.length,before+1,'navigation dispatched another execution');
 }
 const multi=make();jobsView(multi);multi.open();let run=multi.c.rdGo();await tick();
 const reply=receipt(requests.at(-1).data.command_id);
 reply.jobs.push({id:'job-two',batch:'batch-one',serial:'b'});
 requests.at(-1).resolve(reply);await run;
 assert.equal(multi.c.S.job,null,'multi-phone run showed an arbitrary old phone');
 assert.equal(multi.c.S.view,'jobs');
 for(const changed of ['view','modal']) {
  const a=make(),seen=jobsView(a);a.open();run=a.c.rdGo();await tick();
  if(changed==='view')a.c.S.view='accounts';else a.open();
  requests.at(-1).resolve(receipt(requests.at(-1).data.command_id));await run;
  assert.equal(a.c.S.job,'old-job','late accepted reply stole current selection');
  assert.deepEqual(seen,[]);assert.equal(a.closed(),0);
 }
 const recovered=make();const seen=jobsView(recovered);recovered.open();
 await recovered.c.rdRecoveredReceipt(receipt('recovered'),recovered.nodes.rdScen,()=>true);
 assert.equal(recovered.c.S.job,'job-one');assert(seen.includes('job-one'));
 console.log('DONE');
})().catch(e=>{console.error(e);process.exitCode=1});
''')
