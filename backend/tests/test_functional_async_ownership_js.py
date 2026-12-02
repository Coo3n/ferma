"""Deferred transports exercise recorder ownership and schedule refresh ordering."""
import pytest
from test_mode_regressions_js import run_js as run_mode_js


def run_js(files, body):
    # Exercise the production reservation helper with browser capabilities;
    # transport fixtures below return the current durable command contract.
    if 'steptools.js' in files:
        files = [*files, 'rundialog.js']
    setup = r'''
let commandSequence=0;
store={get:(key,fallback)=>storage.has(key)?JSON.parse(storage.get(key)):fallback,
 set:(key,value)=>storage.set(key,JSON.stringify(value))};
navigator={locks:{request:async(key,callback)=>callback()}};
crypto={randomUUID:()=>`00000000-0000-4000-8000-${String(++commandSequence).padStart(12,'0')}`};
function runReceipt(data,id='accepted'){
 return {ok:true,command_id:data.command_id,batch:'fixture-batch',
 jobs:[{id,batch:'fixture-batch',serial:data.serials?.[0],scenario_key:data.scenario,status:'queued'}]};
}
async function flushRun(){for(let i=0;i<16;i++)await Promise.resolve();}
'''
    return run_mode_js(files, body, setup)

def test_teach_response_does_not_destroy_next_teach():
    run_js(['recorder.js'], r'''
recPayload=()=>({steps:[]});recMeta=()=>({});recBanner=()=>{};recRender=()=>{};recSync=()=>{};recUnstash=()=>false;loadScenarios=async()=>{};
document.querySelector=()=>({value:'0'});node('teachKey').value='first';node('teachName').value='First';
REC.teach={candidates:[{selector:{text:'Close'}}],package:'app.first',resume:'job-first'};
let resolve;post=()=>new Promise(r=>resolve=r);const resumed=[];decideJob=async id=>{resumed.push(id);return true};
const pending=recTeachSubmit();
const next={candidates:[{selector:{text:'Other'}}],package:'app.second',resume:'job-second'};
REC.teach=next;resolve({});await pending;
assert.equal(REC.teach,next,'old save cleared new teaching session');
assert.equal(resumed.length,0,'old save resumed a different job');
''')


def test_recorder_start_does_not_retarget_after_validation():
    run_js(['recorder.js','blocks.js','steptools.js'],r'''
blockEmptyCheck=()=>true;let resolve;recValidate=()=>new Promise(r=>resolve=r);
stEnsureSaved=async()=>true;stRunRenderStatus=()=>{};stRunPoll=()=>{};
REC.edit={key:'first'};REC.steps=[{id:1,kind:'sleep',args:{seconds:1}}];REC.runOpen=true;node('runFrom').value='0';S.active='phone-a';const calls=[];
post=async(url,data)=>{calls.push({url,data});return {jobs:[{id:'fake'}]}};
const pending=recRunGo();REC.edit={key:'second'};S.active='phone-b';resolve({ok:true});await pending;
assert.equal(calls.length,0,'old validation started new editor/phone: '+JSON.stringify(calls));
''')


def test_schedule_old_poll_does_not_revert_latest():
    run_js(['schedule.js'],r'''
const reads=[];api=()=>new Promise(resolve=>reads.push(resolve));renderSchedules=()=>{};
const old=loadSchedules(),fresh=loadSchedules();
reads[1]([{id:'s',enabled:false}]);await fresh;reads[0]([{id:'s',enabled:true}]);await old;
assert.equal(SCH.items[0].enabled,false,'late poll revived stale enabled status');
''')



