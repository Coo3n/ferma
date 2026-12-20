"""Groups preserve selection and reject stale async results/navigation."""
from pathlib import Path
import subprocess
from _node import require_node


def test_failure_clusters_stale_and_readonly():
    source = Path(__file__).resolve().parents[2] / 'frontend/js/failure-clusters.js'
    script = r'''
const assert=require('assert'), vm=require('vm'), fs=require('fs');
const nodes={failureClustersBody:{innerHTML:''},failureClustersTitle:{textContent:''},modal:{classList:{contains:()=>true}},'view-deviations':{classList:{contains:()=>true}}};
let responses=[], opened=[], pending;
const ctx={window:{}, S:{}, $:id=>nodes[id], Date, encodeURIComponent,
 esc:v=>String(v??'').replace(/</g,'&lt;').replace(/"/g,'&quot;'),
 setHTML:(n,h)=>{if(n)n.innerHTML=h;},setText:(n,h)=>{if(n)n.textContent=h;},
 api:async(url,opts)=>{assert(!opts,'no mutation requests');return responses.shift();},
 toast:()=>{},showRuns:()=>{},pickJob:id=>opened.push(id),jobReplayAnalyze:async()=>{}};
ctx.window=ctx;vm.createContext(ctx);vm.runInContext(fs.readFileSync(process.argv[1],'utf8'),ctx);
const group={id:'aaa',count:2,remaining_count:1,devices:[{name:'Phone'}],job_ids:['abcdef'],scenario_key:'demo',
 scenario_name:'Demo',execution_revision:'rev',execution_bundle_revision:'bundle',step_index:0,
 step_label:'<Continue>',target:'text="Continue"',error_title:'Not found',evidence_note:'',representative:{job_id:'abcdef',error:'oops',shot:'',device_name:'Phone'}};
const data=groups=>({groups,scanned:2,failed_count:2,ungrouped_count:0,basis:'accepted_execution',read_only:true});
(async()=>{
 responses.push(data([group]));await ctx.failureClustersPoll(true);
 assert(nodes.failureClustersBody.innerHTML.includes('Открыть пример'));
 assert(nodes.failureClustersBody.innerHTML.includes('&lt;Continue>'));
 assert(nodes.failureClustersBody.innerHTML.includes('failure-device-chips'));
 assert.equal(nodes.failureClustersTitle.textContent,'Похожие сбои · 1');
 assert(nodes.failureClustersBody.innerHTML.includes('<b>2</b> сбоя'));
 responses.push({...group,id:'abcdef',status:'failed'});await ctx.failureClusterOpen('aaa');assert.deepEqual(opened,['abcdef']);
 responses.push({...group,id:'abcdef',status:'failed',execution_revision:'changed'});await ctx.failureClusterOpen('aaa');assert.equal(opened.length,1,'stale revision cannot navigate as same family');
 assert(nodes.failureClustersBody.innerHTML.includes('Данные запуска изменились'),'stale rejection has persistent feedback');
 ctx.api=()=>new Promise(resolve=>pending=resolve);
 const navigation=ctx.failureClusterOpen('aaa');
 vm.runInContext("FAILURE_CLUSTERS.data.groups[0].representative.job_id='bbbbbb'",ctx);
 pending({...group,id:'abcdef',status:'failed'});await navigation;
 assert.equal(opened.length,1,'updated representative cannot open old preview');
 assert(nodes.failureClustersBody.innerHTML.includes('Пример в группе изменился'),'changed preview is explained');
 ctx.api=async()=>responses.shift();
 responses.push(data([]));await ctx.failureClustersPoll(true);await ctx.failureClusterOpen('aaa');assert.equal(opened.length,1,'removed group cannot open');
 ctx.api=()=>new Promise(resolve=>pending=resolve);
 const request=ctx.failureClustersPoll(true);ctx.failureClustersInvalidate();pending(data([group]));await request;
 assert(!nodes.failureClustersBody.innerHTML.includes('Открыть пример'),'late result must not restore removed state');
})().catch(e=>{console.error(e);process.exitCode=1});
'''
    result = subprocess.run([require_node(), '-e', script, str(source)], capture_output=True, text=True)
    assert result.returncode == 0, result.stdout + result.stderr


