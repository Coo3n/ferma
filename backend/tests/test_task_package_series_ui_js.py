"""Series pauses preserve exact scope and recover unknown commands through GET only."""
from pathlib import Path
import subprocess
import pytest
from _node import require_node

HARNESS = r'''
const fs=require('fs'),vm=require('vm'),assert=require('assert/strict');
const nodes={tpRoot:{innerHTML:''},mTitle:{},mBody:{},mActs:{},modal:{classList:{contains:()=>true}}};
const storage=new Map(),reads=[],writes=[];let uid=0,mode='ok',held;
const pid='a'.repeat(32),scope={package_id:pid,batch:'batch-A',serial:'PHONE-A',bundle_revision:'bundle-A'};
const guard={scope,generation:1,state:'paused',reason:'repeat_failure',confirmed_failure_count:3,parked_count:197,last_job_id:'failed-3',device_name:'Телефон A',can_continue:true,blocked_reason:''};
const pkg={package_id:pid,manifest_revision:'revision-A',scenario:'demo',failure_pause:{version:1,same_failure_limit:3},series:[guard],cancelled:false,can_start:false,can_retry:false,rows:[{row_id:'r1',line:2,serial:'PHONE-A',status:'parked',attempts:[{job_id:'queued-4'}]}]};
let serverPackage=pkg,receipt={status:'not_found'};
const c={window:{},console,S:{view:'jobs',devices:[],scenarios:[{key:'demo',name:'Demo',params:{}}]},$:id=>nodes[id],esc:v=>String(v??'').replace(/</g,'&lt;'),
 crypto:{randomUUID:()=>`command-${++uid}`},sessionStorage:{getItem:k=>storage.get(k)||null,setItem:(k,v)=>storage.set(k,v),removeItem:k=>storage.delete(k)},
 modalSheet(){},openModal(){},
 api:async url=>{reads.push(url);if(url.includes('/series-commands/'))return receipt;return serverPackage},
 post:async(url,data)=>{writes.push({url,data:structuredClone(data)});if(mode==='held')return new Promise(r=>held=r);if(mode==='lost')throw Error('Соединение прервано');if(mode==='rejected')throw Object.assign(Error('Поколение изменилось'),{status:409,command_consumed:false});return response(data)}};
function response(data){return {package_id:pid,manifest_revision:'revision-A',scope:data.scope,generation:data.expected_generation,job_ids:['queued-4','queued-5']}}
vm.createContext(c);vm.runInContext(fs.readFileSync(process.argv[1],'utf8'),c);c.tpLoadAssets=()=>{};
function show(data=pkg){c.tpOpen('demo');const s=c.window.TP;c.tpHydratePackage(s,data);serverPackage=data;c.tpRender();return s}
'''

