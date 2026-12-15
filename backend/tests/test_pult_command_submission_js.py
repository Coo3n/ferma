"""Pult command clicks share durable ordinary-run identity and recovery UI."""
from test_run_command_recovery_js import run_js as run_recovery_js


def run_js(body):
    run_recovery_js(r'''
function pult(){
 const a=make(),c=a.c;
 a.nodes.pultCmds={innerHTML:'',onclick:null};
 c.document.querySelector=()=>null;c.setInterval=()=>0;
 c.S.active='a';c.S.view='device';c.S.scenariosLoaded=true;c.S.scenarios[0].command=true;
 vm.runInContext(fs.readFileSync(process.argv[1]+'/pult.js','utf8'),c);
 c.pultCommands();
 a.click=()=>a.nodes.pultCmds.onclick({target:{closest:()=>({dataset:{cmd:'demo'}})}});
 return a;
}
''' + body)


def test_duplicate_click_reserves_before_post_and_late_phone_feedback_is_silent():
    run_js(r'''
(async()=>{const a=pult();const first=a.click(),second=a.click();await tick();
 assert.equal(requests.length,1,'double click dispatched twice');
 const id=requests[0].data.command_id;assert.ok(id,'pult omitted command identity');
 assert.equal(JSON.parse(storage.get('farm.run.pending-command.v1')).command_id,id);
 assert.deepEqual(requests[0].data.serials,['a']);a.c.S.active='b';
 requests[0].resolve(receipt(id));await Promise.all([first,second]);assert.equal(toasts.length,0,'old phone success leaked');
 assert.equal(JSON.parse(storage.get('farm.run.pending-command.v1')),null);console.log('DONE');
})().catch(e=>{console.error(e);process.exitCode=1});
''')


def test_lost_response_and_reload_enter_existing_recovery_without_reposting():
    run_js(r'''
(async()=>{const a=pult();let first=a.click();await tick();const id=requests[0].data.command_id;
 requests[0].reject(Error('lost'));await first;const b=pult();
 const check=b.click();await tick();assert.equal(requests.length,1);assert.equal(gets.length,1);
 assert.ok(gets[0].url.endsWith(id));gets[0].reject(fail(404));await check;
 assert.equal(JSON.parse(storage.get('farm.run.pending-command.v1')).command_id,id);
 const retry=b.c.rdGo();await tick();assert.equal(requests.length,2);assert.equal(requests[1].data.command_id,id);
 requests[1].resolve(receipt(id));await retry;
 b.c.pultCommands();const next=b.click();await tick();assert.equal(requests.length,3,'confirmed recovery stranded the pult');
 requests[2].resolve(receipt(requests[2].data.command_id));await next;console.log('DONE');
})().catch(e=>{console.error(e);process.exitCode=1});
''')


def test_other_tab_confirmation_cannot_release_unconfirmed_original_owner():
    run_js(r'''
(async()=>{const a=pult();let first=a.click();await tick();const id=requests[0].data.command_id;
 requests[0].reject(Error('lost'));await first;const b=pult();const check=b.click();await tick();
 gets[0].resolve(receipt(id));await check;const original=a.click();await tick();
 assert.equal(requests.length,1,'original owner created new identity after another tab cleared storage');
 assert.ok(gets[1].url.endsWith(id));gets[1].resolve(receipt(id));await original;console.log('DONE');
})().catch(e=>{console.error(e);process.exitCode=1});
''')


def test_missing_lock_or_storage_and_existing_pending_block_new_submission():
    run_js(r'''
(async()=>{for(const kind of ['locks','storage']){const a=pult();
 if(kind==='locks')a.c.navigator={};else a.c.store.set=()=>{};
 await a.click();assert.equal(requests.length,0,'unprotected command submitted');}
 const a=pult();storage.set('farm.run.pending-command.v1',JSON.stringify({command_id:'other-id'}));
 const check=a.click();await tick();assert.equal(requests.length,0);assert.ok(gets[0].url.endsWith('other-id'));
 gets[0].reject(fail(409));await check;const again=a.click();await tick();assert.equal(requests.length,0);
 gets[1].resolve(receipt('other-id'));await again;console.log('DONE');
})().catch(e=>{console.error(e);process.exitCode=1});
''')