@pytest.mark.parametrize('change', ['editor', 'phone', 'steps', 'exit'])
def test_pending_recorder_validation_cannot_launch_changed_context(change):
    run_js(['recorder.js', 'blocks.js', 'steptools.js'], r'''
recRender=()=>{};recSync=()=>{};stRenderIssues=()=>{};stRunPaint=()=>{};
stRunRenderStatus=()=>{};stRunPoll=()=>{};blockEmptyCheck=()=>true;stSyncButtons=()=>{};loadScenarios=async()=>{};
REC.steps=[{id:1,kind:'sleep',args:{seconds:1}}];REC.edit={key:'first',meta:{name:'First'}};
REC.runOpen=true;node('runFrom').value='0';REC.savedSig=stCurSig();
const calls=[];let release;
post=(url,data)=>{calls.push({url,data});if(url==='/api/recorder/validate')return new Promise(r=>release=r);return Promise.resolve({jobs:[{id:'fake'}]})};
const pending=recRunGo();
''' + {
        'editor': "REC.edit={key:'second',meta:{name:'Second'}};",
        'phone': "S.active='phone-b';",
        'steps': "REC.steps[0].args.seconds=9;",
        'exit': "S.view='fleet';",
    }[change] + r'''
release({ok:true,errors:[],warnings:[]});await pending;
assert.equal(calls.length,1,'stale validation must not save or launch a changed editor');
assert.equal(REC.run,null);assert.equal(REC.runStarting,false);
''')


def test_pending_autosave_preserves_new_editor_and_draft():
    run_js(['recorder.js', 'blocks.js', 'steptools.js'], r'''
REC.steps=[{id:1,kind:'sleep',args:{seconds:1}}];REC.edit={key:'first',meta:{name:'First'}};
let release;post=()=>new Promise(r=>release=r);loadScenarios=async()=>{};stSyncButtons=()=>{};
const pending=stEnsureSaved();
REC.edit={key:'second',meta:{name:'Second'}};REC.steps=[{id:2,kind:'sleep',args:{seconds:9}}];
REC.savedSig='second signature';const base={steps:['second']};REC.base=base;
storage.set(recDraftKey(),'second draft');release({});
assert.equal(await pending,false,'a save of the previous editor cannot authorize launch');
assert.equal(REC.savedSig,'second signature');assert.equal(REC.base,base);
assert.equal(storage.get(recDraftKey()),'second draft','old save removed the next editor draft');
''')


def test_current_recorder_validation_and_draft_run_still_complete():
    run_js(['recorder.js', 'blocks.js', 'steptools.js'], r'''
REC.steps=[{id:1,kind:'sleep',args:{seconds:1}}];REC.edit={key:'first',meta:{name:'First'}};REC.runOpen=true;node('runFrom').value='0';
blockEmptyCheck=()=>true;stRenderIssues=()=>{};stRunPaint=()=>{};stRunRenderStatus=()=>{};stRunPoll=()=>{};stSyncButtons=()=>{};loadScenarios=async()=>{};
const calls=[];post=async(url,data)=>{calls.push({url,data});return url==='/api/recorder/validate'?{ok:true,errors:[],warnings:[]}:runReceipt(data)};
await recRunGo();assert.deepEqual(calls.map(x=>x.url),['/api/recorder/validate','/api/run']);
assert.equal(calls[1].data.draft_recipe.meta.name,'First');assert.ok(!('scenario' in calls[1].data));assert.deepEqual(calls[1].data.serials,['phone-a']);assert.equal(REC.run.id,'accepted');
''')


@pytest.mark.parametrize('change', ['next', 'exit', 'modal', 'input', 'duplicate', 'current'])
def test_teach_save_only_completes_its_own_session(change):
    run_js(['recorder.js'], r'''
recPayload=()=>({steps:[]});recMeta=()=>({});recBanner=()=>{};recRender=()=>{};recSync=()=>{};loadScenarios=async()=>{};
document.querySelector=()=>({value:'0'});node('teachKey').value='first';node('teachName').value='First';
REC.teach={candidates:[{selector:{text:'Close'}}],package:'app.first',resume:'job-first'};
const calls=[],resumed=[];let restored=0,closed=0;
recUnstash=()=>{restored++;return false};closeModal=()=>closed++;
post=()=>new Promise(r=>calls.push(r));decideJob=async id=>{resumed.push(id);return true};
const pending=recTeachSubmit();let next=null;
''' + {
        'next': "next={resume:'job-second'};REC.teach=next;",
        'exit': "REC.teach=null;",
        'modal': "nodes.set('recTeachDialogForm',{});",
        'input': "node('teachName').value='Newer name';",
        'duplicate': "const duplicate=recTeachSubmit();assert.equal(calls.length,1,'duplicate teaching save sent twice');",
        'current': '',
    }[change] + r'''
calls[0]({});await pending;
''' + (r'''
assert.equal(REC.teach,null);assert.equal(restored,1);assert.equal(closed,1);assert.deepEqual(resumed,['job-first']);
''' if change in ('current', 'duplicate') else r'''
assert.equal(restored,0,'old save restored a different editor');assert.equal(closed,0,'old save closed a different modal');assert.equal(resumed.length,0,'old save resumed a different job');
''' + ("assert.equal(REC.teach,next);" if change == 'next' else '')))


