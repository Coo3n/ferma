"""Group submissions share durable command protection with ordinary launches."""
from test_run_command_recovery_js import run_js

GROUPS = r'''
function groupDialog(a){
 a.open();a.c.window.RD.mode='groups';
 a.c.S.devices=[{serial:'a',online:true,group:'North'},{serial:'b',online:true,group:'South'}];
 const groups=['North','South'].map((group,i)=>({value:'demo',dataset:{group},_check:{devices:{[i?'b':'a']:{status:'ready'}}}}));
 a.c.document.querySelectorAll=q=>q==='.grun select'?groups:[];
 groups.forEach(s=>s._checkKey=a.c.rdGroupSelectionKey(s));
 a.nodes.rdGroupStart={disabled:false,textContent:''};
 a.c.rdReadinessRender=()=>{};
 return groups;
}
const start=a=>a.c.rdGroupsGo({currentTarget:a.nodes.rdGroupStart});
'''


def test_group_lost_response_stops_sequence_and_only_recovers():
    run_js(GROUPS + r'''
(async()=>{const a=make();groupDialog(a);const run=start(a);await tick();
 assert.equal(requests.length,1);const id=requests[0].data.command_id;assert.ok(id,'group omitted durable identity');
 requests[0].reject(Error('response lost'));await run;assert.equal(requests.length,1,'unknown first group dispatched next');
 const check=start(a);await tick();assert.equal(requests.length,1);assert.equal(gets.length,1);gets[0].reject(fail(404));await check;
 const again=a.c.rdGo();await tick();assert.equal(requests.length,1,'absent group receipt enabled mutable retry');gets[1].resolve(receipt(id));await again;
 assert.deepEqual(a.shown,['batch-one']);console.log('DONE');})().catch(e=>{console.error(e);process.exitCode=1});
''')


def test_group_tabs_share_reservation_and_late_reply_cannot_touch_new_window():
    run_js(GROUPS + r'''
(async()=>{const a=make(),b=make();groupDialog(a);groupDialog(b);
 const first=start(a),second=start(b);await tick();assert.equal(requests.length,1,'tabs both dispatched groups');assert.equal(gets.length,1);
 gets[0].reject(fail(409));await second;a.open();a.nodes.rdFormError.textContent='new owner';
 requests[0].resolve(receipt(requests[0].data.command_id));await first;
 assert.equal(a.closed(),0);assert.deepEqual(a.shown,[]);assert.equal(a.nodes.rdFormError.textContent,'new owner');assert.equal(requests.length,1);
 console.log('DONE');})().catch(e=>{console.error(e);process.exitCode=1});
''')


def test_group_success_deselects_accepted_groups_before_later_unknown():
    run_js(GROUPS + r'''
(async()=>{const a=make();const groups=groupDialog(a);const run=start(a);await tick();
 const first=requests[0];first.resolve(receipt(first.data.command_id));await tick();assert.equal(requests.length,2);
 assert.equal(groups[0].value,'','accepted group remains selected for replay');assert.notEqual(first.data.command_id,requests[1].data.command_id);
 requests[1].reject(Error('lost second'));await run;assert.equal(a.closed(),0);assert.ok(a.nodes.rdFormError.textContent.includes('1'));
 console.log('DONE');})().catch(e=>{console.error(e);process.exitCode=1});
''')


def test_pending_command_can_recover_without_any_scenarios():
    run_js(r'''
(async()=>{const a=make();a.c.S.scenarios=[];storage.set('farm.run.pending-command.v1',JSON.stringify({command_id:'pult-command'}));
 a.c.openRunDialog();assert.ok(a.nodes.mActs.innerHTML.includes('rdGo()'),'empty scenario gate hid recovery');
 const check=a.c.rdGo();await tick();assert.equal(gets.length,1);assert.ok(gets[0].url.endsWith('pult-command'));
 gets[0].resolve(receipt('pult-command'));await check;assert.deepEqual(a.shown,['batch-one']);assert.equal(requests.length,0);
 console.log('DONE');})().catch(e=>{console.error(e);process.exitCode=1});
''')


def test_group_rejection_after_partial_acceptance_never_replays_previous_group():
    run_js(GROUPS + r'''
(async()=>{const a=make();const groups=groupDialog(a);const run=start(a);await tick();
 requests[0].resolve(receipt(requests[0].data.command_id));await tick();
 const id=requests[1].data.command_id;requests[1].reject(fail(400));await run;
 assert.equal(groups[0].value,'');const recovery=start(a);await tick();assert.equal(requests.length,2);
 assert.ok(gets.at(-1).url.endsWith(id));gets.at(-1).reject(fail(400));await recovery;
 assert.equal(JSON.parse(storage.get('farm.run.pending-command.v1')),null);
 await a.c.rdGo();assert.equal(requests.length,2,'rejection recovery replayed the accepted group');
 console.log('DONE');})().catch(e=>{console.error(e);process.exitCode=1});
''')


def test_group_capacity_rejection_retains_only_unaccepted_selection():
    run_js(GROUPS + r'''
(async()=>{const a=make();const groups=groupDialog(a);const run=start(a);await tick();
 requests[0].resolve(receipt(requests[0].data.command_id));await tick();
 requests[1].reject(Object.assign(Error(JSON.stringify({code:'queue_capacity_exceeded',submission_state:'not_enqueued'})),{status:429}));await run;
 assert.equal(groups[0].value,'');assert.equal(groups[1].value,'demo');assert.equal(requests.length,2);
 assert.equal(a.c.rdPendingCommand(),null);assert.ok(a.nodes.rdFormError.textContent.includes('Очередь заполнена'));
 const next=start(a);await tick();assert.equal(requests.length,3);assert.deepEqual(requests[2].data.serials,['b']);
 requests[2].resolve(receipt(requests[2].data.command_id));await next;
 console.log('DONE');})().catch(e=>{console.error(e);process.exitCode=1});
''')


