"""Unified teaching: real JS with isolated API/DOM boundaries, no phone I/O."""
from test_mode_regressions_js import ROOT, run_js


def run_situation(body, extra=()):
    # An absent feature is an assertion failure during RED, not a missing file error.
    files = [*extra]
    if (ROOT / 'frontend/js/situations.js').exists():
        files.append('situations.js')
    result = run_js(files, SETUP + body + "\nconsole.log('situation completed');", setup_code="location={search:''};performance={now:()=>0};addEventListener=()=>{};removeEventListener=()=>{};document.querySelector=s=>s==='.stage'?node('stage'):null;fetch=()=>{throw Error('unexpected network')};")
    assert result.strip().endswith('situation completed')


SETUP = r'''
assert.equal(typeof situationTeach,'function','unified teaching is missing');
const calls=[],notices=[];let restored=0;
REC={on:false,steps:[{id:7,uid:'original',kind:'sleep',args:{seconds:4}}],params:{},edit:{key:'original',meta:{}},nextId:8,sel:new Set(),issues:new Map()};
S.jobs=[{id:'job-a',held_at:12,status:'held',serial:'phone-a',scenario_key:'story-a'}];
S.devices=[{serial:'phone-a',online:true}];
recIcon=()=>'';recRender=()=>{};recSync=()=>{};recBanner=()=>{};recSave=()=>{};
recStash=()=>{REC.stash={steps:REC.steps,params:REC.params,edit:REC.edit,nextId:REC.nextId}};
recUnstash=()=>{Object.assign(REC,REC.stash);REC.stash=null;restored++;return true};
recOpen=()=>{};recStart=async()=>{REC.on=true};recPause=()=>{REC.on=false};
recPayload=()=>({steps:REC.steps.map(s=>({kind:s.kind,args:s.args})),params:REC.params});
openDevice=serial=>{S.active=serial};loadScenarios=async()=>{};closeModal=()=>{};openModal=()=>{};modalSheet=()=>{};
toast=(message,kind)=>notices.push({message,kind});
store={get:(key,fallback)=>storage.has(key)?storage.get(key):fallback,set:(key,value)=>storage.set(key,value)};
const session={id:'teach-a',job_id:'job-a',held_at:12,serial:'phone-a',scenario:'story-a',step_uid:'step-a',trigger:'step_missing',package:'com.demo',state:'open',
  before:{nodes:[{text:'Настройки',package:'com.demo',selectors:[{call:'click',args:'text="Настройки"'}]}]},actions:[],receipts:[]};
post=async(url,payload)=>{calls.push({url,payload});if(url==='/api/situations/teaching')return structured(session);throw Error('unexpected POST '+url)};
api=async(url,options)=>{calls.push({url,options});return {rules:[],revision:'list-v1'}};
function structured(value){return JSON.parse(JSON.stringify(value))}
'''


def test_situation_panel_shows_window_rules_without_extra_navigation():
    run_situation(r'''
const host=node('recSituations'), legacy=node('legacy');
host.nextElementSibling=legacy;legacy.classList.contains=name=>name==='pop';
await situationRulesLoad('story-a','com.demo','recSituations');
assert.equal(legacy.hidden,false,'window rules should be available directly');
assert.equal(host.innerHTML,'','empty teaching list should not duplicate the window-rules empty state');
api=async()=>({rules:[{id:'one',scope:'scenario',scenario:'story-a',name:'Rule',steps:[],enabled:true}]});
await situationRulesLoad('story-a','com.demo','recSituations');
assert(host.innerHTML.includes('Rule'));assert.equal(legacy.hidden,false);
assert(!host.innerHTML.includes('situationLegacyShow'));
''')


