"""Builder submissions share durable command identity and neutral recovery."""
from test_run_command_recovery_js import run_js as run_recovery_js


def run_js(body):
    run_recovery_js(r'''
function builder(){
 const a=make(),c=a.c;
 c.S.active='a';c.S.view='device';c.document.addEventListener=()=>{};
 c.REC={steps:[{id:1,kind:'sleep',args:{seconds:1}},{id:2,kind:'sleep',args:{seconds:2}}],params:{},edit:{key:'demo',meta:{}},editRequest:1};
 c.recPayload=()=>({steps:c.REC.steps,params:c.REC.params});
 vm.runInContext(fs.readFileSync(process.argv[1]+'/steptools.js','utf8'),c);
 for(const id of ['recRun','runFrom','runOnly','runShots'])a.nodes[id]={value:'1',checked:true};
 c.REC.runOpen=true;c.REC.runSpeed='0.5';
 c.blockEmptyCheck=()=>true;c.recValidate=async()=>({ok:true});c.stEnsureSaved=async()=>true;
 c.stRunRenderStatus=()=>{};c.stRunPoll=()=>{};
 a.click=()=>c.recRunGo();return a;
}
''' + body)


def test_builder_reserves_identity_before_post_and_keeps_step_scope():
    run_js(r'''
(async()=>{const a=builder();const first=a.click(),second=a.click();await tick();
 assert.equal(requests.length,1);const data=requests[0].data,id=data.command_id;
 assert.ok(id,'builder omitted durable command identity');
 assert.equal(JSON.parse(storage.get('farm.run.pending-command.v1')).command_id,id);
 assert.deepEqual(data.serials,['a']);assert.equal(data.start_step,1);assert.equal(data.stop_step,2);
 assert.equal(data.speed,0.5);assert.equal(data.step_shots,true);
 assert.ok(![...storage.values()].join('').includes('steps'));
 requests[0].resolve(receipt(id));await Promise.all([first,second]);
 assert.equal(a.c.REC.run.id,'job-one');assert.equal(a.c.REC.run.from,1);assert.equal(a.c.REC.run.only,true);
 assert.equal(JSON.parse(storage.get('farm.run.pending-command.v1')),null);console.log('DONE');
})().catch(e=>{console.error(e);process.exitCode=1});
''')


def test_builder_lost_response_reload_and_404_never_expand_to_full_run():
    run_js(r'''
(async()=>{const a=builder();let first=a.click();await tick();const id=requests[0].data.command_id;
 requests[0].reject(Error('lost'));await first;const b=builder();b.c.REC.steps=[];b.c.S.scenarios=[];
 const check=b.click();await tick();assert.equal(requests.length,1);assert.equal(gets.length,1);
 assert.ok(gets[0].url.endsWith(id));gets[0].reject(fail(404));await check;
 const again=b.c.rdGo();await tick();assert.equal(requests.length,1,'404 expanded builder step check to ordinary full run');
 assert.ok(gets[1].url.endsWith(id));gets[1].resolve(receipt(id));await again;
 assert.equal(b.c.REC.run,null,'identity-only recovery invented builder tracking');assert.deepEqual(b.shown,['batch-one']);console.log('DONE');
})().catch(e=>{console.error(e);process.exitCode=1});
''')


def test_builder_cross_tab_and_original_owner_do_not_repost_after_remote_clear():
    run_js(r'''
(async()=>{const a=builder(),b=builder();const first=a.click(),second=b.click();await tick();
 assert.equal(requests.length,1,'two tabs dispatched independent checks');assert.equal(gets.length,1);
 const id=requests[0].data.command_id;gets[0].resolve(receipt(id));await second;
 requests[0].reject(Error('lost'));await first;
 const original=a.click();await tick();assert.equal(requests.length,1);assert.ok(gets[1].url.endsWith(id));
 gets[1].resolve(receipt(id));await original;console.log('DONE');
})().catch(e=>{console.error(e);process.exitCode=1});
''')


def test_builder_missing_storage_or_locks_fails_closed():
    run_js(r'''
(async()=>{for(const kind of ['locks','storage']){const a=builder();
 if(kind==='locks')a.c.navigator={};else a.c.store.set=()=>{};
 await a.click();assert.equal(requests.length,0,'unsafe check dispatched');}
 console.log('DONE');})().catch(e=>{console.error(e);process.exitCode=1});
''')


