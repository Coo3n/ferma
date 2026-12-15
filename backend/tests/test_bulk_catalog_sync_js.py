"""Selection-aware sync and category search never dispatch to stale recipients."""
import json
from pathlib import Path
from test_bulk_async_ownership_js import run_bulk


def test_sync_uses_two_ready_phones_and_counts_the_source():
    run_bulk(r'''
setText=(el,value)=>el.textContent=value;
deviceLabel=serial=>'Phone '+serial;
t=(key,args={})=>key+':'+JSON.stringify(args);
node('syncBar');node('syncCount');node('syncJitter');
S.selected=new Set(['A','B']);S.active='A';S.liveControl=false;
openDevice=serial=>{S.active=serial;};toggleLiveControl=()=>{S.liveControl=true};
startSync();
assert.equal(BULK.sync,true,'two available phones must enable sync');
assert.deepEqual(calls[0].payload.serials,['A','B']);
assert(node('syncCount').textContent.includes('"total":2'));
assert(node('syncCount').textContent.includes('"source":"Phone A"'));
assert.equal(node('syncBar').hidden,false);
post=async(path,payload)=>{calls.push({path,payload});return {results:{A:{ok:true}}}};
await syncRoute({type:'key',name:'HOME'});
assert.deepEqual(calls[1].payload.serials,['A','B'],'source appears once');
S.devices.push({serial:'C',online:true});S.selected.add('C');renderSyncBar();
assert(node('syncCount').textContent.includes('"total":3'));
S.devices.find(d=>d.serial==='B').busy_job='job';renderSyncBar();
assert(node('syncCount').textContent.includes('"total":2'));
await syncRoute({type:'key',name:'HOME'});
assert.deepEqual(calls[2].payload.serials,['A','C'],'busy follower is excluded');
S.selected.delete('A');
const before=calls.length;
await assert.rejects(syncRoute({type:'tap',x:.5,y:.5}));
assert.equal(calls.length,before,'removed source cannot route a stale sync action');
assert.equal(BULK.sync,false);
assert.equal(node('syncBar').hidden,true);
''')


def test_sync_refuses_busy_offline_and_stops_when_followers_disappear():
    run_bulk(r'''
setText=(el,value)=>el.textContent=value;deviceLabel=serial=>serial;
t=(key,args={})=>key+':'+JSON.stringify(args);
node('syncBar');node('syncCount');node('syncJitter');
S.selected=new Set(['A','B']);S.active='A';S.liveControl=true;
openDevice=serial=>{S.active=serial;};
S.devices[1].busy_job='job';let message='';toast=text=>{message=text};
startSync();assert.equal(calls.length,0);assert.equal(BULK.sync,false);
assert(message.includes('"ready":1'));assert(message.includes('bulk.selection_busy'));
S.devices[1].busy_job=null;S.devices[1].online=false;
startSync();assert.equal(calls.length,0);assert(message.includes('bulk.selection_offline'));
S.devices[1].online=true;startSync();assert.equal(BULK.sync,true);
S.devices[1].online=false;renderSyncBar();
assert.equal(BULK.sync,false);assert.equal(node('syncBar').hidden,true);
''')


def test_bulk_menu_keeps_unavailable_selection_visible_without_dispatch():
    run_bulk(r'''
esc=String;openModal=()=>{};modalSheet=()=>{};bulkLock=()=>{};
S.devices[0].busy_job='job';
for(const id of ['mTitle','mBody','mActs'])node(id);
bulkMenu();
assert.equal(node('mTitle').textContent,'bulk.actions_title');
assert(node('mBody').innerHTML.includes('id="bulkSelectionContext"'));
assert(node('mBody').innerHTML.includes('bulk.selection_busy'));
assert(node('mBody').innerHTML.includes('class="addpick bulk-catalog"'));
assert(node('mBody').innerHTML.includes('role="tablist"'));
assert.equal(calls.length,0,'opening the chooser must not execute a phone operation');
''')


def test_bulk_category_search_restores_category_and_preserves_panels():
    source = (Path(__file__).resolve().parents[2] / 'frontend/js/addstep.js').read_text()
    matcher = source[source.index('function addStepNorm('):source.index('let ADD_STEP_CARDS')]
    run_bulk('globalThis.eval(' + json.dumps(matcher) + ');' + r'''
// Exercise the shared matcher, not a local replacement for search semantics.
const makeCard=(title,desc,words='')=>({hidden:false,dataset:{bulkSearch:words},querySelector:selector=>({textContent:selector==='b'?title:desc})});
const screen=makeCard('Ввести текст','в поле, где стоит курсор'),settings=makeCard('Контакты','добавить пачкой'),saved=makeCard('Мой сценарий','команда');
const cards=[screen,settings,saved];
const makeSection=(key,card)=>({dataset:{category:key},hidden:key!=='screen',querySelectorAll:()=>[card]});
const sections=[makeSection('screen',screen),makeSection('settings',settings),makeSection('saved',saved)];
const tabs=sections.map(section=>({dataset:{bulkCategory:section.dataset.category},setAttribute(key,value){this[key]=value},focus(){this.focused=true}}));
node('bulkChoices').dataset.category='screen';node('bulkChoices').querySelectorAll=selector=>selector==='[data-bulk-category]'?tabs:selector==='.bulk-action-section'?sections:cards;
node('bulkCategories');node('bulkSearch');node('bulkSearchStatus');node('bulkSearchEmpty');
node('bulkCatalog').classList.toggle=()=>{};
node('bulkPanel').dataset.kind='text';node('bulkText').value='Keep draft';
bulkCategory('settings');assert.equal(sections[1].hidden,false);assert.equal(sections[0].hidden,true);
bulkFind('мой');assert.equal(sections[2].hidden,false);assert.equal(sections[1].hidden,true);
assert.equal(node('bulkCategories').hidden,true);
bulkFind('нет совпадений');assert.equal(node('bulkSearchEmpty').hidden,false);
bulkFind('');assert.equal(sections[1].hidden,false);assert.equal(sections[2].hidden,true);
assert.equal(node('bulkCategories').hidden,false);
let prevented=false;bulkCategoryKey({key:'ArrowDown',target:tabs[1],preventDefault(){prevented=true}});
assert(prevented);assert.equal(sections[2].hidden,false);assert(tabs[2].focused);
assert.equal(node('bulkText').value,'Keep draft');assert.equal(calls.length,0);
''')
