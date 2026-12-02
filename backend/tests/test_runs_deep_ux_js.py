"""Operator history/search, problem navigation and repair recovery regressions."""
import subprocess
from pathlib import Path

from _node import require_node

JS = Path(__file__).resolve().parents[2] / 'frontend' / 'js'


def test_runs_deep_operator_paths():
    script = r"""
const fs=require('fs'),vm=require('vm'),assert=require('assert');
const nodes={}; const calls=[];
const ctx={console,Set,Map,Date,S:{jobs:[],deviations:[]},window:{},
 t:(k,p)=>k+JSON.stringify(p||{}),esc:x=>String(x??''),
 $:id=>nodes[id]||(nodes[id]={innerHTML:'',textContent:'',contains:()=>false}),
 document:{activeElement:null,querySelectorAll:()=>[]},declOfNum:(n,w)=>w[0],recIcon:()=>'',jobStatusWord:s=>s,
 setHTML:(el,s)=>el.innerHTML=s,setText:(el,s)=>el.textContent=s,
 emptyBig:o=>JSON.stringify(o),toast:x=>calls.push(x),
 closeModal:()=>calls.push('close'),showRuns:b=>calls.push(['batch',b]),pickJob:id=>calls.push(['pick',id])};
ctx.window=ctx;vm.createContext(ctx);
for(const name of ['jobs','inbox','deviations','repair'])vm.runInContext(fs.readFileSync(process.argv[1]+'/'+name+'.js','utf8'),ctx);
vm.runInContext(`
 const history=Array.from({length:125},(_,i)=>({id:'j'+i,batch:'b'+Math.floor(i/2),scenario_name:i===124?'Вечерняя проверка':'Лента',device_name:'Телефон '+i,status:i%2?'failed':'passed'}));
 JOB_FILTER.query='ВЕЧЕРНЯЯ';
 if(filteredJobs(history).length!==1)throw Error('old history search');
 JOB_FILTER.query='Телефон 3';JOB_FILTER.status='failed';
 const result=filteredJobs(history);
 if(!result.some(j=>j.id==='j2')||!result.some(j=>j.id==='j3'))throw Error('whole batch counts');
 JOB_FILTER.query='missing';if(filteredJobs(history).length)throw Error('no results');
 JOB_FILTER.query='';JOB_FILTER.status='';
`,ctx);
const group=ctx.runGroupHtml({batch:'b',jobs:[{id:'1',serial:'a',status:'cancelled',scenario_name:'Cancelled'},{id:'2',serial:'b',status:'cancelled'}]});
assert(group.includes('rg-cancelled'));assert(group.includes('jobs.cancelled_count'));
const mixed=ctx.runGroupHtml({batch:'mixed',jobs:[{id:'r',serial:'a',status:'running',scenario_name:'Long scenario'},{id:'q',serial:'b',status:'queued'}]});
assert(mixed.includes('jobs.running_count{"n":1}'));assert(mixed.includes('jobs.queued_count{"n":1}'));
assert(mixed.includes('jobs.expand_batch'));assert(mixed.includes('aria-controls="rg-mixed"'));
assert(mixed.includes('id="rg-mixed" hidden'));
const card=ctx.jobCard({id:'r',status:'running',device_name:'Телефон 40',scenario_name:'Very long scenario'},true);
assert(card.includes('>Телефон 40</span>'),'grouped row prioritises phone and omits repeated scenario');
const absent=ctx.jobFailureInfo({status:'failed',error_info:{kind:'not_found'},artifacts:[]});
assert(absent.hint.startsWith('job.target_missing_no_snapshot'));
const full=ctx.jobFailureInfo({status:'failed',error_info:{kind:'not_found'},scenario_key:'recipe',step_index:0,artifacts:['99_failure.jpg','failure_hierarchy.xml','failure_size.json']});
assert(full.hint.startsWith('job.target_missing_hint'));
const held=ctx.heldChoiceHtml({id:'h',held_kind:'lost',serial:'a'},{open:'openPhone()'});
assert(held.includes('primary held-main" onclick="openPhone()"'));
const heldMenu=held.indexOf('data-runs-menu');assert(heldMenu>0);
assert(!held.slice(heldMenu).includes('openPhone()'));
assert(held.includes('held.skip_step'));assert(held.includes('held.skip_lost_consequence'));
assert(held.indexOf('held.skip_step')>heldMenu,'skip is secondary to direct recovery');
assert(ctx.heldChoiceHtml({id:'h',held_kind:'miss'},{}).includes('held.skip_consequence'));
nodes.jobArts={hidden:true,style:{}};
ctx.renderArtifacts({id:'finished',status:'passed',artifacts:[]});
assert.equal(nodes.jobArts.hidden,true,'empty files panel stays hidden');
assert(ctx.reportLinks({id:'finished',status:'passed'}).includes('report.html'),'completed report stays available in the run heading');
ctx.renderArtifacts({id:'unknown',status:'unknown',artifacts:[]});
assert.equal(nodes.jobArts.hidden,true);
ctx.S.jobs=[{id:'f',status:'failed',finished_at:Date.now()/1000,serial:'phone',error:'technical stack trace'}];
const inbox=ctx.inboxHtml();
assert(inbox.indexOf('inboxOpenRun(')<inbox.indexOf('<details class="runs-more"'));
assert(inbox.indexOf('inboxOpenPhone(')<inbox.indexOf('<details class="runs-more"'));
assert(inbox.indexOf('inboxRerun(')>inbox.indexOf('<details class="runs-more"'));
assert(inbox.indexOf('inboxSeen(')>inbox.indexOf('<details class="runs-more"'));
assert(!inbox.includes('inbox-next')&&!inbox.includes('technical stack trace'),'report owns detailed guidance and logs');
const problem=ctx.deviationActions({id:'p',job_id:'f',scenario_key:'recipe',detail:'secondary detail'});
assert(problem.indexOf('deviationToJob(')<problem.indexOf('<details class="runs-more"'));
assert(problem.indexOf('deviationDelete(')>problem.indexOf('<details class="runs-more"'));
ctx.renderDeviations=()=>calls.push('render');ctx.toggleDeviationUnseen();
assert(vm.runInContext('DVN.unseenOnly',ctx));ctx.resetDeviationFilters();
assert(!vm.runInContext('DVN.unseenOnly',ctx));
ctx.showRuns=b=>calls.push(['batch',b]);ctx.pickJob=id=>calls.push(['pick',id]);
ctx.S.jobs=[{id:'x',batch:'right',status:'failed'}];ctx.inboxOpenRun('x');
assert.deepEqual(calls.slice(-3),['close',['batch','right'],['pick','x']]);
ctx.S.deviations=[{id:'d',job_id:'old'}];ctx.api=async()=>({id:'old',batch:'old-batch'});
(async()=>{await ctx.deviationToJob('d');assert.deepEqual(calls.slice(-2),[['batch','old-batch'],['pick','old']]);
 ctx.S.jobs=[{id:'h',status:'held',held_kind:'lost',step_index:0}];
 ctx.inboxRender();const before=nodes.mBody.innerHTML;
 ctx.S.jobs[0].step_index=3;ctx.inboxRender();assert.notEqual(nodes.mBody.innerHTML,before,'held next step must refresh');
 let resolve,submitted=0;ctx.post=()=>{submitted++;return new Promise(r=>resolve=r)};
 ctx.pollJobs=()=>{};const decision=ctx.decideJob('h','retry');ctx.decideJob('h','skip');ctx.cancelJob('h');
 assert.equal(submitted,1,'one decision per run while awaiting result');resolve({ok:true});await decision;
})().catch(e=>{console.error(e);process.exitCode=1});
"""
    result = subprocess.run([require_node(), '-e', script, str(JS)], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
