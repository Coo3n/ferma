"""Local batch file assignment never grants permission to dispatch."""
from test_task_package_draft_ui_js import run_js

SETUP = r'''
const fs=require('fs'),vm=require('vm'),assert=require('assert');
const nodes={mTitle:{},mBody:{},mActs:{},tpRoot:{},modal:{classList:{contains:()=>true}}};
let network=0,writes=0;
const c={window:{},console,S:{scenarios:[{key:'demo',name:'Demo',params:{text:{type:'string',label:'Видео'},other:{type:'string'}}}],devices:[]},
 $:id=>nodes[id],esc:s=>String(s??'').replaceAll('&','&amp;').replaceAll('<','&lt;').replaceAll('"','&quot;'),modalSheet(){},openModal(){},
 sessionStorage:{getItem:()=>null,setItem(){writes++}},api(){network++;throw Error('network forbidden')},post(){network++;throw Error('network forbidden')}};
vm.createContext(c);for(const file of ['task-package-draft.js','task-package.js'])vm.runInContext(fs.readFileSync(process.argv[1]+'/'+file,'utf8'),c);
const loadAssets=c.tpLoadAssets;c.tpLoadAssets=()=>{};
const asset=(name,id=name)=>({id,name,size:10,sha256:'abc'});
function fresh(count=4,assets=[asset('shared.mp4')]){
 nodes.tpRoot={};c.tpOpen('demo',{fresh:true,handoff:{scenario:'demo',serials:['A'],repeat:count,schema:c.S.scenarios[0].params,values:{text:'original',other:'untouched'}}});
 const s=c.window.TP;s.assetsSupported=true;s.assets=assets;c.tpDraftColumn(0,'file');return s;
}
function start(s){c.tpDraftAssignmentStart('text');assert.ok(s.assetAssignment,s.error);return s.assetAssignment;}
'''


def test_exact_pairs_strict_cardinality_and_atomic_payload():
    run_js(SETUP + r'''
let s=fresh(),p=start(s);
assert.equal(new Set(s.grid.rows.map(r=>r.draftRowId)).size,4);
assert.equal(p.pairs.length,4);assert.ok(Object.isFrozen(p.pairs));assert.ok(Object.isFrozen(p.pairs[0].asset));assert.ok(!Object.isFrozen(s));
assert.ok(s.grid.rows.every(r=>!r.files.text));
s.preview={valid:true};s.trial='old';s.readiness={receipt_id:'old'};s.commands={accept:'old'};s.wavePlan={};const seq=s.seq;
c.tpDraftAssignmentApply(p.token);
assert.deepEqual(Array.from(s.grid.rows,r=>r.files.text),['shared.mp4','shared.mp4','shared.mp4','shared.mp4']);
assert.ok(s.grid.rows.every(r=>r.values.text==='original' && r.values.other==='untouched'));
assert.equal(s.seq,seq+1);assert.equal(s.preview,null);assert.equal(s.trial,'');assert.equal(s.readiness,null);assert.equal(s.wavePlan,null);assert.equal(Object.keys(s.commands).length,0);
assert.equal(c.tpPreviewPayload(s).assets['shared.mp4'],'shared.mp4');assert.equal(c.tpPreviewPayload(s).mapping.c1,'file:text');assert.ok(!s.csv.includes('row-'));
const after=s.csv;c.tpDraftAssignmentApply(p.token);assert.equal(s.csv,after);assert.equal(s.seq,seq+1);
s=fresh(6,[asset('2.mp4'),asset('Я.mp4'),asset('10.mp4'),asset('A"<.mp4')]);s.grid.rows[1].files.text='unknown';s.grid.rows[3].files.text=' ';
p=start(s);assert.deepEqual(Array.from(p.pairs,x=>x.asset.name),['10.mp4','2.mp4','A"<.mp4','Я.mp4']);assert.deepEqual(Array.from(p.pairs,x=>x.draftRowId),['row-1','row-3','row-5','row-6']);
c.tpDraftAssignmentApply(p.token);assert.deepEqual(Array.from(s.grid.rows,r=>r.files.text),['10.mp4','unknown','2.mp4',' ','A"<.mp4','Я.mp4']);assert.ok(s.csv.includes('A""<.mp4'));
for(const assets of [[],[asset('a'),asset('b'),asset('c')],[asset('a'),asset('a','different')],[asset('a','same'),asset('b','same')]]){
 s=fresh(2,assets);const before=s.csv;c.tpDraftAssignmentStart('text');assert.ok(!s.assetAssignment);assert.ok(s.error);assert.equal(s.csv,before);assert.ok(s.grid.rows.every(r=>!r.files.text));
}
s=fresh(2);s.grid.rows[0].files.text=0;s.grid.rows[1].files.text=null;c.tpDraftAssignmentStart('text');assert.ok(!s.assetAssignment);
s=fresh(2);s.grid.rows[1].draftRowId=s.grid.rows[0].draftRowId;c.tpDraftAssignmentStart('text');assert.ok(!s.assetAssignment);
s=fresh(2);for(const row of s.grid.rows)delete row.draftRowId;p=start(s);assert.equal(new Set(p.pairs.map(x=>x.draftRowId)).size,2);
assert.equal(network,0);assert.equal(writes,0);console.log('DONE');
''')