def test_schedule_mutation_invalidates_old_list_and_plan_reads():
    run_js(['schedule.js'], r'''
const reads=[];api=url=>new Promise(resolve=>reads.push({url,resolve}));renderSchedules=()=>{};setHTML=()=>{};schPlanHtml=()=>'';
SCH.items=[{id:'s',enabled:true}];SCH.open.add('s');SCH.plans.s={enabled:true};
const old=loadSchedules(),oldPlan=schLoadPlan('s');let release;
post=()=>new Promise(resolve=>release=resolve);const pending=schToggle('s',{checked:false});
release({enabled:false});await Promise.resolve();
const fresh=reads.findLast(x=>x.url==='/api/schedules');fresh.resolve([{id:'s',enabled:false}]);
await pending;reads[0].resolve([{id:'s',enabled:true}]);reads[1].resolve({enabled:true});await Promise.all([old,oldPlan]);
assert.equal(SCH.items[0].enabled,false);
const freshPlan=reads.findLast(x=>x.url.endsWith('/plan'));freshPlan.resolve({enabled:false});await Promise.resolve();
assert.equal(SCH.plans.s.enabled,false);
''')


RUN_PANEL_SETUP = r'''
REC.steps=Array.from({length:6},(_,i)=>({id:i+1,kind:'sleep',args:{seconds:1}}));
REC.edit={key:'fixture',meta:{name:'Fixture'}};REC.savedSig=stCurSig();
blockEmptyCheck=()=>true;recIcon=()=>'';recLabel=()=> 'step';
stRenderIssues=()=>{};stRunPaint=()=>{};stRunRenderStatus=()=>{};stRunPoll=()=>{};stSyncButtons=()=>{};loadScenarios=async()=>{};
const panel=node('recRun');panel.setAttribute=()=>{};
Object.defineProperty(panel,'innerHTML',{set(html){
  for(const id of ['runFrom','runOnly','runShots']){
    nodes.delete(id);
    if(html){const control=node(id);control.value='0';control.checked=id==='runShots';control.selectedOptions=[];}
  }
}});
$=id=>nodes.get(id)||null;
const calls=[];let release;
post=(url,data)=>{calls.push({url,data});if(url==='/api/recorder/validate')return new Promise(r=>release=r);return Promise.resolve(runReceipt(data))};
'''


@pytest.mark.parametrize('change', ['close', 'close_reopen', 'from', 'only', 'speed', 'shots'])
def test_pending_step_run_cannot_expand_or_change_scope(change):
    run_js(['recorder.js', 'blocks.js', 'steptools.js'], RUN_PANEL_SETUP + r'''
recRunOpen();$('runFrom').value='5';$('runOnly').checked=true;stRunNote();
const pending=recRunGo();
''' + {
        'close': 'recRunClose();',
        'close_reopen': "recRunClose();recRunOpen();$('runFrom').value='5';$('runOnly').checked=true;",
        'from': "$('runFrom').value='0';stRunNote();",
        'only': "$('runOnly').checked=false;stRunNote();",
        'speed': "stSetSpeed('0.5');",
        'shots': "$('runShots').checked=false;",
    }[change] + r'''
release({ok:true,errors:[],warnings:[]});await pending;
assert.equal(calls.length,1,'changed/closed panel must cancel dispatch, not select a new run scope: '+JSON.stringify(calls));
assert.equal(REC.run,null);assert.equal(REC.runStarting,false);
''')