def test_teaching_stashes_draft_and_routes_gesture_before_bulk():
    run_situation(r'''
await situationTeach('job-a',12);
assert(!node('situationTeaching').innerHTML.includes('situationCancel()" disabled'),'cancel must unlock after teaching starts');
assert.equal(REC.situationSession,'teach-a');assert.equal(REC.steps.length,0);assert(REC.on);
let bulk=0,normal=0,notes=0;syncRoute=()=>{bulk++;return null};actSend=()=>{normal++;return Promise.resolve({ok:true})};recNote=()=>{notes++};
post=async(url,payload)=>{calls.push({url,payload});return {command_id:payload.command_id,status:'completed',session_id:'teach-a',action:payload.action}};
await act({type:'swipe',x1:.5,y1:.8,x2:.5,y2:.2,duration:.3});
assert.equal(bulk,0);assert.equal(normal,0);assert.equal(notes,1);
assert.equal(calls.at(-1).url,'/api/situations/teaching/teach-a/actions');
assert.equal(calls.at(-1).payload.action.type,'swipe');
''', ['screen.js'])


def test_unfinished_gesture_cannot_be_saved_or_sent_to_another_phone():
    run_situation(r'''
await situationTeach('job-a',12);
let finish=0;post=async(url,payload)=>{if(url.endsWith('/finish'))finish++;return {command_id:payload.command_id,status:'unknown',session_id:'teach-a'}};
await assert.rejects(()=>situationActionRoute('phone-b',{type:'key',name:'back'}));
await assert.rejects(()=>situationActionRoute('phone-a',{type:'swipe',x1:.5,y1:.8,x2:.5,y2:.2}));
await situationFinish({scope:'application',name:'Прокрутить',when:{any:[{all:[{text:'Настройки'}]}]},expected:{package:'com.demo',any:[{all:[{text:'Готово'}]}]}});
assert.equal(finish,0);
''')


def test_saved_rule_survives_continue_failure_and_continue_retry_is_idempotent():
    run_situation(r'''
await situationTeach('job-a',12);REC.steps=[{kind:'swipe',args:{x1:.5,y1:.8,x2:.5,y2:.2}}];
let saves=0,resumes=0;const continueIds=[];
post=async(url,payload)=>{calls.push({url,payload});if(url.endsWith('/finish')){saves++;return {saved:true,rule:{id:'rule-a',scope:payload.scope},session:{...session,state:'saved'}}}
if(url.endsWith('/continue')){resumes++;continueIds.push(payload.command_id);if(resumes===1)throw Error('нет сети');return {continued:true,session:{...session,state:'continued'}}}throw Error(url)};
await situationFinish({scope:'application',name:'Прокрутить',when:{any:[{all:[{text:'Настройки'}]}]},expected:{package:'com.demo',any:[{all:[{text:'Готово'}]}]}});
assert.equal(saves,1);assert.equal(resumes,1);assert.equal(restored,0);
assert.equal(SITUATION.rule.scope,'application');
await situationContinue();assert.equal(saves,1);assert.equal(resumes,2);assert.equal(continueIds[0],continueIds[1]);
assert.equal(restored,1);assert.equal(REC.steps[0].uid,'original');assert.equal(REC.situationSession,null);
''')


def test_cancel_teaching_returns_to_exact_job_after_reload():
    run_situation(r'''
S.view='jobs';S.runBatch='batch-a';S.job='job-a';
recOpen=()=>{S.view='device'};
const returns=[];showRuns=(batch,id)=>returns.push([batch,id,REC.steps[0]?.uid]);
await situationTeach('job-a',12);
assert.equal(JSON.parse(storage.get(SITUATION_KEY)).returnBatch,'batch-a');
SITUATION.session=null;SITUATION.returnBatch=null;REC.stash=null;REC.steps=[];
api=async()=>structured(session);await situationRestore();
post=async url=>{calls.push({url});return {state:'cancelled'}};
await situationCancel();
assert.equal(calls.at(-1).url,'/api/situations/teaching/teach-a/cancel');
assert.deepEqual(returns,[['batch-a','job-a','original']]);
assert.equal(SITUATION.returnBatch,null);
''')


def test_cancel_teaching_from_pending_modal_returns_to_unfiltered_job():
    run_situation(r'''
S.view='jobs';recOpen=()=>{S.view='device'};
const events=[];let modal=false;
openModal=()=>{modal=true};closeModal=()=>{modal=false;events.push('closed')};
node('modal').classList.contains=()=>modal;
showRuns=(batch,id)=>events.push([batch,id]);
await situationTeach('job-a',12);
situationPending();post=async()=>({state:'cancelled'});
await situationPendingAction('cancel');
assert.deepEqual(events,['closed',['','job-a']]);
''')