CASES = {
'policy_render_and_cancelled': r'''
let state=show();assert.equal(c.tpStatus('parked'),'На паузе');assert(c.tpCanCancel(pkg));
assert(nodes.tpRoot.innerHTML.includes('197 заданий ещё не начинались'));
assert(nodes.tpRoot.innerHTML.includes('Ошибка повторилась 3 раза'));
assert(nodes.tpRoot.innerHTML.includes('failed-3'));
assert(nodes.mActs.innerHTML.includes('Продолжить оставшиеся 197'));
assert(nodes.mActs.innerHTML.includes('Остановить весь пакет'));
assert.equal((nodes.mActs.innerHTML.match(/class="[^"]*primary/g)||[]).length,1);
show({...pkg,series:[{...guard,reason:'restart',confirmed_failure_count:0}]});
assert(!nodes.tpRoot.innerHTML.includes('Ошибка повторилась'),'restart is not evidence of three failures');
show({...pkg,series:[{...guard,can_continue:false,blocked_reason:'Сохранённая версия недоступна'}]});
assert(nodes.tpRoot.innerHTML.includes('Сохранённая версия недоступна'));
assert(!nodes.mActs.innerHTML.includes('Продолжить оставшиеся'));
show({...pkg,cancelled:true,rows:[{...pkg.rows[0],status:'cancelled'}]});
assert(!nodes.mActs.innerHTML.includes('Продолжить оставшиеся'));
show({...pkg,failure_pause:null,series:[]});assert(!nodes.tpRoot.innerHTML.includes('tp-series-pause'));
c.tpOpen('demo');state=c.window.TP;assert.equal(state.failure_pause,false);
state.preview={valid:true,preview_id:'preview',preview_revision:'preview-rev',rows:[{row_id:'r1',errors:[]}]};state.trial='r1';
c.tpFailurePauseSet(true);assert(state.failure_pause);state.requirements={apps:[]};
mode='lost';await c.tpCommand('accept');assert.deepEqual(writes.at(-1).data.failure_pause,{version:1,same_failure_limit:3});
storage.clear();c.tpOpen('demo');state=c.window.TP;state.preview={valid:true,preview_id:'preview',preview_revision:'preview-rev',rows:[{row_id:'r1',errors:[]}]};state.trial='r1';
await c.tpCommand('accept');assert(!Object.hasOwn(writes.at(-1).data,'failure_pause'));
''',
'scope_recovery_and_generation': r'''
let state=show(),chosen=c.tpSeriesSelected(state);assert(chosen);
// Render-token mismatch (generation or selected scope changed) never submits.
state.package={...pkg,series:[{...guard,generation:2}]};await c.tpSeriesContinue(chosen);assert.equal(writes.length,0);
state=show();chosen=c.tpSeriesSelected(state);mode='held';const submitting=c.tpSeriesContinue(chosen);await Promise.resolve();
await c.tpSeriesContinue(chosen);assert.equal(writes.length,1);
assert.deepEqual(writes[0].data.scope,scope);assert.equal(writes[0].data.expected_generation,1);
assert.equal(storage.size,1,'identity must exist before POST');
held(response(writes[0].data));await submitting;assert.equal(state.pending,null);assert.equal(storage.size,0);
state=show();mode='lost';await c.tpSeriesContinue(c.tpSeriesSelected(state));const command=writes.at(-1).data.command_id;
assert(state.pending);assert.equal(c.tpPendingRead().payload.command_id,command);
const before=writes.length;c.tpOpen('demo');state=c.window.TP;await c.tpResume();
assert.equal(writes.length,before,'reopen/lookup must not replay POST');assert(state.pending,'not_found is not rejection');
receipt={status:'accepted',response:{...response(state.pending.payload),scope:{...scope,serial:'OTHER'}}};await c.tpResume();assert(state.pending,'foreign receipt cannot clear pending');
receipt={status:'accepted',response:response(state.pending.payload)};
serverPackage={...pkg,series:[{...guard,generation:3,reason:'restart',confirmed_failure_count:0}]};
await c.tpResume();assert.equal(writes.length,before);assert.equal(state.pending,null);assert.equal(state.package.series[0].generation,3);
assert(nodes.tpRoot.innerHTML.includes('Продолжение приостановлено'));
assert(nodes.mActs.innerHTML.includes('Продолжить оставшиеся 197'),'old receipt must not hide current pause');
// A definitive unconsumed rejection is editable; stale async owner never paints the new modal.
mode='rejected';await c.tpSeriesContinue(c.tpSeriesSelected(state));assert.equal(state.pending,null);assert.equal(storage.size,0);assert(state.error.includes('Поколение'));
state=show();mode='held';const old=state,late=c.tpSeriesContinue(c.tpSeriesSelected(state));await Promise.resolve();
c.tpOpen('demo');const newer=c.window.TP;held(response(old.pending.payload));await late;assert.equal(c.window.TP,newer);assert.equal(newer.package,null);
''',
'invalid_saved_scope_never_becomes_a_fresh_command': r'''
show();mode='lost';await c.tpSeriesContinue(c.tpSeriesSelected(c.window.TP));
const key=[...storage.keys()][0],saved=JSON.parse(storage.get(key));saved.payload.expected_generation='unknown';storage.set(key,JSON.stringify(saved));
c.tpOpen('demo');const before=writes.length;
assert(c.window.TP.pending,'malformed durable identity must not disappear');
assert(nodes.tpRoot.innerHTML.includes('Сохранённая команда повреждена'));
await c.tpResume();assert.equal(writes.length,before);assert.equal(storage.size,1);
'''
}


@pytest.mark.parametrize('case', CASES)
def test_series_pause_ui_contract(case):
    source = Path(__file__).resolve().parents[2] / 'frontend/js/task-package.js'
    script = HARNESS + '\n(async()=>{\n' + CASES[case] + '\n})().catch(e=>{console.error(e);process.exitCode=1});'
    result = subprocess.run([require_node(), '-e', script, str(source)], capture_output=True, text=True)
    assert result.returncode == 0, result.stdout + result.stderr