@pytest.mark.parametrize('mode', ['step', 'whole', 'auto_open'])
def test_unchanged_run_panel_preserves_requested_scope(mode):
    run_js(['recorder.js', 'blocks.js', 'steptools.js'], RUN_PANEL_SETUP + {
        'step': "recRunOpen();$('runFrom').value='5';$('runOnly').checked=true;stSetSpeed('0.5');$('runShots').checked=false;",
        'whole': 'recRunOpen();',
        'auto_open': '',
    }[mode] + r'''
const pending=recRunGo();assert.equal(REC.runOpen,true);
release({ok:true,errors:[],warnings:[]});await pending;
assert.equal(calls.length,2);assert.equal(calls[1].url,'/api/run');
''' + (r'''
assert.equal(calls[1].data.start_step,5);assert.equal(calls[1].data.stop_step,6);
assert.equal(calls[1].data.speed,0.5);assert.equal(calls[1].data.step_shots,false);
''' if mode == 'step' else r'''
assert.equal(calls[1].data.start_step,0);assert.equal(calls[1].data.stop_step,null);
assert.equal(calls[1].data.speed,1);assert.equal(calls[1].data.step_shots,true);
''') + "assert.equal(REC.run.id,'accepted');")


def test_scope_change_after_dispatch_keeps_accepted_job_tracking():
    run_js(['recorder.js', 'blocks.js', 'steptools.js'], RUN_PANEL_SETUP + r'''
recRunOpen();$('runFrom').value='5';$('runOnly').checked=true;
let accept;post=(url,data)=>{calls.push({url,data});return url==='/api/recorder/validate'
 ? Promise.resolve({ok:true,errors:[],warnings:[]}) : new Promise(r=>accept=r)};
const pending=recRunGo();await flushRun();
assert.equal(calls.length,2,'run must already be submitted before changing controls');
recRunClose();accept(runReceipt(calls.find(x=>x.url==='/api/run').data));await pending;
assert.equal(REC.run?.id,'accepted','an already accepted job must still block duplicate launch');
await recRunGo();assert.equal(calls.length,2);
assert.equal(calls[1].data.start_step,5);assert.equal(calls[1].data.stop_step,6);
''')


@pytest.mark.parametrize('edit', ['content', 'steps_replaced', 'other_editor'])
def test_accepted_run_keeps_session_ownership_after_pending_edits(edit):
    run_js(['recorder.js', 'blocks.js', 'steptools.js'], RUN_PANEL_SETUP + r'''
recRunOpen();stHistReset();const originalSignature=stHist.lastSig;
let accept;post=(url,data)=>{calls.push({url,data});if(url==='/api/recorder/validate')return Promise.resolve({ok:true,errors:[],warnings:[]});
 if(url==='/api/run' && calls.filter(x=>x.url==='/api/run').length===1)return new Promise(r=>accept=r);
 return Promise.resolve({jobs:[{id:'duplicate'}]})};
const pending=recRunGo();await flushRun();
assert.equal(calls.filter(x=>x.url==='/api/run').length,1);
''' + {
        'content': 'REC.steps[0].args.seconds=9;stHistNote();',
        'steps_replaced': "REC.steps=REC.steps.map(s=>({...s,args:{seconds:9}}));stHistNote();",
        'other_editor': "REC.edit={key:'other',meta:{name:'Other'}};REC.editRequest++;",
    }[edit] + r'''
accept(runReceipt(calls.find(x=>x.url==='/api/run').data));await pending;
''' + (r'''
assert.equal(REC.run,null,'a different editor must not receive the old run');
''' if edit == 'other_editor' else r'''
const repeat=recRunGo();for(let i=0;i<8;i++)await Promise.resolve();
assert.equal(calls.filter(x=>x.url==='/api/run').length,1,'content edit after acceptance allowed duplicate dispatch');
await repeat;assert.equal(REC.run?.id,'accepted');assert.equal(REC.run.stale,true,'old step results must not color the edited recipe');
assert.equal(REC.run.hSig,originalSignature,'accepted run must retain its submitted history signature');
'''))
