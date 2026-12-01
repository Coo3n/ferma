"""Preparing repaired scenarios retains lineage without submitting work."""
from test_task_package_draft_ui_js import run_js


def test_prepare_remainder_edits_resume_and_explicit_preview():
    run_js(r'''
const fs=require('fs'),vm=require('vm'),assert=require('assert');
const nodes={mTitle:{},mBody:{},mActs:{},tpRoot:{},modal:{classList:{contains:()=>true}},tpPreview:{focus(){}}};
const calls=[],storage=new Map();let resolvePost;
const c={window:{},console,S:{scenarios:[{key:'demo',name:'Demo',params:{text:{type:'string'},flag:{type:'bool'},clip:{type:'string'},added:{type:'string',default:'new'}}}],devices:[]},
 $:id=>nodes[id],esc:s=>String(s??'').replaceAll('&','&amp;').replaceAll('<','&lt;').replaceAll('"','&quot;'),modalSheet(){},openModal(){},
 sessionStorage:{getItem:k=>storage.get(k)||null,setItem:(k,v)=>storage.set(k,v),removeItem:k=>storage.delete(k)},
 api:async()=>[],post:(url,payload)=>{calls.push({url,payload});return new Promise(resolve=>resolvePost=resolve)}};
vm.createContext(c);for(const file of ['task-package-draft.js','task-package.js'])vm.runInContext(fs.readFileSync(process.argv[1]+'/'+file,'utf8'),c);
const source={package_id:'a'.repeat(32),manifest_revision:'version',attempts_revision:'attempts',row_ids:['r2'],scenario:'demo',cancelled:false};
const asset={id:'asset',name:'clip.mp4',size:10,sha256:'f'.repeat(64),parameter:'clip'};
const response={launched:false,counts:{total:4,included:1,excluded:3},included:[{source_row_id:'r2',attempt_count:0}],excluded:[{source_row_id:'r1',reason:'completed'},{source_row_id:'r3',reason:'unknown'},{source_row_id:'r4',reason:'attempted'}],
 draft:{scenario:'demo',csv:'serial,account_id,param:text,param:flag,file:clip\nA,account,original,false,clip.mp4',delimiter:',',mapping:{serial:'serial',account_id:'account_id','param:text':'param:text','param:flag':'param:flag','file:clip':'file:clip'},assets:{'clip.mp4':'asset'},requirements:{min_api:30,apps:[],emulator_policy:'unspecified'},
 remainder_source:source,rows:[{source_row_id:'r2',serial:'A',account_id:'account',params:{text:'original',flag:false,clip:'/remote/clip.mp4'},files:[asset]}]},
 validation:{valid:true,errors:[],rows:[{row_id:'new',source_row_id:'r2',line:2,serial:'A',errors:[],warnings:[]}]}};
const pkg={package_id:source.package_id,manifest_revision:'version',scenario:'demo',rows:[{row_id:'r2',status:'pending',attempts:[]}],can_start:false,cancelled:false};
(async()=>{
 c.tpOpen('demo',{entry:'detail'});let state=c.window.TP;state.package=pkg;c.tpRender();
 assert.ok(nodes.tpRoot.innerHTML.includes('Подготовить оставшиеся'));
 c.tpRemainderScenario('demo');assert.match(nodes.tpRoot.innerHTML,/<details id="tpRemainderOptions"[^>]* open/);
 const prep=c.tpPrepareRemainder();assert.match(nodes.tpRoot.innerHTML,/<details id="tpRemainderOptions"[^>]* open/);assert.ok(nodes.tpRoot.innerHTML.includes('Подготавливаю…'));assert.equal(calls.length,1);assert.equal(calls[0].url,'/api/task-packages/'+source.package_id+'/prepare-remainder');
 assert.deepEqual(calls[0].payload,{scenario:'demo',manifest_revision:'version'});
 resolvePost(response);await prep;
 assert.equal(state.package,null);assert.equal(state.preview,null);assert.equal(state.trial,'');assert.equal(state.pending,null);assert.equal(storage.size,0);
 assert.equal(calls.length,1,'prepare dispatched extra request');assert.ok(!nodes.mActs.innerHTML.includes('tpAccept'));
 assert.ok(nodes.tpRoot.innerHTML.includes('Подготовлено: 1'));assert.ok(nodes.tpRoot.innerHTML.includes('Пропущено: 3'));
 for(const label of ['Уже завершены','Результат неизвестен','Уже были попытки'])assert.ok(nodes.tpRoot.innerHTML.includes(label),label);
 c.S.scenarios[0].params.extra={type:'string'};c.tpRender();assert.ok(nodes.tpRoot.innerHTML.includes('Подготовить заново из результата'));assert.ok(!nodes.tpRoot.innerHTML.includes('openRunDialog('));delete c.S.scenarios[0].params.extra;
 assert.equal(state.grid.rows[0].values.text,'original');assert.equal(state.grid.rows[0].values.flag,'false');assert.equal(state.grid.rows[0].values.added,'new');
 assert.ok(!nodes.tpRoot.innerHTML.includes('Импортировать CSV вместо таблицы'));assert.ok(!nodes.tpRoot.innerHTML.includes('tpDraftColumn('));
 assert.ok(!nodes.tpRoot.innerHTML.includes('tpUploadAssets('));
 c.tpDraftCell(0,0,'edited,"new"\nline');c.tpDraftCell(0,-1,'changed');c.tpDraftCell(0,2,'other.mp4');c.tpDraftColumn(2,'param');c.tpDraftAccounts(false);
 assert.equal(state.grid.rows[0].account_id,'account');assert.equal(state.grid.rows[0].files.clip,'clip.mp4');assert.equal(state.grid.columns[2].mode,'file');assert.equal(state.grid.accounts,true);
 let payload=c.tpPreviewPayload(state);assert.deepEqual(payload.remainder_source,source);assert.equal(payload.assets['clip.mp4'],'asset');assert.ok(payload.csv.includes('edited,""new""\nline'));
 const captured=c.tpDraftCapture(state);assert.deepEqual(captured.remainder_source,source);assert.equal(captured.remainderReport.counts.excluded,3);
 c.tpOpen('demo',{entry:'detail'});c.tpOpen('demo',{resume:true});state=c.window.TP;
 assert.deepEqual(state.remainder_source,source);assert.equal(state.preview,null);assert.equal(state.grid.rows[0].values.text,'edited,"new"\nline');
 const preview=c.tpPreview();assert.equal(calls.at(-1).url,'/api/task-packages/preview');assert.deepEqual(calls.at(-1).payload.remainder_source,source);
 resolvePost({valid:false,headers:[],errors:[],rows:[]});await preview;
 assert.ok(calls.every(call=>call.url.endsWith('/prepare-remainder') || call.url.endsWith('/preview')));
 // A response from a closed owner must not replace the new dialog.
 c.tpOpen('demo',{entry:'detail'});state=c.window.TP;state.package=pkg;const stale=c.tpPrepareRemainder();c.tpOpen('demo',{entry:'detail'});const newer=c.window.TP;
 resolvePost(response);await stale;assert.equal(newer.grid,null);assert.equal(newer.package,null);
 console.log('DONE');
})().catch(error=>{console.error(error);process.exitCode=1});
''')


