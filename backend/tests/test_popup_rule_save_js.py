"""Popup save races: real creation/submit code, deferred crop/network boundaries."""
from test_mode_regressions_js import run_js


SETUP = r'''
REC={edit:{key:'scenario-a'}};
const crops=[],writes=[],notices=[];let closes=0,repaints=0,opened=false;
node('modal').classList.contains=()=>opened;
recIcon=()=>'';recNodeLabel=n=>n.text;repairParseSel=()=>({text:VP.node.text});
vpOpen=opts=>{
  const previous=nodes.get('vpSide');if(previous)previous.isConnected=false;
  nodes.set('vpSide',{isConnected:true});opened=true;
  const anchor={text:'Новое сообщение'};
  Object.assign(VP,{opts,token:(VP.token||0)+1,serial:opts.serial,
    popupAnchor:anchor,popupAnchors:[anchor],options:[{args:'text="Закрыть"',n:1}],
    node:{text:'Закрыть',package:'com.first'},choice:'text="Закрыть"'});
  vpRender();
};
vpRender=()=>{repaints++;node('mActs').innerHTML=VP.opts.acts(VP)};
popRerender=()=>{repaints++};
closeModal=()=>{closes++;opened=false};
toast=(message,kind)=>notices.push({message,kind});
vpCrop=n=>new Promise((resolve,reject)=>crops.push({node:n,resolve,reject}));
post=(url,payload)=>new Promise((resolve,reject)=>writes.push({url,payload,resolve,reject}));
popNew('com.first','phone-original');
'''


def run_popup(body):
    output = run_js(['vpick.js', 'popups.js'], SETUP + body + "\nconsole.log('popup test completed');")
    assert output.strip().endswith('popup test completed'), 'async test did not finish'


def test_save_is_single_flight_and_error_allows_retry():
    run_popup(r'''
const first=popSave(),duplicate=popSave();
assert.equal(crops.length,1,'double click must not start another save');
assert(/disabled/.test(node('mActs').innerHTML),'pending save must disable its action');
crops[0].resolve('first crop');await Promise.resolve();
assert.equal(writes.length,1);
writes[0].reject(Error('temporary failure'));await Promise.all([first,duplicate]);
assert.equal(closes,0);assert.equal(notices[0].kind,'bad');
assert(!/disabled/.test(node('mActs').innerHTML),'failure must leave a retryable form');
const retry=popSave();crops[1].resolve('retry crop');await Promise.resolve();
writes[1].resolve({name:'Закрыть'});await retry;
assert.equal(closes,1);assert.equal(notices.at(-1).kind,'ok');
''')


def test_save_freezes_selected_rule_and_source_context_before_crop():
    run_popup(r'''
const saving=popSave();
VP.node={text:'Другой элемент',package:'com.changed'};VP.choice='other';
POP.act='back';POP.scope='all';POP.pkg='com.changed';
VP.serial='changed-serial';S.active='changed-phone';REC.edit={key:'scenario-b'};
crops[0].resolve('original crop');await Promise.resolve();
assert.deepEqual(writes[0].payload,{package:'com.first',name:'Закрыть',
  when:[{text:'Закрыть'}],anchor:{text:'Новое сообщение'},action:{click:{text:'Закрыть'}},img:'original crop'});
writes[0].resolve({name:'Закрыть'});await saving;
assert.deepEqual(POP.context,{serial:'phone-original',scenario:'scenario-a',package:'com.first'});
''')


def test_closed_picker_during_crop_does_not_send_or_touch_reopened_picker():
    run_popup(r'''
const stale=popSave();closeModal();popNew('com.second','phone-new');
VP.node={text:'Позже',package:'com.second'};
const current=popSave(),before=repaints;
crops[0].resolve('old crop');await Promise.resolve();
assert.equal(writes.length,0,'dismissed picker must not submit after delayed crop');await stale;
assert.equal(closes,1);assert.equal(repaints,before);assert.equal(notices.length,0);
await popSave();assert.equal(crops.length,2,'stale completion cannot unlock the newer save');
crops[1].resolve('new crop');await Promise.resolve();
assert.equal(writes[0].payload.name,'Позже');
writes[0].resolve({name:'Позже'});await current;assert.equal(closes,2);
''')


def test_closed_picker_during_post_cannot_close_or_repaint_other_modal():
    run_popup(r'''
const stale=popSave();crops[0].resolve('crop');await Promise.resolve();
closeModal();nodes.get('vpSide').isConnected=false;
nodes.delete('vpSide');opened=true;node('mActs').innerHTML='other modal actions';
const before=repaints;POP.context={serial:'keep-current'};
writes[0].resolve({name:'Закрыть'});await stale;
assert.equal(closes,1);assert.equal(repaints,before);assert.equal(notices.length,0);
assert.equal(node('mActs').innerHTML,'other modal actions');
assert.deepEqual(POP.context,{serial:'keep-current'});
''')


def test_late_post_failure_does_not_notify_or_unlock_reopened_save():
    run_popup(r'''
const stale=popSave();crops[0].resolve('old crop');await Promise.resolve();
closeModal();popNew('com.second','phone-new');const current=popSave();
const before=repaints;writes[0].reject(Error('old request failed'));await stale;
assert.equal(notices.length,0);assert.equal(repaints,before);
await popSave();assert.equal(crops.length,2);
crops[1].resolve('new crop');await Promise.resolve();writes[1].resolve({name:'Закрыть'});await current;
assert.equal(closes,2);assert.equal(notices.length,1);
''')
