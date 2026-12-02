"""Cold wizard runtimes recover a known draft via GET without redispatching AI."""
import subprocess

import pytest
from _node import require_node
from test_ai_wizard_input_recovery_js import HARNESS, JS

BASE = HARNESS.replace(
    'const ctx={console,sessionStorage,',
    "const ctx={console,crypto:require('crypto').webcrypto,TextEncoder:require('util').TextEncoder,sessionStorage,",
).replace('this.f={W,aiOpen,', 'this.f={W,aiDraft,aiRecoverDraft,aiRecoveryInvalidate,aiOpen,')
BASE = BASE.replace('aiInputDraftSave};', 'aiInputDraftSave,disableHash:()=>{aiDraftScopeHash=async()=>null;}};')

SETUP = r'''
const calls=[],steps=[{kind:'key',args:{name:'home'}}];
let response={state:'completed',connection_current:true,result:{status:'steps',steps}},read;
async function route(path,body){
 calls.push({path,body});
 if(path==='/draft'){
   read=snapshot();
   throw Error('lost response');
 }
 assert(path.startsWith('/drafts/'));
 return {...response,command_id:path.split('/').pop()};
}
async function settle(f){
 for(let i=0;f.W.busy.draft&&i<1000;i++)await new Promise(r=>setTimeout(r,1));
 assert(!f.W.busy.draft,'recovery did not settle');
}
async function initial(){
 const f=fresh(storage,route);f.aiOpen({task:'Открыть настройки',serial:'phoneA'});
 f.aiSelectPhone('phoneB');await f.aiDraft(false);return f;
}
'''

