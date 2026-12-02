"""Retry UI displays observed attempts, never guesses a running action's ETA."""
from test_mode_regressions_js import run_js


def test_retry_progress_is_current_bounded_and_not_a_new_control():
    run_js(['jobs.js'], r'''
const base={id:'j',status:'running',step_index:2,step_total:4,timeline:[{i:2,label:'Нажать',open:1}],
 retry_progress:{step_index:2,attempt:2,max_attempts:3,phase:'running'}};
let html=jobVisualStepsHtml(base);
assert(html.includes('Попытка 2 из 3'));
assert(!html.includes('следующей попытки'),'running action has no known deadline');
assert(!html.includes('data-job-step="2"'),'progress does not make an empty step clickable');
const waiting={...base,retry_progress:{...base.retry_progress,phase:'waiting',wait_remaining_seconds:2.4}};
html=jobVisualStepsHtml(waiting);assert(html.includes('До следующей попытки: около 3 с'));
assert.equal((html.match(/Попытка 2 из 3/g)||[]).length,1,'avoid duplicate status');
assert(jobVisualStepsHtml({...waiting,retry_progress:{...waiting.retry_progress,wait_remaining_seconds:0}}).includes('Ожидаем следующую попытку'));
for(const status of ['held','queued','cancelling','passed','cancelled'])
 assert(!jobVisualStepsHtml({...base,status}).includes('Попытка 2 из 3'));
for(const p of [null,{...base.retry_progress,step_index:1},{...base.retry_progress,attempt:0},
 {...base.retry_progress,attempt:4},{...base.retry_progress,max_attempts:Infinity},
 {...base.retry_progress,attempt:1,max_attempts:1},
 {...base.retry_progress,phase:'unknown'},{...waiting.retry_progress,wait_remaining_seconds:NaN}])
 assert(!jobVisualStepsHtml({...base,retry_progress:p}).includes('Попытка 2 из 3'));
const code={...base,step_index:-1,timeline:[],retry_progress:{...base.retry_progress,step_index:-1}};
assert(jobVisualStepsHtml(code).includes('Попытка 2 из 3'),'code scenario still explains active retry');
''', setup_code="jobLabelWords=s=>s;")


def test_draft_run_does_not_offer_saved_file_actions():
    run_js(['jobs.js'], r'''
deviationRepairButton=()=>'<button>repair</button>';
const j={id:'draft',status:'failed',scenario_key:'draft_hash',origin:'recorder_draft',scenario_available:false,
 serial:'a',step_index:0,artifacts:[]};
assert.equal(jobRepairHtml(j),'');assert.equal(rerunFailedPlan([j]),null);
assert.equal(jobCanRepair({...j,status:'held',repairable:true}),false,'draft has no saved recipe for the repair dialog');
const ordinary={...j,origin:'',scenario_available:undefined,scenario_key:'saved'};
assert(jobRepairHtml(ordinary).includes('editScenario'));
assert.equal(rerunFailedPlan([ordinary]).scenario,'saved');
assert.equal(jobCanRepair({...ordinary,status:'held',repairable:true}),true);
''')


def test_late_job_reply_cannot_rewind_attempt_or_replace_another_selection():
    run_js(['jobs.js'], r'''
S.job='j';const replies=[],painted=[];api=()=>new Promise((resolve,reject)=>replies.push({resolve,reject}));
setHTML=(el,html)=>{el.innerHTML=html};syncJobLive=()=>{};decisionBar=()=>'';emptyBig=()=>'<p>offline</p>';
jobExpectedOutcomeHtml=()=>'';jobResultBadge=()=>'';cancelLink=()=>'';
jobReplaySync=jobComparisonSync=renderArtifacts=()=>{};
paintJobSteps=job=>{painted.push(job.retry_progress?.attempt??null);jobStepView.data=job};
const job=n=>({id:'j',status:'running',step_index:0,log:[],retry_progress:{step_index:0,attempt:n,max_attempts:3,phase:'running'}});
const old=refreshJobLog(),recent=refreshJobLog();replies[1].resolve(job(2));await recent;
replies[0].resolve(job(1));await old;assert.deepEqual(painted,[2],'old response rewound retry count');
const changed=refreshJobLog();S.job='other';replies[2].resolve(job(3));await changed;
assert.deepEqual(painted,[2],'old selection updated the new job');
S.job='j';const failed=refreshJobLog();replies[3].reject(Error('offline'));await failed;
assert.deepEqual(painted,[2,null],'failed refresh must withdraw stale live retry info');
''')