def test_prepare_empty_conflicts_and_preserved_source_values():
    run_js(r'''
const fs=require('fs'),vm=require('vm'),assert=require('assert');
const nodes={mTitle:{},mBody:{},mActs:{},tpRoot:{},modal:{classList:{contains:()=>true}}};
let reply,calls=0;
const c={window:{},console,S:{scenarios:[{key:'demo',params:{number:{type:'string'},text:{type:'textarea'}}}],devices:[]},
 $:id=>nodes[id],esc:String,modalSheet(){},openModal(){},sessionStorage:{getItem:()=>null},api:async()=>[],post:async()=>{calls++;if(reply instanceof Error)throw reply;return reply;}};
vm.createContext(c);for(const file of ['task-package-draft.js','task-package.js'])vm.runInContext(fs.readFileSync(process.argv[1]+'/'+file,'utf8'),c);
const source={package_id:'a'.repeat(32),manifest_revision:'version',attempts_revision:'attempts',row_ids:[],scenario:'demo',cancelled:false};
const pkg={package_id:source.package_id,manifest_revision:'version',scenario:'demo',rows:[{row_id:'r2',status:'pending',attempts:[]}],can_start:false,cancelled:false};
(async()=>{
 c.tpOpen('demo',{entry:'detail'});const state=c.window.TP;state.package=pkg;
 reply={launched:false,counts:{total:1,included:0,excluded:1},included:[],excluded:[{reason:'transferred'}],draft:{scenario:'demo',rows:[],remainder_source:source},validation:{valid:false,errors:[{message:'Нет заданий без попыток.'}],rows:[]}};
 await c.tpPrepareRemainder();assert.equal(state.package,pkg);assert.equal(state.grid,null);assert.equal(state.busy,false);assert.ok(nodes.tpRoot.innerHTML.includes('Подготовлено: 0'));assert.ok(nodes.tpRoot.innerHTML.includes('Уже перенесены в другой запуск: 1'));
 reply=Error('Состав исходного пакета изменился. Подготовьте остаток заново.');await c.tpPrepareRemainder();assert.equal(state.package,pkg);assert.match(state.error,/изменился/);assert.match(nodes.tpRoot.innerHTML,/<details id="tpRemainderOptions"[^>]* open/);assert.equal(state.busy,false);assert.equal(state.preview,null);
 reply={launched:true};await c.tpPrepareRemainder();assert.equal(state.package,pkg);assert.match(state.error,/подтвердить состав/);assert.equal(state.grid,null);
 assert.equal(c.tpRemainderHtml({...state,package:{...pkg,rows:[{status:'passed',attempts:[{}]}]}}),'');
 assert.equal(c.tpRemainderHtml({...state,package:{...pkg,rows:[{status:'pending',attempts:[],transferred_to_package_id:'child'}]}}),'');
 const draft={rows:[{source_row_id:'r1',serial:'A',account_id:'',params:{number:9007199254740993,text:'One,"two"\nthree'},files:[]}],
 csv:'serial,account_id,param:number,param:text\r\nA,,9007199254740993,"One,""two""\nthree"\r\n',delimiter:',',mapping:{serial:'serial',account_id:'account_id','param:number':'param:number','param:text':'param:text'}};
 const grid=c.tpDraftRemainderBuild(draft,c.S.scenarios[0]);assert.equal(grid.rows[0].values.number,'9007199254740993','original numeric text lost precision');assert.equal(grid.rows[0].values.text,'One,"two"\nthree');
 console.log('DONE');
})().catch(error=>{console.error(error);process.exitCode=1});
''')


