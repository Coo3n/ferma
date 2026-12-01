"""A per-phone table is only preparation; its draft never authorizes dispatch."""
from pathlib import Path
import subprocess
from _node import require_node

FRONTEND = Path(__file__).resolve().parents[2] / 'frontend/js'


def run_js(script):
    # Use the product's shared Russian plural helper in the isolated VM.
    script = script.replace("vm.createContext(c);", r"""vm.createContext(c);
vm.runInContext((()=>{const source=fs.readFileSync(process.argv[1]+'/scenarios.js','utf8');
return source.slice(source.indexOf('function declOfNum('),source.indexOf('\nfunction scenarioCard('));})(),c);
""")
    result = subprocess.run([require_node(), '-e', script, str(FRONTEND)], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    assert "DONE" in result.stdout, "Node exited before the async assertions completed"


def test_exact_table_model_and_csv_contract():
    run_js(r'''
const fs=require('fs'),vm=require('vm'),assert=require('assert');
const c={window:{},console};vm.createContext(c);
assert.ok(fs.existsSync(process.argv[1]+'/task-package-draft.js'),'draft module missing');
vm.runInContext(fs.readFileSync(process.argv[1]+'/task-package-draft.js','utf8'),c);
const handoff={scenario:'demo',serials:['A','B'],devices:[{serial:'A',name:'First'}],repeat:2,
 schema:{serial:{type:'string'},message:{type:'text'},number:{type:'number'},flag:{type:'bool'}},
 values:{serial:'true',message:'One,"two"\nthree',number:'9007199254740991.1',flag:'false'}};
const grid=c.tpDraftBuild(handoff);assert.deepEqual(Array.from(grid.rows,r=>r.serial),['A','A','B','B']);
assert.deepEqual(Array.from(grid.rows,r=>r.repeat),[1,2,1,2]);assert.equal(grid.phoneCount,2);
assert.equal(grid.rows[0].values.serial,'true');assert.equal(grid.rows[0].values.number,'9007199254740991.1');
handoff.values.message='mutated';handoff.serials.push('C');assert.equal(grid.rows.length,4);assert.equal(grid.rows[0].values.message,'One,"two"\nthree');
grid.rows[0].values.message='only first';assert.equal(grid.rows[1].values.message,'One,"two"\nthree');
const payload=c.tpDraftPayload(grid);assert.equal(payload.mapping.c0,'serial');assert.equal(payload.mapping.c1,'param:serial');
assert.ok(payload.csv.includes('"One,""two""\nthree"'));assert.ok(payload.csv.includes('9007199254740991.1'));
assert.equal(c.tpDraftBuild({...handoff,serials:[],repeat:1}).rows.length,0);
assert.throws(()=>c.tpDraftBuild({...handoff,serials:['A','B'],repeat:101}),/200/);
assert.throws(()=>c.tpDraftBuild({...handoff,repeat:1.5}),/Повтор/);
assert.throws(()=>c.tpDraftBuild({...handoff,schema:{password:{type:'string'}},values:{password:'secret'}}),/секрет/i);
assert.throws(()=>c.tpDraftBuild({...handoff,schema:{items:{default:[]}},values:{items:'[]'}}),/скаляр/i);
const typed=c.tpDraftBuild({...handoff,repeat:1,schema:{choice:{options:[true,false],default:true},unusual:{type:'custom',default:'text'}},values:{choice:'false',unusual:'raw'}});
assert.equal(typed.rows[0].values.choice,'false');assert.equal(typed.rows[0].values.unusual,'raw','backend accepts unknown scalar types');
const state={draftId:'d',scenario:'demo',grid,csv:payload.csv,mapping:payload.mapping,requirements:{min_api:'33',apps:[]},assets:[{id:'id',name:'clip.mp4'}],preview:{valid:true},commands:{accept:'old'},readiness:{receipt_id:'old'},trial:'1',wavePlan:{},busy:true};
const saved=c.tpDraftCapture(state);state.grid.rows[0].values.message='later';assert.equal(saved.grid.rows[0].values.message,'only first');
assert.ok(!('preview' in saved));assert.ok(!('commands' in saved));assert.ok(!('busy' in saved));assert.equal(saved.assets[0].id,'id');
assert.equal(c.tpDraftCapture({...state,package:{package_id:'accepted'}}),null);
console.log('DONE');
''')


def test_edit_resume_import_and_pending_ownership():
    run_js(r'''
const fs=require('fs'),vm=require('vm'),assert=require('assert');
const nodes={mTitle:{},mBody:{},mActs:{},tpRoot:{},modal:{classList:{contains:()=>true}},tpPreview:{focus(){}}};
const calls=[],storage=new Map(),events={};let assetReply=[],postResolve;
const c={window:{addEventListener:(name,fn)=>events[name]=fn},console,S:{scenarios:[{key:'demo',name:'Demo',params:{text:{type:'string'},flag:{type:'boolean'}}}],devices:[]},
 $:id=>nodes[id],esc:s=>String(s??'').replaceAll('&','&amp;').replaceAll('<','&lt;').replaceAll('"','&quot;'),modalSheet(){},openModal(){},
 crypto:{randomUUID:()=> 'command-one'},sessionStorage:{getItem:k=>storage.get(k)||null,setItem:(k,v)=>storage.set(k,v),removeItem:k=>storage.delete(k)},
 api:async url=>url==='/api/task-assets'?assetReply:url==='/api/task-packages'?[]:{package_id:'p',rows:[],requirements:null},
 post:(url,payload)=>{calls.push({url,payload});return new Promise(resolve=>postResolve=resolve)}};
vm.createContext(c);for(const file of ['task-package-draft.js','task-package.js'])vm.runInContext(fs.readFileSync(process.argv[1]+'/'+file,'utf8'),c);
const tick=()=>new Promise(setImmediate),handoff={scenario:'demo',serials:['A','B'],devices:[{serial:'A',name:'<Phone A>'}],repeat:2,schema:c.S.scenarios[0].params,values:{text:'initial',flag:'false'}};
async function open(options){nodes.tpRoot={};c.tpOpen('demo',options);await tick();return c.window.TP;}
(async()=>{
 let state=await open({handoff});assert.ok(state.grid,'handoff did not create an editable grid');assert.equal(state.grid.rows.length,4);
 assert.ok(nodes.tpRoot.innerHTML.includes('Редактируемая таблица заданий'));assert.ok(nodes.tpRoot.innerHTML.includes('&lt;Phone A>'));
 assert.ok(nodes.tpRoot.innerHTML.includes('tpDraftCell(0,0,this.value)'));assert.ok(nodes.tpRoot.innerHTML.includes('Повтор 2 из 2'));assert.equal(calls.length,0);
 state.preview={valid:true,rows:[]};state.readiness={receipt_id:'stale'};state.commands={accept:'stale'};
 const beforeHtml=nodes.tpRoot.innerHTML;c.tpDraftCell(0,0,'edited,"x"\nline');assert.equal(state.grid.rows[0].values.text,'edited,"x"\nline');assert.equal(state.grid.rows[1].values.text,'initial');
 assert.equal(state.preview,null);assert.equal(state.readiness,null);assert.deepEqual(Object.keys(state.commands),[]);assert.equal(nodes.tpRoot.innerHTML,beforeHtml,'editing replaced native input');
 state.assets=[{id:'asset',name:'clip.mp4',size:10,sha256:'abc'}];state.requirements={min_api:'33',emulator_policy:'physical_only',apps:[{package:'app',version_code:'10'}]};state.rollout_mode='waves';
 c.tpDraftColumn(0,'file');c.tpDraftCell(0,0,'clip.mp4');assert.equal(c.tpPreviewPayload(state).mapping.c1,'file:text');assert.equal(c.tpPreviewPayload(state).assets['clip.mp4'],'asset');
 c.tpDraftAccounts(true);c.tpDraftCell(0,-1,'account-one');assert.equal(state.grid.rows[0].account_id,'account-one');
 let warned=false;events.beforeunload({preventDefault(){warned=true}});assert.ok(warned,'unsaved preparation did not warn');
 // Opening an existing package and returning must preserve the preparation.
 await c.tpShow('existing');assert.equal(c.window.TP.package.package_id,'p');
 state=await open();assert.ok(state.draftChoice,'existing draft was silently replaced');c.tpDraftChoose(true);await tick();state=c.window.TP;
 assert.equal(state.grid.rows[0].values.text,'edited,"x"\nline');assert.equal(state.grid.rows[0].files.text,'clip.mp4');assert.equal(state.grid.rows[0].account_id,'account-one');assert.equal(state.assets[0].id,'asset');assert.equal(state.requirements.apps[0].package,'app');
 assert.equal(state.preview,null);assert.equal(state.trial,'');assert.equal(state.readiness,null);assert.equal(state.wavePlan,null);assert.deepEqual(Object.keys(state.commands),[]);assert.equal(state.busy,false);assert.equal(state.rollout_mode,'waves');
 // New incoming selection is held behind an explicit replacement choice.
 const incoming={...handoff,serials:['NEW'],values:{text:'held',flag:'false'}};await open({handoff:incoming});assert.ok(c.window.TP.draftChoice);incoming.values.text='mutated';assert.equal(c.window.TP.draftChoice.handoff.values.text,'held','deferred handoff not frozen');c.tpDraftChoose(true);await tick();assert.equal(c.window.TP.grid.rows[0].serial,'A');
 await c.tpList();assert.ok(nodes.tpRoot.innerHTML.includes('Продолжить незавершённую подготовку'));await open({resume:true});state=c.window.TP;
 // A schema change blocks preview, retaining all original values.
 c.S.scenarios[0].params.extra={type:'string'};const count=calls.length;await c.tpPreview();assert.equal(calls.length,count);assert.match(state.error,/изменились/);delete c.S.scenarios[0].params.extra;
 // A file-picker cancellation does not erase the grid. A readable replacement does.
 await c.tpFile(null);assert.ok(state.grid);
 c.tpDraftColumn(0,'param');const preview=c.tpPreview();assert.equal(calls.at(-1).url,'/api/task-packages/preview');
 const stale=state;await open();c.tpDraftChoose(true);await tick();state=c.window.TP;
 postResolve({valid:true,headers:['c0','c1','c2','c3'],rows:[],preview_id:'old'});await preview;
 assert.equal(state.preview,null);assert.equal(stale.preview,null,'closed-owner preview adopted');assert.equal(state.busy,false);
 // Recovery keeps the exact pending ID/payload, takes priority over draft UI.
 const pending={action:'accept',package_id:'',payload:{command_id:'same',preview_id:'p',preview_revision:'r'}};
 c.tpDraftRememberCommand(state,pending);c.tpPendingSave(pending);state.pending=pending;
 await c.tpList();assert.ok(nodes.mActs.innerHTML.includes('tpResume()'),'pending recovery hidden by list entry');
 const recovering=await open({handoff:{...handoff,serials:['IGNORED']}});assert.equal(recovering.pending.payload.command_id,'same');assert.ok(!recovering.draftChoice);assert.ok(!recovering.grid);
 const resumed=c.tpResume();assert.equal(calls.at(-1).payload.command_id,'same');assert.equal(calls.at(-1).url,'/api/task-packages');postResolve({package_id:'p'});await resumed;
 assert.equal(storage.size,0);await open();assert.ok(!c.window.TP.draftChoice,'accepted preparation retained a resumable duplicate');
 warned=false;events.beforeunload({preventDefault(){warned=true}});assert.equal(warned,false);
 state=await open({handoff});const importRequest=c.tpFile({name:'new.csv',size:12,text:async()=> 'serial\nC'});await tick();assert.equal(state.grid,null);assert.equal(state.csvFileName,'new.csv');
 postResolve({valid:false,headers:['serial'],rows:[]});await tick();postResolve({valid:false,headers:['serial'],rows:[]});await importRequest;
 assert.equal(state.csv,'serial\nC');assert.equal(calls.filter(call=>call.url==='/api/task-packages').length,1,'preparation unexpectedly dispatched');
 assert.equal(storage.size,0,'draft persisted CSV/values');
console.log('DONE');
})().catch(error=>{console.error(error);process.exitCode=1});
''')


def test_textarea_schema_uses_native_multiline_editor_and_counts():
    run_js(r'''
const fs=require('fs'),vm=require('vm'),assert=require('assert');
const schema={channels:{type:'textarea'}};
const c={window:{},console,S:{scenarios:[{key:'demo',name:'Demo',params:schema}]},esc:String,tpFileParams:()=>[]};
vm.createContext(c);
vm.runInContext(fs.readFileSync(process.argv[1]+'/task-package-draft.js','utf8'),c);
for(const value of ['', 'single line', 'first\nsecond']) {
 const grid=c.tpDraftBuild({scenario:'demo',serials:['A'],repeat:1,schema,values:{channels:value}});
 const state={scenario:'demo',grid,assets:[],mapping:{c0:'serial',c1:'param:channels'}};
 const cell=c.tpDraftCellHtml(state,grid.rows[0],0,grid.columns[0],0);
 assert.match(cell,/<textarea\b/,'textarea schema must use a native multiline editor even without a newline');
 assert.ok(!cell.includes('<input'),'textarea schema was rendered as single-line input');
 assert.ok(cell.includes('>'+value+'</textarea>'),'multiline value changed during rendering');
 assert.equal(grid.rows[0].values.channels,value);
 assert.ok(c.tpDraftPayload(grid).csv.includes('"'+value+'"'),'CSV lost textarea value/newlines');
}
for(const [phones,repeat,expected] of [[1,1,'1 телефон · 1 задание'],[2,2,'2 телефона · 4 задания'],[5,1,'5 телефонов · 5 заданий'],[11,1,'11 телефонов · 11 заданий'],[21,1,'21 телефон · 21 задание']]) {
 const grid=c.tpDraftBuild({scenario:'demo',serials:Array.from({length:phones},(_,i)=>'phone-'+i),repeat,schema,values:{channels:''}});
 const html=c.tpDraftGridHtml({scenario:'demo',grid,assets:[],mapping:{c0:'serial',c1:'param:channels'}});
 assert.ok(html.includes(expected),expected+' missing');
}
console.log('DONE');
''')


def test_grid_preview_has_one_table_all_row_evidence_and_safe_trial_edits():
    run_js(r'''
const fs=require('fs'),vm=require('vm'),assert=require('assert');
const nodes={mTitle:{},mBody:{},mActs:{},tpRoot:{},modal:{classList:{contains:()=>true}},tpPreview:{innerHTML:''}};
const c={window:{},console,S:{scenarios:[{key:'demo',name:'Demo',params:{message:{type:'string'}}}],devices:[]},
 $:id=>nodes[id],esc:s=>String(s??'').replaceAll('&','&amp;').replaceAll('<','&lt;').replaceAll('"','&quot;'),modalSheet(){},openModal(){},
 sessionStorage:{getItem:()=>null},api:async()=>[],post(){throw Error('editing/selection must not dispatch')}};
vm.createContext(c);for(const file of ['task-package-draft.js','task-package.js'])vm.runInContext(fs.readFileSync(process.argv[1]+'/'+file,'utf8'),c);
c.tpOpen('demo',{handoff:{scenario:'demo',serials:['A','B'],repeat:1,schema:c.S.scenarios[0].params,values:{message:'start'}}});
const state=c.window.TP;
state.preview={valid:false,errors:['GLOBAL issue'],rows:[
 {row_id:'one',line:2,serial:'A',params_preview:{message:'JSON MUST NOT APPEAR'},errors:[{column:'serial',message:'Phone is offline'},{column:'account_id',message:'Binding missing'},{column:'param:message',message:'Bad field'},{column:'',message:'General row failure'}],warnings:['Warning even with errors'],files:[{id:'asset',name:'clip.mp4',size:10,parameter:'message',remote_path:'/data/clip.mp4'}]},
 {row_id:'two',line:3,serial:'B',params_preview:{message:'start'},errors:[],warnings:['Second warning']}]};
c.tpRender();let html=nodes.tpRoot.innerHTML;
assert.equal((html.match(/<table>/g)||[]).length,1,'preview duplicated the editable table');
assert.ok(!html.includes('JSON MUST NOT APPEAR'),'preview exposes a second JSON representation');
for(const text of ['GLOBAL issue','Phone is offline','Binding missing','Bad field','General row failure','Warning even with errors','Second warning','clip.mp4','Не передан · при запуске строки','/data/clip.mp4'])assert.ok(html.includes(text),'lost evidence: '+text);
const first=html.match(/<tr><th scope="row">[\s\S]*?<\/tr>/)?.[0];assert.ok(first.includes('General row failure') && first.includes('clip.mp4'),'evidence detached from owning row');
assert.match(first,/<input[^>]*type="radio"[^>]*disabled/,'errored row remains selectable');
state.preview={...state.preview,valid:true,errors:[],rows:state.preview.rows.map(row=>({...row,errors:[]}))};state.trial='one';
c.tpReadinessHtml=()=>'<section>READINESS KEPT</section>';c.tpWavePlanHtml=()=>'<section>WAVE PLAN KEPT</section>';c.tpLoadWavePlan=()=>{};
c.tpRender();html=nodes.tpRoot.innerHTML;
assert.equal((html.match(/<table>/g)||[]).length,1);assert.ok(html.includes('READINESS KEPT'));assert.ok(html.includes('WAVE PLAN KEPT'));assert.ok(html.includes('tpRollout(this.value)'));
const radio=html.match(/<input[^>]*type="radio"[^>]*value="two"[^>]*>/)?.[0];assert.ok(radio,'clean trial radio missing');
const handler=radio.match(/onchange="([^"]+)"/)[1];vm.runInContext('(function(){'+handler+'}).call({value:"two"})',c);assert.equal(state.trial,'two');
// A real edit invalidates every old status/radio but leaves the cell DOM alone.
const staleStatus={textContent:'stale green'},staleTrial={hidden:false},staleRadio={disabled:false,checked:true},error={hidden:false};
nodes.tpRoot.querySelectorAll=selector=>selector==='.tp-draft-status'?[staleStatus]:selector==='.tp-draft-trial'?[staleTrial]:selector==='input[name="tpTrial"]'?[staleRadio]:selector==='.tp-draft-cell-error'?[error]:[];
nodes.tpRoot.querySelector=()=>null;nodes.tpAccept={disabled:false,hidden:false};
state.readiness={receipt_id:'old'};state.commands={accept:'old'};const before=nodes.tpRoot.innerHTML;
c.tpDraftCell(0,0,'edited');assert.equal(nodes.tpRoot.innerHTML,before,'keypress replaced native table');assert.equal(state.preview,null);assert.equal(state.trial,'');assert.equal(state.readiness,null);assert.deepEqual(Object.keys(state.commands),[]);
assert.equal(staleTrial.hidden,true);assert.equal(staleRadio.disabled,true);assert.equal(staleRadio.checked,false);assert.equal(error.hidden,true);assert.match(staleStatus.textContent,/проверьте заново/i);assert.equal(nodes.tpAccept.hidden,true);
c.tpTrial('two');assert.equal(state.trial,'','stale radio callback restored a trial');
// CSV stays on the existing preview representation.
const csvHtml=c.tpPreviewHtml({valid:false,rows:[{row_id:'one',line:2,serial:'A',params_preview:{message:'CSV JSON retained'},errors:[]}]},{busy:false,trial:'',grid:null});
assert.ok(csvHtml.includes('CSV JSON retained'));assert.equal((csvHtml.match(/<table>/g)||[]).length,1);
console.log('DONE');
''')