def test_late_cancel_never_leaves_new_phone_or_closes_another_dialog():
    run_situation(r'''
S.view='jobs';recOpen=()=>{S.view='device'};
const events=[];showRuns=()=>events.push('jump');closeModal=()=>events.push('close');
await situationTeach('job-a',12);situationPending();
let complete;post=()=>new Promise(resolve=>complete=resolve);
const pending=situationPendingAction('cancel');
nodes.set('situationPending',{other:true});S.active='phone-b';
complete({state:'cancelled'});await pending;
assert.deepEqual(events,[]);assert.equal(restored,1);
''')


def test_late_begin_response_never_leaves_another_job_in_the_same_view():
    run_situation(r'''
S.view='jobs';S.runBatch='batch-a';S.job='job-a';
let complete;post=url=>{calls.push({url});return url.endsWith('/cancel')
  ? Promise.resolve({state:'cancelled'}) : new Promise(resolve=>complete=resolve)};
const pending=situationTeach('job-a',12);
S.job='job-b';complete(session);await pending;
assert.equal(SITUATION.session,null);assert.equal(REC.steps[0].uid,'original');
assert.equal(calls.at(-1).url,'/api/situations/teaching/teach-a/cancel');
''')


def test_late_begin_response_never_replaces_new_phone_or_draft():
    run_situation(r'''
let complete;post=(url,payload)=>{calls.push({url,payload});if(url.endsWith('/cancel'))return Promise.resolve({state:'cancelled'});return new Promise(resolve=>complete=resolve)};
const pending=situationTeach('job-a',12);S.active='phone-b';complete(session);await pending;
assert.equal(REC.steps[0].uid,'original');assert.equal(REC.situationSession,undefined);
assert.equal(calls.at(-1).url,'/api/situations/teaching/teach-a/cancel');
''')


def test_pause_while_gesture_completes_does_not_drop_recorded_action():
    run_situation(r'''
await situationTeach('job-a',12);let complete,notes=0;recNote=()=>{notes++};syncRoute=()=>null;
post=(url,payload)=>new Promise(resolve=>complete=()=>resolve({command_id:payload.command_id,status:'completed',session_id:'teach-a',action:payload.action}));
const pending=act({type:'key',name:'back'});REC.on=false;complete();await pending;
assert.equal(notes,1);assert.equal(REC.on,false);
''', ['screen.js'])


def test_refresh_records_confirmed_gesture_once_even_when_recording_paused():
    run_situation(r'''
await situationTeach('job-a',12);
post=async()=>{throw Error('response lost')};
await assert.rejects(()=>situationActionRoute('phone-a',{type:'key',name:'back'}));
const pending=structured(SITUATION.pendingAction);
REC.on=false;
recNote=action=>{if(REC.on)REC.steps.push({kind:'key',args:{name:action.name}})};
api=async()=>({...session,receipts:[{...pending,status:'completed',session_id:'teach-a'}]});
await situationRefresh();
assert.equal(REC.steps.length,1,'confirmed physical gesture was lost from the saved solution');
assert.equal(REC.steps[0].args.name,'back');assert.equal(REC.on,false);
assert.equal(SITUATION.pendingAction,null);
await situationRefresh();assert.equal(REC.steps.length,1,'refresh must not duplicate the gesture');
''')


def test_refresh_on_another_phone_retains_pending_gesture_for_its_owner():
    run_situation(r'''
await situationTeach('job-a',12);
post=async()=>{throw Error('response lost')};
await assert.rejects(()=>situationActionRoute('phone-a',{type:'key',name:'back'}));
const pending=structured(SITUATION.pendingAction);let recordedOn=[];
recNote=()=>recordedOn.push(S.active);
api=async()=>({...session,receipts:[{...pending,status:'completed',session_id:'teach-a'}]});
S.active='phone-b';await situationRefresh();
assert.equal(recordedOn.length,0);assert(SITUATION.pendingAction,'confirmation was dropped on a different phone');
S.active='phone-a';await situationRefresh();
assert.deepEqual(recordedOn,['phone-a']);assert.equal(SITUATION.pendingAction,null);
''')