def test_cross_tab_reservation_and_foreign_marker_are_preserved():
    run_js(r'''
(async()=>{const a=pult(),b=pult();const first=a.click(),second=b.click();await tick();
 assert.equal(requests.length,1,'two tabs dispatched independent commands');assert.equal(gets.length,1);
 gets[0].reject(fail(409));await second;const id=requests[0].data.command_id;
 storage.set('farm.run.pending-command.v1',JSON.stringify({command_id:'foreign'}));
 requests[0].resolve(receipt(id));await first;
 assert.equal(JSON.parse(storage.get('farm.run.pending-command.v1')).command_id,'foreign');console.log('DONE');
})().catch(e=>{console.error(e);process.exitCode=1});
''')


def test_late_failure_stays_pending_and_unknown_success_never_unlocks_repost():
    run_js(r'''
(async()=>{const a=pult();let first=a.click();await tick();const id=requests[0].data.command_id;
 a.c.S.active='b';requests[0].reject(Error('lost on old phone'));await first;
 assert.equal(toasts.length,0);assert.equal(JSON.parse(storage.get('farm.run.pending-command.v1')).command_id,id);
 a.c.S.active='a';const check=a.click();await tick();gets[0].resolve({});await check;
 assert.equal(requests.length,1);const again=a.click();await tick();gets[1].reject(fail(400));await again;
 const corrected=a.click();await tick();assert.equal(requests.length,2);assert.notEqual(requests[1].data.command_id,id);
 requests[1].reject(fail(400));await corrected;assert.equal(JSON.parse(storage.get('farm.run.pending-command.v1')),null);
 console.log('DONE');})().catch(e=>{console.error(e);process.exitCode=1});
''')


def test_recovery_with_removed_scenarios_keeps_marker_and_does_not_crash():
    run_js(r'''
(async()=>{const a=pult();storage.set('farm.run.pending-command.v1',JSON.stringify({command_id:'old-id'}));
 a.c.S.scenarios=[];a.c.pultCommands();const check=a.click();await tick();
 assert.equal(requests.length,0);assert.equal(gets.length,1);
 assert.ok(gets[0].url.endsWith('old-id'));gets[0].reject(fail(409));await check;
 assert.equal(JSON.parse(storage.get('farm.run.pending-command.v1')).command_id,'old-id');
 console.log('DONE');})().catch(e=>{console.error(e);process.exitCode=1});
''')


def test_switch_while_waiting_for_reservation_does_not_dispatch():
    run_js(r'''
(async()=>{const a=pult();const first=a.click();a.c.S.active='b';await first;
 assert.equal(requests.length,0);assert.equal(gets.length,0);assert.equal(toasts.length,0);
 assert.equal(storage.has('farm.run.pending-command.v1'),false);console.log('DONE');
})().catch(e=>{console.error(e);process.exitCode=1});
''')


def test_long_command_list_can_be_filtered_without_running_a_command():
    run_js(r'''
const a=pult(),c=a.c,box=a.nodes.pultCmds,query={},hint={};
c.S.scenarios=Array.from({length:45},(_,i)=>({key:String(i+1),name:'Тест '+(i+1),command:true}));
const rows=c.S.scenarios.map(s=>({textContent:s.name}));
box.insertAdjacentHTML=(pos,html)=>{assert(html.includes('type="search"'));};
box.querySelector=selector=>selector==='input'?query:hint;
box.querySelectorAll=()=>rows;
c.pultCommands();
query.value='тЕСТ 45';query.oninput();
assert.deepEqual(rows.filter(item=>!item.hidden),[rows[44]]);assert(hint.hidden);
query.value='нет такой команды';query.oninput();
assert(rows.every(item=>item.hidden));assert(!hint.hidden);
query.value='';query.oninput();
assert(rows.every(item=>!item.hidden));assert(hint.hidden);
assert.equal(requests.length,0);console.log('DONE');
''')