def test_builder_late_success_tracks_only_original_editor_and_late_error_is_silent():
    run_js(r'''
(async()=>{for(const kind of ['success','failure']){storage.clear();const a=builder();let first=a.click();await tick();
 const req=requests.at(-1),id=req.data.command_id,before=toasts.length;
 a.c.S.active='b';a.c.REC.edit={key:'other'};a.c.REC.editRequest++;
 if(kind==='success')req.resolve(receipt(id));else req.reject(Error('old phone failed'));
 await first;assert.equal(a.c.REC.run,null);assert.equal(toasts.length,before);}
 console.log('DONE');})().catch(e=>{console.error(e);process.exitCode=1});
''')


def test_builder_bad_receipt_stays_pending_and_recovery_cannot_take_over_changed_phone():
    run_js(r'''
(async()=>{const a=builder();const first=a.click();await tick();const id=requests[0].data.command_id;
 requests[0].resolve({jobs:[{id:'bogus'}]});await first;assert.equal(a.c.REC.run,null);
 const check=a.click();await tick();assert.equal(requests.length,1);a.c.S.active='b';const before=toasts.length;
 gets[0].resolve(receipt(id));await check;
 assert.deepEqual(a.shown,[]);assert.equal(a.closed(),0);assert.equal(toasts.length,before);console.log('DONE');
})().catch(e=>{console.error(e);process.exitCode=1});
''')


def test_builder_rejection_releases_only_own_command_and_arbitrary_400_does_not():
    run_js(r'''
(async()=>{const a=builder();let first=a.click();await tick();const id=requests[0].data.command_id;
 requests[0].reject(Object.assign(Error('bad request'),{status:400}));await first;
 let check=a.click();await tick();assert.equal(requests.length,1);gets[0].reject(fail(400));await check;
 first=a.click();await tick();assert.equal(requests.length,2);const next=requests[1].data.command_id;
 assert.notEqual(next,id);storage.set('farm.run.pending-command.v1',JSON.stringify({command_id:'foreign'}));
 requests[1].reject(fail(400));await first;
 assert.equal(JSON.parse(storage.get('farm.run.pending-command.v1')).command_id,'foreign');
 check=a.click();await tick();assert.equal(requests.length,2);assert.ok(gets[1].url.endsWith('foreign'));
 gets[1].resolve(receipt('foreign'));await check;console.log('DONE');
})().catch(e=>{console.error(e);process.exitCode=1});
''')


def test_builder_pending_blocks_ordinary_dialog_and_changed_scope_before_lock_sends_nothing():
    run_js(r'''
(async()=>{const a=builder();let first=a.click();await tick();const id=requests[0].data.command_id;
 requests[0].reject(Error('lost'));await first;const b=make();b.open();
 let check=b.c.rdGo();await tick();assert.equal(requests.length,1);gets[0].reject(fail(404));await check;
 check=b.c.rdGo();await tick();assert.equal(requests.length,1);gets[1].resolve(receipt(id));await check;
 const c=builder();let release;c.c.navigator.locks.request=(key,fn)=>new Promise(resolve=>release=()=>resolve(fn()));
 first=c.click();await tick();c.c.S.active='b';release();await first;
 assert.equal(requests.length,1,'changed phone dispatched after waiting for shared lock');
 assert.equal(JSON.parse(storage.get('farm.run.pending-command.v1')),null);console.log('DONE');
})().catch(e=>{console.error(e);process.exitCode=1});
''')


def test_builder_cancels_only_its_unsent_reservation_after_owner_changes():
    run_js(r'''
(async()=>{for(const foreign of [false,true]){storage.clear();const a=builder();
 a.c.navigator={locks:{request:(key,fn)=>locks.request(key,()=>{
   const reservation=fn();
   if(reservation?.commandId){
     a.c.S.active='b';
     if(foreign)storage.set(key,JSON.stringify({command_id:'foreign'}));
   }
   return reservation;
 })}};
 await a.click();assert.equal(requests.length,0,'cancelled editor dispatched a command');
 const pending=JSON.parse(storage.get('farm.run.pending-command.v1'));
 if(foreign)assert.equal(pending.command_id,'foreign','cancellation erased another sender');
 else assert.equal(pending,null,'unsent reservation permanently blocked later checks');
 }
 storage.clear();const a=builder();const next=a.click();await tick();assert.equal(requests.length,1);
 requests[0].resolve(receipt(requests[0].data.command_id));await next;console.log('DONE');
})().catch(e=>{console.error(e);process.exitCode=1});
''')