def test_stale_snapshot_owner_and_inflight_guards_never_apply():
    run_js(SETUP + r'''
const mutations=[s=>s.grid.rows.reverse(),s=>s.grid.rows[0].serial='NEW',s=>s.grid.rows[0].name='NEW',s=>s.grid.rows[0].repeat=5,
 s=>s.grid.rows[0].values.text='NEW',s=>s.grid.rows[0].account_id='NEW',s=>s.grid.accounts=true,s=>s.grid.columns[0].mode='param',
 s=>s.grid.columns[0].spec.label='New label',s=>s.grid.rows[0].files.text='manual',s=>s.grid.rows[0].draftRowId='new-id',
 s=>s.assets[0].name='new.mp4',s=>s.assets[0].sha256='newhash',s=>s.assets[0].size=99,s=>s.assets.push(asset('new')),
 s=>s.grid=JSON.parse(JSON.stringify(s.grid)),s=>s.draftId='new',s=>s.busy=true,s=>s.pending={},s=>s.assetLoading=true,
 s=>s.uploadProgress='uploading',s=>s.csvReading='reading',s=>s.package={},s=>s.draftAccepted=true,s=>{vm.runInContext('TP_DRAFT_SAVED={savedAt:Date.now()}',c);s.draftChoice={}},s=>s.assetsSupported=false,
 s=>s.assetCatalog=[{...s.assets[0],sha256:'changed'}],s=>s.grid.rows.push({...s.grid.rows[0]}),s=>s.seq++];
for(const mutate of mutations){const s=fresh(),p=start(s);mutate(s);const before=JSON.stringify(s.grid),csv=s.csv;c.tpDraftAssignmentApply(p.token);assert.equal(JSON.stringify(s.grid),before);assert.equal(s.csv,csv);assert.ok(!s.assetAssignment);assert.match(s.error,/изменил/);}
let s=fresh(),p=start(s);c.S.scenarios[0].params.extra={type:'string'};c.tpDraftAssignmentApply(p.token);assert.ok(s.grid.rows.every(r=>!r.files.text));delete c.S.scenarios[0].params.extra;
s=fresh();p=start(s);const old=s;s=fresh();c.tpDraftAssignmentApply(p.token);assert.ok(s.grid.rows.every(r=>!r.files.text));assert.ok(old.grid.rows.every(r=>!r.files.text));
s=fresh();p=start(s);nodes.modal.classList.contains=()=>false;c.tpDraftAssignmentApply(p.token);assert.ok(s.grid.rows.every(r=>!r.files.text));nodes.modal.classList.contains=()=>true;
s=fresh();p=start(s);c.tpDraftCell(0,1,'edit');c.tpDraftCell(0,1,'untouched');c.tpDraftAssignmentApply(p.token);assert.ok(s.grid.rows.every(r=>!r.files.text));
s=fresh();p=start(s);s.assetCatalog=[asset('unrelated')];assert.ok(c.tpDraftAssignmentCurrent(s,p.token));
const capture=c.tpDraftCapture(s);assert.ok(!('assetAssignment' in capture));assert.equal(capture.grid.rows[0].draftRowId,'row-1');
assert.equal(network,0);assert.equal(writes,0);console.log('DONE');
''')


def test_inline_preview_cancel_and_manual_edit_preserve_native_input():
    run_js(SETUP + r'''
let s=fresh(2,[asset('2.mp4'),asset('10"<.mp4')]);let p=start(s),html=nodes.tpRoot.innerHTML;
assert.equal((html.match(/<table>/g)||[]).length,1);assert.equal((html.match(/Будет назначен:/g)||[]).length,2);assert.ok(html.includes('10&quot;&lt;.mp4'));
assert.ok(html.includes('data-assignment-token='));assert.ok(html.includes('role="status"'));assert.ok(html.includes('Применить к 2 строкам'));
assert.ok(!html.includes('value="10&quot;&lt;.mp4" selected'));assert.ok(s.grid.rows.every(r=>!r.files.text));
let notice={hidden:false};nodes.tpRoot.querySelectorAll=selector=>selector==='.tp-draft-assignment, .tp-draft-assignment-cell'?[notice]:[];
const before=nodes.tpRoot.innerHTML;c.tpDraftCell(0,0,'manual.mp4');assert.equal(nodes.tpRoot.innerHTML,before);assert.ok(notice.hidden);assert.ok(!s.assetAssignment);assert.equal(s.grid.rows[0].files.text,'manual.mp4');
s=fresh();p=start(s);const csv=s.csv;c.tpDraftAssignmentCancel(p.token);assert.equal(s.csv,csv);assert.ok(!s.assetAssignment);assert.ok(!nodes.tpRoot.innerHTML.includes('Будет назначен:'));
s=fresh();s.grid.columns[0].mode='param';c.tpDraftAssignmentStart('text');assert.ok(!s.assetAssignment);assert.ok(!c.tpDraftGridHtml(s).includes('Заполнить пустые'));
s=fresh();p=start(s);c.tpInvalidateAssets(s);assert.ok(!s.assetAssignment);
s=fresh();p=start(s);c.tpHydratePackage(s,{requirements:null});assert.ok(!s.assetAssignment);
assert.equal(network,0);assert.equal(writes,0);console.log('DONE');
''')