CASES = {
    'superseding_generation_clears_previous_before_hash_fallback': r'''
let f=await initial();const first=calls[0].body.command_id;
f.disableHash();await f.aiDraft(false,true);
assert.equal(calls.length,2);assert.notEqual(calls[1].body.command_id,first);
assert(!snapshot().generation,'failed hash must not leave the previous generation recoverable');
f=fresh(storage,route);f.aiOpen();await settle(f);assert.equal(calls.length,2);
''',
    'superseding_generation_cannot_leave_readable_sticky_old_identity': r'''
let blocked=false;
const sticky={getItem:k=>storage.getItem(k),setItem:(k,v)=>{if(blocked)throw Error('quota');storage.setItem(k,v)},
 removeItem:k=>{if(blocked)throw Error('blocked removal');storage.removeItem(k)}};
const f=fresh(sticky,route);f.aiOpen({task:'Исходная задача'});await f.aiDraft(false);
const old=snapshot().generation.command_id;blocked=true;
await f.aiDraft(false,true);
assert.equal(calls.length,1,'must not send B while A remains the only recoverable identity');
assert.equal(snapshot().generation.command_id,old);
assert(f.W.draftMsg.includes('новая генерация не отправлена'));
''',
    'lost_response_reload': r'''
let f=await initial();const id=calls[0].body.command_id;
assert(read.generation,'descriptor must exist before POST');
assert.equal(read.generation.command_id,id,'descriptor must be stored before POST');
assert.deepEqual(Object.keys(read.generation).sort(),['command_id','scope','version','withAnswers']);
assert.match(read.generation.scope,/^[a-f0-9]{64}$/);
assert(!JSON.stringify(read.generation).includes('Открыть настройки'));
f=fresh(storage,route);f.aiOpen();await settle(f);
assert.equal(calls.length,2);assert.equal(calls[1].path,'/drafts/'+id);
assert.equal(f.W.stage,1);assert.equal(f.W.steps[0].args.name,'home');
assert(!snapshot().generation,'completed result must clear its descriptor');
f=fresh(storage,route);f.aiOpen();await settle(f);assert.equal(calls.length,2);
''',
    'changed_scope': r'''
await initial();const key=[...data.keys()][0],old=snapshot();
for(const patch of [{task:'Другая задача'},{serial:'phoneC'},{name:'Изменено'},
                    {steps:[{kind:'key',args:{name:'back'}}]}]){
 data.set(key,JSON.stringify({...old,...patch}));const f=fresh(storage,route);f.aiOpen();await settle(f);
 assert.equal(calls.length,1,'changed local scope must not fetch or apply');
 assert.notEqual(f.W.steps[0]?.args.name,'home');
}
''',
    'unknown_expired_connection': r'''
await initial();const key=[...data.keys()][0],old=data.get(key);
for(const rec of [{state:'unknown'},{state:'expired'},
 {state:'completed',connection_current:false,result:{status:'steps',steps}}]){
 data.set(key,old);response=rec;const f=fresh(storage,route);f.aiOpen();await settle(f);
 assert.equal(f.W.steps.length,0);assert((f.W.draftMsg||'').length);
 assert.equal(calls.filter(c=>c.path==='/draft').length,1);
 if(rec.state==='expired'||rec.connection_current===false)assert(!snapshot().generation);
}
''',
    'changes_while_fingerprint_is_pending_do_not_dispatch': r'''
const f=fresh(storage,route);f.aiOpen({task:'Исходная задача',serial:'phoneA'});
const pending=f.aiDraft(false);input(f,'Изменено до отправки');await pending;
assert.equal(calls.length,0);assert.equal(f.W.task,'Изменено до отправки');
''',
    'old_steps_remain_but_pending_generation_status_is_visible': r'''
let f=await initial();f.W.steps=[{kind:'key',args:{name:'back'}}];f.aiTouch(true);
await f.aiDraft(false,true);response={state:'unknown'};
f=fresh(storage,route);f.aiOpen();await settle(f);
assert.equal(f.W.steps[0].args.name,'back');assert.equal(f.W.stage,0);
assert(f.W.draftMsg.includes('неизвестен'));
assert.equal(calls.filter(c=>c.path==='/draft').length,2);
''',
    'recovery_transport_failure_and_404_never_redispatch': r'''
await initial();const key=[...data.keys()][0],old=data.get(key);
for(const status of [404,503]){
 data.set(key,old);
 const broken=(path,body)=>{calls.push({path,body});throw Object.assign(Error('no result'),{status})};
 const f=fresh(storage,broken);f.aiOpen();await settle(f);
 assert.equal(f.W.steps.length,0);assert.equal(f.W.draftMsg,'no result');
 assert.equal(calls.filter(c=>c.path==='/draft').length,1);assert(f.W.draftOperation.pending);
}
''',
    'connection_change_during_recovery_never_applies': r'''
await initial();let resolve;
const f=fresh(storage,(path,body)=>{calls.push({path,body});return new Promise(r=>resolve=r)});
f.aiOpen();for(let i=0;!resolve&&i<1000;i++)await new Promise(r=>setTimeout(r,1));
assert(resolve);f.aiRecoveryInvalidate();resolve(response);await settle(f);
assert.equal(f.W.steps.length,0);assert.equal(calls.filter(c=>c.path==='/draft').length,1);
''',
    'close_reopen_and_late_reply': r'''
let f=await initial();f.aiClose();f.aiOpen();await settle(f);
assert.equal(calls.length,2);assert.equal(f.W.steps.length,1);
data.clear();calls.length=0;f=await initial();let resolve;
const delayed=(path,body)=>{calls.push({path,body});return new Promise(r=>resolve=r)};
f=fresh(storage,delayed);f.aiOpen();
for(let i=0;!resolve&&i<1000;i++)await new Promise(r=>setTimeout(r,1));
assert(resolve);f.aiSelectPhone('different');resolve(response);await settle(f);
assert.equal(f.W.steps.length,0);assert.equal(f.W.serial,'different');
''',
    'privacy_invalid_descriptor': r'''
await initial();const key=[...data.keys()][0],old=snapshot();
for(const generation of [{...old.generation,command_id:'../../secret'},
 {...old.generation,scope:'invalid'}, {...old.generation,version:99},
 {...old.generation,withAnswers:'yes'}]){
 data.set(key,JSON.stringify({...old,generation}));const f=fresh(storage,route);f.aiOpen();await settle(f);
 assert.equal(calls.length,1);assert.equal(f.W.task,old.task);
}
data.set(key,JSON.stringify({...old,generation:{...old.generation,key:'credential',tok:{session:12}}}));
const checked=(path,body)=>{assert(!JSON.stringify(snapshot()).includes('credential'));return route(path,body)};
const f=fresh(storage,checked);f.aiOpen();await settle(f);
assert(!JSON.stringify(snapshot()).includes('credential'));
''',
    'storage_failure_degrades_without_blocking': r'''
for(const broken of [{getItem(){throw Error('disabled')},setItem(){throw Error('disabled')},removeItem(){}},
 {getItem(){return null},setItem(){},removeItem(){}}]){
 calls.length=0;
 const f=fresh(broken,async(path,body)=>{calls.push({path,body});throw Error('lost response')});
 f.aiOpen({task:'Не потерять'});await f.aiDraft(false);
 assert.equal(calls.length,1);assert.equal(calls[0].path,'/draft');
 assert(f.W.draftRecoveryWarning.includes('После перезагрузки'));
 assert(f.W.draftOperation.pending,'in-memory GET recovery must remain available');
}
''',
}


@pytest.mark.parametrize('case', CASES)
def test_draft_reload_recovery(case):
    base = BASE
    if case == 'old_steps_remain_but_pending_generation_status_is_visible':
        # Real stage 1 rendering lazily normalizes the expected-result form.
        # Pending recovery must bind before rendering mutates its saved scope.
        base = base.replace('aiRender=()=>{};', "aiRender=()=>{if(W.stage===1&&W.expectedForm===null)W.expectedForm={text:'',package:''};};")
    script = base + SETUP + '\n(async()=>{\n' + CASES[case] + '\n})().catch(e=>{console.error(e);process.exitCode=1});'
    result = subprocess.run([require_node(), '-e', script, str(JS)], capture_output=True, text=True)
    assert result.returncode == 0, result.stdout + result.stderr