def test_late_restore_does_not_replace_new_phone_or_draft():
    run_situation(r'''
storage.set(SITUATION_KEY,JSON.stringify({id:'teach-a',steps:[{id:1,kind:'swipe',args:{}}],params:{},form:{scope:'scenario'}}));
let complete;api=()=>new Promise(resolve=>complete=resolve);
const restoring=situationRestore();
const newDraft=[{id:1,uid:'new-draft',kind:'sleep',args:{seconds:2}}];
REC.steps=newDraft;S.active='phone-b';
complete(structured(session));await restoring;
assert.equal(REC.steps,newDraft);assert.equal(S.active,'phone-b');
assert.equal(SITUATION.session,null);assert(storage.has(SITUATION_KEY));
''')


def test_late_restore_preserves_in_place_draft_edits_and_original_stash():
    run_situation(r'''
storage.set(SITUATION_KEY,JSON.stringify({id:'teach-a',steps:[{id:1,kind:'swipe',args:{}}],params:{},
  form:{scope:'scenario'},stash:{steps:[{id:7,uid:'obsolete-stash',kind:'sleep',args:{seconds:4}}],params:{}}}));
let complete;api=()=>new Promise(resolve=>complete=resolve);
const original=REC.steps,restoring=situationRestore();
REC.steps.push({id:8,uid:'new-in-place',kind:'sleep',args:{seconds:2}});
REC.params={delay:{default:2}};
complete(structured(session));await restoring;
assert.equal(REC.steps,original);assert.equal(REC.steps[1].uid,'new-in-place');
assert.equal(REC.params.delay.default,2);assert.equal(REC.stash,undefined);
assert.equal(SITUATION.session,null);assert(storage.has(SITUATION_KEY));
''')


def test_late_begin_preserves_in_place_draft_edits_and_releases_server_lease():
    run_situation(r'''
let complete;post=(url,payload)=>{calls.push({url,payload});if(url.endsWith('/cancel'))return Promise.resolve({state:'cancelled'});return new Promise(resolve=>complete=resolve)};
const original=REC.steps,beginning=situationTeach('job-a',12);
REC.steps[0].args.seconds=9;REC.steps.push({id:8,kind:'sleep',args:{seconds:2}});
complete(structured(session));await beginning;
assert.equal(REC.steps,original);assert.equal(REC.steps[0].args.seconds,9);assert.equal(REC.steps.length,2);
assert.equal(SITUATION.session,null);assert.equal(calls.at(-1).url,'/api/situations/teaching/teach-a/cancel');
''')


def test_save_ack_does_not_close_new_modal_or_implicitly_continue_after_leaving_form():
    run_situation(r'''
await situationTeach('job-a',12);REC.steps=[{kind:'key',args:{name:'back'}}];let complete,closes=0,continues=0;
closeModal=()=>closes++;
post=(url,payload)=>{if(url.endsWith('/finish'))return new Promise(resolve=>complete=()=>resolve({saved:true,rule:{id:'r'},session:{...session,state:'saved'}}));continues++;return Promise.resolve({continued:true})};
const pending=situationFinish({scope:'scenario',when:{any:[{all:[{text:'Настройки'}]}]},expected:{package:'com.demo',any:[{all:[{text:'Готово'}]}]}});
nodes.set('situationForm',{other:true});complete();await pending;
assert.equal(closes,0);assert.equal(continues,0);assert.equal(SITUATION.phase,'saved');
''')


def test_reload_restores_teaching_owner_draft_and_same_resume_command():
    run_situation(r'''
storage.set('farm.situation.teaching',JSON.stringify({id:'teach-a',steps:[{id:1,kind:'swipe',args:{x1:.5,y1:.8,x2:.5,y2:.2}}],params:{},form:{scope:'application'},continueCommand:'continue-original',stash:{steps:[{id:7,uid:'original',kind:'sleep',args:{seconds:4}}],params:{},edit:{key:'original'}}}));
api=async()=>({...session,state:'saved'});await situationRestore();assert.equal(REC.situationSession,'teach-a');assert.equal(REC.steps[0].kind,'swipe');
post=async(url,payload)=>{assert.equal(payload.command_id,'continue-original');return {continued:true}};
await situationContinue();assert.equal(REC.steps[0].uid,'original');assert.equal(REC.edit.key,'original');
''')


