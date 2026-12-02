"""Typed navigation failures offer a relevant view, never an automatic retry."""
from test_mode_regressions_js import run_js


def test_telegram_failure_has_one_relevant_action_without_execution():
    run_js(['jobs.js'], r'''
S.job='j';S.scenarios=[{key:'tg',params:{channel:{default:''}}}];
S.devices=[{serial:'phone-a',online:true}];
const opened=[],phones=[];openRunDialog=opts=>opened.push(opts);openDevice=s=>phones.push(s);
post=()=>{throw Error('must not execute')};
deviationRepairButton=()=>'<button>generic repair</button>';
const base={id:'j',status:'failed',scenario_key:'tg',serial:'phone-a',params:{channel:'original'},
 step_index:0,timeline:[],artifacts:[],error:'technical',
 error_info:{kind:'telegram_channel_input',title:'Проверьте имя канала',hint:'Укажите @имя'}};
for(const kind of ['telegram_channel_input','telegram_channel_ambiguous']){
 const job={...base,error_info:{...base.error_info,kind}};
 const html=jobVisualStepsHtml(job);
 assert(html.includes('Проверить параметры'));
 assert(!html.includes('editScenario('));assert(!html.includes('generic repair'));
 assert(!html.includes('original'),'parameter value is not copied into markup');
 jobTelegramRecoveryOpen('j');
 assert.deepEqual(opened.at(-1),{scenario:'tg',params:{channel:'original'},serials:['phone-a']});
}
for(const kind of ['telegram_channel_not_found','telegram_channel_unconfirmed']){
 const job={...base,error_info:{...base.error_info,kind}};
 const html=jobVisualStepsHtml(job);assert(html.includes('Открыть телефон'));
 assert(!html.includes('Проверить параметры'));jobTelegramRecoveryOpen('j');
 assert.equal(phones.at(-1),'phone-a');
}
assert.equal(opened.length,2);assert.equal(phones.length,2);
const before=opened.length+phones.length;S.job='different';jobTelegramRecoveryOpen('j');
assert.equal(opened.length+phones.length,before,'stale job action is ignored');
''')


def test_missing_draft_or_package_does_not_offer_restarting_saved_scenario():
    run_js(['jobs.js'], r'''
S.scenarios=[{key:'tg',params:{channel:{default:''}}}];S.devices=[];
const base={id:'j',status:'failed',scenario_key:'tg',serial:'offline',
 error_info:{kind:'telegram_channel_input'}};
for(const change of [{origin:'recorder_draft'}, {scenario_available:false},
 {task_package_id:'pack'}, {resume:{enabled:true}}, {scenario_key:'gone'}, {status:'running'}])
 assert.equal(jobTelegramRecoveryPlan({...base,...change}),null);
S.devices=[{serial:'offline',online:true}];
assert.equal(jobTelegramRecoveryPlan({...base,origin:'recorder_draft'}).kind,'phone');
S.scenarios=[{key:'tg',params:{unrelated:{default:''}}}];
assert.equal(jobTelegramRecoveryPlan(base).kind,'phone','do not offer unrelated parameters');
assert.equal(jobTelegramRecoveryPlan({...base,error_info:{kind:'other'}}),null);
''')