def test_catalog_preview_upload_and_resume_revoke_only_owned_proposals():
    run_js(SETUP + r'''
(async()=>{
 let s=fresh(),p=start(s),resolve;
 c.api=()=>new Promise(done=>resolve=done);
 let pending=loadAssets(s);assert.ok(s.assetLoading);assert.equal(c.tpDraftAssignmentCurrent(s,p.token),false);
 resolve([asset('unrelated')]);await pending;assert.ok(c.tpDraftAssignmentCurrent(s,p.token));
 pending=loadAssets(s);resolve([{...s.assets[0],sha256:'changed'}]);await pending;
 assert.ok(!s.assetAssignment,'changed catalog metadata must revoke the token permanently');
 s.assetCatalog=[];c.tpDraftAssignmentApply(p.token);assert.ok(s.grid.rows.every(row=>!row.files.text));
 s=fresh();p=start(s);c.post=()=>new Promise(done=>resolve=done);pending=c.tpPreview();assert.ok(!s.assetAssignment);resolve({valid:false,headers:['c0','c1','c2'],rows:[]});await pending;
 assert.ok(s.grid.rows.every(row=>!row.files.text));
 // A failed second upload preserves the actual successful selection, with no automatic proposal.
 s=fresh(2,[]);let count=0;c.api=async()=>{if(++count===2)throw Error('offline');return asset('one.mp4')};
 await c.tpUploadAssets([{name:'one.mp4',size:10},{name:'two.mp4',size:10}]);assert.equal(s.assets.length,1);assert.ok(!s.assetAssignment);assert.match(s.assetError,/offline/);
 p=start(s);assert.equal(p.pairs.length,2);assert.ok(p.pairs.every(pair=>pair.asset.name==='one.mp4'));assert.match(s.assetError,/offline/);
 // A late upload response may not attach to the reopened dialog or its proposal.
 s=fresh(2,[]);c.api=()=>new Promise(done=>resolve=done);pending=c.tpUploadAssets([{name:'late.mp4',size:10}]);const stale=s;
 s=fresh(2);p=start(s);resolve(asset('late.mp4'));await pending;assert.equal(stale.assets.length,0);assert.equal(s.assets[0].name,'shared.mp4');assert.ok(c.tpDraftAssignmentCurrent(s,p.token));
 // Capture/resume keeps stable row IDs, never the consent token.
 const oldToken=p.token;c.tpOpen('demo',{resume:true});s=c.window.TP;s.assetsSupported=true;assert.ok(!s.assetAssignment);assert.equal(s.grid.rows[0].draftRowId,'row-1');c.tpDraftAssignmentApply(oldToken);assert.ok(s.grid.rows.every(row=>!row.files.text));
 assert.equal(writes,0);console.log('DONE');
})().catch(error=>{console.error(error);process.exitCode=1});
''')


def test_condition_edit_revokes_inline_consent_without_replacing_input():
    run_js(SETUP + r'''
const s=fresh(),p=start(s),notice={hidden:false};
nodes.tpRoot.querySelectorAll=selector=>selector==='.tp-draft-assignment, .tp-draft-assignment-cell'?[notice]:[];
const before=nodes.tpRoot.innerHTML;c.tpRequirementsEdit('min_api','33');
assert.ok(!s.assetAssignment);assert.ok(notice.hidden);assert.equal(nodes.tpRoot.innerHTML,before);
assert.equal(s.requirements.min_api,'33');assert.ok(s.grid.rows.every(row=>!row.files.text));
assert.equal(network,0);assert.equal(writes,0);console.log('DONE');
''')


def test_apply_and_cancel_return_keyboard_focus_to_table_or_column():
    run_js(SETUP + r'''
let focused='';nodes.tpDraftTable={focus:()=>focused='table'};
let s=fresh(),p=start(s);c.tpDraftAssignmentApply(p.token);assert.equal(focused,'table');
s=fresh();p=start(s);nodes['tpDraftAssignmentStart-0']={focus:()=>focused='column'};c.tpDraftAssignmentCancel(p.token);assert.equal(focused,'column');
assert.equal(network,0);assert.equal(writes,0);console.log('DONE');
''')