def test_reopen_cancel_restores_original_crop_and_keeps_teaching_crop():
    run_situation(r'''
REC.steps[0].crop='original-crop-bytes';await situationTeach('job-a',12);
REC.steps=[{id:1,kind:'click',selector:{call:'click',args:'text="Открыть"'},crop:'teaching-crop-bytes'}];situationRemember();
SITUATION.session=null;REC.stash=null;REC.steps=[];
api=async()=>session;await situationRestore();assert.equal(REC.steps[0].crop,'teaching-crop-bytes');
post=async()=>({state:'cancelled'});await situationCancel();assert.equal(REC.steps[0].crop,'original-crop-bytes');
''')


def test_storage_failure_does_not_replace_original_draft_or_leave_hidden_lease():
    run_situation(r'''
REC.steps[0].crop='must-survive';localStorage.setItem=()=>{throw Error('quota')};
post=async(url,payload)=>{calls.push({url,payload});return url.endsWith('/cancel')?{state:'cancelled'}:session};
await situationTeach('job-a',12);assert.equal(REC.steps[0].crop,'must-survive');
assert.equal(REC.situationSession,null);assert.equal(calls.at(-1).url,'/api/situations/teaching/teach-a/cancel');
''')


def test_rule_mutations_use_own_revision_and_preserve_scope():
    run_situation(r'''
SITUATION.rules=[{id:'rule-a',scope:'application',scenario:'',package:'com.demo',revision:'rule-v2',name:'Правило',enabled:true,steps:[{kind:'key',args:{name:'back'}}]}];
api=async(url,options)=>{calls.push({url,options});return {saved:true,rule:{...SITUATION.rules[0],enabled:false,revision:'rule-v3'}}};
situationRulesLoad=async()=>{};
await situationRuleToggle('rule-a');
const body=JSON.parse(calls.at(-1).options.body);assert.equal(body.expected_revision,'rule-v2');
assert.equal(body.rule.scope,'application');assert.equal(body.rule.enabled,false);
await situationRuleDelete('rule-a',true);assert(calls.at(-1).url.includes('expected_revision=rule-v3'));
assert(calls.at(-1).url.includes('scope=application'));
''')


def test_scope_move_clears_step_uid_but_preserves_original_owner():
    run_situation(r'''
const old={id:'rule-a',scope:'scenario',scenario:'story-a',step_uid:'11111111111111111111111111111111',revision:'rev-a'};
api=async(url,options)=>{calls.push({url,options});return {rule:JSON.parse(options.body).rule}};
await situationRuleUpdate(old,{...old,scope:'application'});const body=JSON.parse(calls.at(-1).options.body);
assert.equal(body.scenario,'story-a');assert.equal(body.rule.scenario,'');assert.equal(body.rule.step_uid,'');
''')


def test_scope_radio_works_with_browser_named_form_properties():
    run_situation(r'''
await situationTeach('job-a',12);situationReviewRender();
const html=node('mBody').innerHTML;
const input=html.match(/<input[^>]*value="application"[^>]*>/)[0];
const handler=input.match(/onchange="([^"]+)"/)[1];
const namedProperties={situationScope:{value:'application'},situationScopeChoice:{value:'application'}};
const dispatch=Function('form','with(form){'+handler+'}');
dispatch.call({value:'application'},namedProperties);
assert.equal(SITUATION.form.scope,'application');
''')


def test_rule_edit_keeps_selected_owner_when_background_list_context_changes():
    run_situation(r'''
REC.edit={key:'story-a',meta:{name:'Исходный сюжет'}};
SITUATION.context={scenario:'story-a',package:'com.demo',hostId:'recSituations'};
SITUATION.rules=[{id:'rule-a',scope:'application',scenario:'',package:'com.demo',step_uid:'',revision:'rev-a',name:'Обход',steps:[{kind:'key',args:{name:'back'}}],when:{any:[{all:[{text:'Настройки'}]}]},expected:{package:'com.demo',any:[{all:[{text:'Готово'}]}]}}];
recAdopt=step=>({...step,id:1});situationRulesLoad=async()=>{};
situationRuleEdit('rule-a');SITUATION.context={scenario:'',package:'',hostId:'recSituations'};
SITUATION.form.scope='scenario';api=async(url,options)=>{calls.push({url,options});return {saved:true,rule:JSON.parse(options.body).rule}};
await situationFinish();const body=JSON.parse(calls.find(c=>c.options?.method==='PUT').options.body);
assert.equal(body.scenario,'story-a');assert.equal(body.rule.scenario,'story-a');assert.equal(REC.edit.key,'story-a');assert.equal(REC.steps[0].uid,'original');
''')