def test_failure_cluster_uses_actual_run_navigation():
    frontend = Path(__file__).resolve().parents[2] / 'frontend/js'
    script = r'''
const assert=require('assert'),vm=require('vm'),fs=require('fs');
const nodes={}, navigation=[];
let modalOpen=true;
nodes.modal={classList:{contains:()=>modalOpen}};
for(const id of ['failureClustersBody','failureClustersTitle','jobLogEmpty','jobReplay','jobSearch','jobStatusFilter','view-jobs','view-deviations']) {
 const classes=new Set(id==='view-deviations'?['on']:[]);
 nodes[id]={id,innerHTML:'',textContent:'',classList:{contains:x=>classes.has(x),toggle:(x,on)=>on?classes.add(x):classes.delete(x)}};
}
let requests=[];
const job={id:'ccdd00000002',scenario_key:'cluster_demo',status:'failed',execution_revision:'rev',execution_bundle_revision:'bundle',batch:''};
const group={id:'family',count:2,remaining_count:1,scenario_key:job.scenario_key,scenario_name:'Demo',
 execution_revision:'rev',execution_bundle_revision:'bundle',devices:[{name:'Phone'}],
 representative:{job_id:job.id,device_name:'Phone',error:'Failure'}};
const ctx={window:{},S:{view:'deviations',job:null},Date,encodeURIComponent,
 $:id=>nodes[id],document:{querySelectorAll:selector=>selector==='.view'?[nodes['view-jobs'],nodes['view-deviations']]:[]},
 location:{hash:'#deviations'},history:{
  pushState:(state,title,hash)=>{navigation.push(['push',hash]);ctx.location.hash=hash;},
  replaceState:(state,title,hash)=>{navigation.push(['replace',hash]);ctx.location.hash=hash;}},
 closeModal:()=>{modalOpen=false;},
 esc:v=>String(v??''),setHTML:(n,h)=>{if(n)n.innerHTML=h;},setText:(n,h)=>{if(n)n.textContent=h;},t:key=>key,
 syncAreaNav:()=>{},
 toast:message=>{throw Error(message)},api:async url=>{requests.push(url);return url.endsWith('/failure-analysis')?{basis:'saved_snapshot',checks:[],state:'unknown'}:job;}};
ctx.window=ctx;vm.createContext(ctx);
vm.runInContext(fs.readFileSync(process.argv[1]+'/jobs.js','utf8'),ctx);
const app=fs.readFileSync(process.argv[1]+'/app.js','utf8');
// Include the real router and its URL helpers. An exception after changing
// the view would otherwise leave the user in Jobs without the failed run.
vm.runInContext(app.slice(0,app.indexOf('function applyHash('))+
 '\nconst JOBS_LIVE_VIEWS=new Set(["jobs","deviations"]);',ctx);
vm.runInContext("pollJobs=()=>{};refreshJobLog=()=>{};resetJobView=()=>{S.job=null;};",ctx);
vm.runInContext(fs.readFileSync(process.argv[1]+'/failure-clusters.js','utf8'),ctx);
ctx.fixture=group;vm.runInContext("FAILURE_CLUSTERS.data={groups:[fixture],scanned:2,failed_count:2};failureClustersPaint();",ctx);
(async()=>{
 const handler=nodes.failureClustersBody.innerHTML.match(/onclick="(failureClusterOpen\('[^']+'\))"/)[1];
 await vm.runInContext(handler,ctx);
 assert.equal(ctx.S.view,'jobs');assert.equal(ctx.S.job,job.id);
 assert(!modalOpen,'the failure cluster dialog must close before opening the run');
 assert.equal(ctx.location.hash,'#jobs');
 assert.deepEqual(navigation,[['push','#jobs']],'Back must return to Problems in one step');
 assert(nodes['view-jobs'].classList.contains('on'));
 assert(!nodes['view-deviations'].classList.contains('on'));
 assert.deepEqual(requests,['/api/jobs/'+job.id], 'navigation waits for the finished report');
 await ctx.jobReplaySync({...job,finished_at:1,artifacts:['report.json']});
 assert.deepEqual(requests,['/api/jobs/'+job.id,'/api/jobs/'+job.id+'/failure-analysis']);
})().catch(error=>{console.error(error);process.exitCode=1});
'''
    result = subprocess.run([require_node(), '-e', script, str(frontend)], capture_output=True, text=True)
    assert result.returncode == 0, result.stdout + result.stderr


def test_failure_cluster_late_response_cannot_take_over_closed_or_replaced_dialog():
    source = Path(__file__).resolve().parents[2] / 'frontend/js/failure-clusters.js'
    script = r'''
const assert=require('assert'),vm=require('vm'),fs=require('fs');
let visible=true, pending, navigated=[], notices=[];
const nodes={failureClustersBody:{innerHTML:''},failureClustersTitle:{textContent:''},
 modal:{classList:{contains:()=>visible}}};
const job={id:'j1',status:'failed',scenario_key:'demo',execution_revision:'rev',execution_bundle_revision:'bundle'};
const group={id:'g1',count:2,devices:[{name:'Phone'}],scenario_key:'demo',scenario_name:'Demo',
 execution_revision:'rev',execution_bundle_revision:'bundle',representative:{job_id:'j1',error:'Failure',device_name:'Phone'}};
const ctx={S:{view:'deviations'},Date,encodeURIComponent,$:id=>nodes[id],esc:v=>String(v??''),
 setHTML:(n,h)=>{if(n)n.innerHTML=h},setText:(n,h)=>{if(n)n.textContent=h},
 api:()=>new Promise((resolve,reject)=>pending={resolve,reject}),
 closeModal:()=>{visible=false},showRuns:()=>{ctx.S.view='jobs';navigated.push('jobs')},
 pickJob:id=>navigated.push(id),toast:message=>notices.push(message),fixture:group};
vm.createContext(ctx);vm.runInContext(fs.readFileSync(process.argv[1],'utf8'),ctx);
vm.runInContext('FAILURE_CLUSTERS.data={groups:[fixture],scanned:2,failed_count:2};failureClustersPaint();',ctx);
(async()=>{
 for(const change of ['closed','replaced','route']) {
  for(const fails of [false,true]) {
   visible=true;ctx.S.view='deviations';nodes.failureClustersBody={innerHTML:''};
   const request=ctx.failureClusterOpen('g1');
   if(change==='closed') ctx.closeModal();
   if(change==='replaced') nodes.failureClustersBody={innerHTML:'another dialog'};
   if(change==='route') ctx.S.view='fleet';
   if(fails) pending.reject(Error('late network error'));else pending.resolve(job);
   await request;
   assert.deepEqual(navigated,[],change+' must not navigate after late response');
   assert.deepEqual(notices,[],change+' must not show a late error');
  }
 }
 visible=true;ctx.S.view='deviations';nodes.failureClustersBody={innerHTML:''};
 const next=ctx.failureClusterOpen('g1');pending.resolve(job);await next;
 assert.deepEqual(navigated,['jobs','j1'],'a current dialog can still open the example');
})().catch(error=>{console.error(error);process.exitCode=1});
'''
    result = subprocess.run([require_node(), '-e', script, str(source)], capture_output=True, text=True)
    assert result.returncode == 0, result.stdout + result.stderr