def test_transferred_source_rows_are_navigation_not_pending_work():
    run_js(r'''
const fs=require('fs'),vm=require('vm'),assert=require('assert');
const actions={},c={window:{},S:{scenarios:[]},esc:String,$:()=>actions};vm.createContext(c);
vm.runInContext(fs.readFileSync(process.argv[1]+'/task-package.js','utf8'),c);
c.tpReadinessHtml=()=>'<div>READINESS</div>';c.tpReadinessFor=()=>null;
c.tpLaunchButton=(_state,action,label)=>`<button data-action="${action}">${label}</button>`;
const successor='b'.repeat(32),transferred={row_id:'2',line:3,serial:'A',status:'pending',attempts:[],transferred_to_package_id:successor};
const pkg={scenario:'Demo',rollout_mode:'waves',wave_size:5,trial_row_id:'1',can_start:false,cancelled:false,next_wave_count:1,snapshot_state:'completed',snapshot_available:false,
 rows:[{row_id:'1',line:2,serial:'A',status:'passed',attempts:[{clean_trial:true}]},transferred]};
pkg.wave_plan={first_wave_row_ids:['2'],known_total:0,unknown_rows:1};
const state={package:pkg,root:{},error:''};c.tpRenderPackage(state);
let html=state.root.innerHTML;
assert.ok(html.includes('class="tp-wave-history"'));assert.ok(html.includes('Передана в новый запуск'));assert.ok(html.includes('Передано: 1'));assert.ok(html.includes('Открыть новый запуск'));
assert.ok(html.includes(`data-package="${successor}"`));assert.ok(!html.includes('Не запускались:'));assert.ok(!html.includes('Поэтапный запуск:'));
assert.ok(!actions.innerHTML.includes('Остановить запуск'));assert.equal(c.tpCanCancel(pkg),false);assert.equal(c.tpNeedsAttention(transferred),false);
transferred.status='cancelled';assert.equal(c.tpNeedsAttention(transferred),false);
pkg.rows[0].status='unknown';pkg.rows[0].attempts=[{status:'unknown'}];c.tpRenderPackage(state);html=state.root.innerHTML;
assert.ok(html.includes('Результат неизвестен: 1'));assert.equal(c.tpNeedsAttention(pkg.rows[0]),true);
pkg.rows[0].status='failed';pkg.rows[0].retry_eligible=true;pkg.can_retry=true;c.tpRenderPackage(state);html=state.root.innerHTML;
assert.ok(html.includes('Ошибки: 1'));assert.ok(actions.innerHTML.includes('retry-failed'));
pkg.rows[0].status='running';assert.equal(c.tpCanCancel(pkg),true);
// A contradictory claim cannot hide a real attempt or an unknown outcome.
transferred.status='unknown';assert.equal(c.tpTransferredTo(transferred),'');assert.equal(c.tpNeedsAttention(transferred),true);
transferred.status='pending';transferred.attempts=[{}];assert.equal(c.tpTransferredTo(transferred),'');assert.equal(c.tpCanCancel(pkg),true);
console.log('DONE');
''')