def test_capture_error_and_network_uncertainty_keep_command_for_server_recovery():
    run_situation(r'''
const ids=[];let attempt=0;
post=async(url,payload)=>{ids.push(payload.command_id);if(++attempt===1){const error=Error('capture failed');error.status=409;throw error}return session};
await situationTeach('job-a',12);await situationTeach('job-a',12);assert.equal(ids[0],ids[1]);
''')
    run_situation(r'''
const ids=[];let attempt=0;
post=async(url,payload)=>{ids.push(payload.command_id);if(++attempt===1)throw Error('network unknown');return session};
await situationTeach('job-a',12);await situationTeach('job-a',12);assert.equal(ids[0],ids[1]);
''')


def test_rule_edit_rebuilds_loop_parent_from_recipe_span():
    run_js(['recorder.js','blocks.js','steptools.js','situations.js'], r'''
recRender=()=>{};recSync=()=>{};recSave=()=>{};recOpen=()=>{};recBanner=()=>{};
REC.steps=[{id:7,uid:'11111111111111111111111111111111',kind:'sleep',args:{seconds:4}}];REC.edit={key:'story-a',meta:{}};REC.params={};
SITUATION.context={scenario:'story-a',package:'com.demo',hostId:'recSituations'};
SITUATION.rules=[{id:'rule-a',scope:'application',scenario:'',package:'com.demo',name:'Обход',steps:[{kind:'loop',args:{span:1,times:2}},{kind:'key',args:{name:'back'}}]}];
situationRuleEdit('rule-a');assert.equal(REC.steps[1].parent,REC.steps[0].id);assert.equal(recPayload({}).steps[0].args.span,1);
await situationCancel();assert.equal(REC.steps[0].uid,'11111111111111111111111111111111');assert.equal(REC.edit.key,'story-a');
''')


def test_call_wait_and_portable_crop_are_saved_without_replaying_steps():
    run_situation(r'''
await situationTeach('job-a',12);REC.steps=[{kind:'call',args:{scenario:'child'}},{kind:'wait',args:{timeout:5},any:['text="Готово"']}];
recPayload=()=>({steps:[{kind:'click',selector:{call:'click',args:'text="Открыть"'},crop:'01_click.png'},...REC.steps],assets:{'01_click.png':'portable-png'},screen_width:1080});
post=async(url,payload)=>{calls.push({url,payload});if(url.endsWith('/finish'))return {saved:true,rule:{id:'r'},session:{...session,state:'saved'}};if(url.endsWith('/continue'))return {continued:true};throw Error('must not replay')};
await situationFinish({scope:'application',when:{any:[{all:[{text:'Настройки'}]}]},expected:{package:'com.demo',any:[{all:[{text:'Готово'}]}]}});
const saved=calls.find(c=>c.url.endsWith('/finish')).payload;assert.equal(saved.steps[0].crop,'01_click.png');assert.equal(saved.assets['01_click.png'],'portable-png');assert.equal(saved.screen_width,1080);
assert.deepEqual(saved.steps.slice(1).map(s=>s.kind),['call','wait']);assert(!calls.some(c=>c.url.endsWith('/actions')));
''')


def test_new_branch_asks_for_unknown_screen_without_changing_legacy_recipe():
    run_js(['recorder.js','blocks.js','steptools.js'], r'''
recRender=()=>{};recSync=()=>{};recSave=()=>{};store={get:()=>true};REC.dump={screenshot:'data:fixture'};recBranchArm=async()=>({name:'Каталог',any:['text="Каталог"'],run:''});
REC.steps=[];await recBranchHere();assert.equal(REC.steps[0].args.on_unknown,'ask');assert.equal(REC.steps[0].args.strict,true);
REC.steps.push({id:9,kind:'branch',args:{name:'Legacy'},arms:[{name:'Main',any:['text="Main"'],run:''}]});
recPayload({});assert.equal(REC.steps[1].args.on_unknown,undefined);
recBranchPolicy(9,'fail');assert.equal(REC.steps[1].args.on_unknown,'fail');assert.equal(REC.steps[1].args.strict,true);
''')