def test_source_recovery_after_reload_and_owner_change_only_queries_receipt():
    run_js(r'''
(async()=>{for(const source of ['groups','builder']){storage.clear();const a=make();
 storage.set('farm.run.pending-command.v1',JSON.stringify({command_id:'known-'+source,source}));a.open();
 let current=true;a.nodes.rdScen._rdRecoveryOwnerCurrent=()=>current;
 const check=a.c.rdGo();await tick();current=false;a.nodes.rdGo.textContent='Other owner';
 gets.at(-1).resolve(receipt('known-'+source));await check;
 assert.equal(a.closed(),0);assert.deepEqual(a.shown,[]);assert.equal(a.nodes.rdGo.textContent,'Other owner');
 assert.equal(requests.length,0);}
 console.log('DONE');})().catch(e=>{console.error(e);process.exitCode=1});
''')


def test_group_missing_storage_or_web_locks_blocks_dispatch():
    run_js(GROUPS + r'''
(async()=>{for(const missing of ['storage','locks']){storage.clear();const a=make();groupDialog(a);
 if(missing==='storage')a.c.store.set=()=>{};else a.c.navigator={};await start(a);
 assert.equal(requests.length,0);assert.equal(a.nodes.rdFormError.hidden,false);assert.equal(a.closed(),0);}
 console.log('DONE');})().catch(e=>{console.error(e);process.exitCode=1});
''')


def test_pending_group_recovery_button_survives_readiness_and_empty_selection():
    run_js(GROUPS + r'''
(async()=>{const a=make();const groups=groupDialog(a);a.c.rdReadinessRender=a.renderReadiness;
 const run=start(a);await tick();requests[0].reject(Error('lost'));await run;
 groups.forEach(s=>s.value='');a.c.rdReadinessRender();
 assert.equal(a.nodes.rdGroupStart.disabled,false,'readiness disabled receipt recovery');
 assert.ok(a.nodes.rdGroupStart.textContent.includes('Проверить отправленный запуск'));
 const check=start(a);await tick();assert.equal(requests.length,1);gets[0].reject(fail(409));await check;
 console.log('DONE');})().catch(e=>{console.error(e);process.exitCode=1});
''')


def test_lost_owner_before_post_releases_only_its_unused_reservation():
    run_js(GROUPS + r'''
(async()=>{for(const grouped of [true,false]){storage.clear();const a=make();if(grouped)groupDialog(a);else a.open();
 let swapped=false;a.c.navigator={locks:{request:async(key,fn)=>{const result=await locks.request(key,fn);
   if(result?.commandId&&!swapped){swapped=true;a.open();}return result;}}};
 await (grouped?start(a):a.c.rdGo());assert.equal(requests.length,0,'closed owner submitted');
 assert.equal(JSON.parse(storage.get('farm.run.pending-command.v1')),null,'unused reservation stranded recovery');
 assert.equal(a.closed(),0);assert.deepEqual(a.shown,[]);
 }
 console.log('DONE');})().catch(e=>{console.error(e);process.exitCode=1});
''')


def test_group_scope_changed_while_waiting_for_reservation_is_not_submitted():
    run_js(GROUPS + r'''
(async()=>{for(const changed of ['scenario','repeat','membership','runnable']){storage.clear();const a=make();const groups=groupDialog(a);
 let release,held=true;a.c.navigator={locks:{request:(key,fn)=>{
   if(held){held=false;return new Promise(resolve=>release=()=>resolve(fn()));}return locks.request(key,fn);}}};
 const run=start(a);await tick();assert.equal(requests.length,0);
 if(changed==='scenario')groups[0].value='changed';
 else if(changed==='repeat')a.nodes.rdRepeat.value='2';
 else if(changed==='membership')a.c.S.devices[0].online=false;
 else groups[0]._check.devices.a.status='banned';
 release();await tick();assert.equal(requests.length,0,'changed '+changed+' still dispatched the old scope');await run;
 assert.equal(JSON.parse(storage.get('farm.run.pending-command.v1')),null,'stale selection stranded unused command');
 assert.equal(a.closed(),0);assert.equal(a.nodes.rdFormError.hidden,false);
 }
 console.log('DONE');})().catch(e=>{console.error(e);process.exitCode=1});
''')


def test_ordinary_retry_losing_owner_retains_previously_submitted_identity():
    run_js(r'''
(async()=>{const a=make();a.open();const first=a.c.rdGo();await tick();const id=requests[0].data.command_id;
 requests[0].reject(Error('lost'));await first;const absent=a.c.rdGo();await tick();gets[0].reject(fail(404));await absent;
 let swapped=false;a.c.navigator={locks:{request:async(key,fn)=>{const result=await locks.request(key,fn);
   if(result?.retry&&!swapped){swapped=true;a.open();}return result;}}};
 await a.c.rdGo();assert.equal(requests.length,1,'closed retry owner submitted');
 assert.equal(JSON.parse(storage.get('farm.run.pending-command.v1'))?.command_id,id,'cleanup discarded previously submitted identity');
 const recover=a.c.rdGo();await tick();assert.equal(requests.length,1,'retry cleanup allowed a fresh command');
 assert.ok(gets.at(-1).url.endsWith(id));gets.at(-1).resolve(receipt(id));await recover;
 console.log('DONE');})().catch(e=>{console.error(e);process.exitCode=1});
''')