def test_uid_round_trip_and_copy_keep_rule_binding_distinct():
    run_js(['recorder.js','blocks.js','steptools.js'], r'''
recRender=()=>{};recSync=()=>{};recSave=()=>{};recGuessPackage=()=>'';
REC.steps=[];REC.nextId=1;REC.params={};REC.situations=[{id:'rule-a',scope:'scenario',step_uid:'11111111111111111111111111111111'}];
const original=recPush({kind:'sleep',args:{seconds:1},uid:'11111111111111111111111111111111'});
assert.equal(original.uid,'11111111111111111111111111111111');
const duplicate=stCopyOf(original);assert.notEqual(duplicate.uid,original.uid);assert(/^[a-f0-9]{32}$/.test(duplicate.uid));
const body=recPayload({});assert.equal(body.steps[0].uid,original.uid);assert.equal(body.situations[0].step_uid,original.uid);
const adopted=recAdopt(body.steps[0],{});assert.equal(adopted.uid,original.uid);
recStash();REC.situations=[];recUnstash();assert.equal(REC.situations[0].id,'rule-a');
''')


def test_bound_step_cannot_be_deleted_until_its_rule_is_explicitly_removed():
    run_js(['recorder.js','blocks.js','steptools.js'], r'''
recRender=()=>{};recSync=()=>{};recSave=()=>{};
REC.steps=[{id:1,uid:'11111111111111111111111111111111',kind:'sleep',args:{seconds:1}}];
REC.situations=[{id:'rule-a',scope:'scenario',step_uid:'11111111111111111111111111111111'}];
recDelete(1);assert.equal(REC.steps.length,1);
REC.sel.add(1);recSelDelete();assert.equal(REC.steps.length,1);
REC.situations=[];recDelete(1);assert.equal(REC.steps.length,0);
''')


def test_pending_teaching_has_return_and_cancel_and_restores_draft_on_network_error():
    run_situation(r'''
await situationTeach('job-a',12);
const teachingSteps=REC.steps;
REC.steps.push({id:1,kind:'swipe',args:{}});
S.active='other-phone';recOpen=()=>{};
situationPending();
assert(node('mActs').innerHTML.includes('situationPendingAction'));
await situationPendingAction('return');assert.equal(S.active,'phone-a');assert.equal(REC.steps,teachingSteps);
situationPending();post=async()=>{throw Error('offline')};
await situationPendingAction('cancel');
assert.equal(situationActive(),false);assert.equal(REC.situationSession,null);
assert.equal(REC.steps[0].uid,'original');assert.equal(SITUATION.orphanSession.id,'teach-a');
assert(JSON.parse(storage.get(SITUATION_KEY)).abandoned);
''')


def test_remote_teaching_conflict_offers_explicit_cancel_without_claiming_recording():
    run_situation(r'''
post=async(url,payload)=>{calls.push({url,payload});if(url==='/api/situations/teaching'){const e=Error('active elsewhere');e.status=409;throw e;}throw Error('unexpected write')};
api=async()=>({session:{id:'remote',serial:'phone-a',job_id:'job-a',held_at:12,state:'open'}});
const original=REC.steps;
await situationTeach('job-a',12);
assert.equal(SITUATION.session,null);assert.equal(REC.steps,original);
assert(node('mActs').innerHTML.includes('situationCancelRemote'));
assert.equal(calls.filter(c=>c.url.endsWith('/cancel')).length,0,'lookup cancelled another browser without a click');
// An explicit cancellation starts a fresh session; no remote gestures are replayed.
post=async(url,payload)=>{calls.push({url,payload});return url.endsWith('/cancel')?{state:'cancelled'}:structured(session)};
await situationCancelRemote({disabled:false});
assert.equal(calls.filter(c=>c.url.endsWith('/remote/cancel')).length,1);
assert.equal(SITUATION.session.id,'teach-a');assert.equal(REC.steps.length,0);
''')
