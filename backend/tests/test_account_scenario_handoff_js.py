"""Selected saved accounts retain exact identity through preparation only."""
from pathlib import Path
import subprocess
from _node import require_node

JS = Path(__file__).resolve().parents[2] / 'frontend/js'

def run_js(body):
    setup = r'''
const fs=require('fs'),vm=require('vm'),assert=require('assert');
const nodes=new Proxy({}, {get:(o,k)=>o[k] ||= {value:'',dataset:{},hidden:false,disabled:false,innerHTML:'',textContent:'',focus(){},contains(){return false},setAttribute(){},removeAttribute(){},classList:{contains(){return true}},querySelectorAll(){return []}}});
const calls=[],toasts=[];
const c={window:{addEventListener(){}},document:{addEventListener(){},querySelectorAll(){return []}},console,setTimeout(){},clearTimeout(){},setInterval(){},
 t:k=>k,esc:s=>String(s??''),PLATFORM_NAMES:{vk:'VK',tg:'Telegram'},$:id=>nodes[id],setText:(el,s)=>el.textContent=s,setHTML:(el,s)=>el.innerHTML=s,
 disableWithReason:(el,d)=>{if(el)el.disabled=d},toast:m=>toasts.push(m),openModal(){},closeModal(){},modalSheet(){},
 S:{devices:[{serial:'A',online:true},{serial:'B',online:false}],scenarios:[{key:'vk',name:'VK scenario',params:{},needs_accounts:['vk']}],selected:new Set(),hidden:new Set()},FLEET:{},store:{get:()=>'',set(){}},
 paramsFormHtml:()=>'',paramsRead:()=>({}),rdReadinessInvalidate(){},rdReadinessQueue(){},rdReadinessRender(){},tpFileParams:()=>[],post(){throw Error('preparation must not dispatch')},
 declOfNum:(n,words)=>words[0]};
vm.createContext(c);for(const file of ['accounts.js','rundialog.js','task-package-draft.js'])vm.runInContext(fs.readFileSync(process.argv[1]+'/'+file,'utf8'),c);
const A=c.window.ACC;
'''
    r=subprocess.run([require_node(),'-e',setup+body,str(JS)],capture_output=True,text=True)
    assert r.returncode==0,r.stderr
    assert 'DONE' in r.stdout


def test_selection_saved_projection_and_pending_guards():
    run_js(r'''
A.items=[{id:'one',serial:'A',platform:'vk',login:'PRIVATE',password:'SECRET'},{id:'two',serial:'B',platform:'vk'},{id:'three',serial:'A',platform:'vk'}];
A.sel=new Set(['one','two','three','missing']);A.query='one';
c.openRunDialog=opts=>calls.push(opts);
c.accOpen=id=>{A.active=id};c.renderAccounts=()=>{};
assert.equal(typeof c.accPrepareScenario,'function','selection has no preparation action');
c.accPrepareScenario();
assert.deepEqual(JSON.parse(JSON.stringify(calls[0].accountTargets)),[{account_id:'one',serial:'A',platform:'vk'},{account_id:'two',serial:'B',platform:'vk'},{account_id:'three',serial:'A',platform:'vk'},{account_id:'missing',serial:'',platform:'',missing:true}]);
assert.ok(!JSON.stringify(calls).includes('PRIVATE'));assert.ok(!JSON.stringify(calls).includes('SECRET'));
A.drafts.set('one',{platform:'tg'});c.accPrepareScenario();assert.equal(calls.length,1,'dirty selected editor must be resolved');A.drafts.clear();
for(const key of ['saving','binding']){A[key].add('one');c.accPrepareScenario();A[key].clear();assert.equal(calls.length,1);}
A.bulkBusy=true;c.accPrepareScenario();assert.equal(calls.length,1);A.bulkBusy=false;
assert.equal(A.sel.size,4);console.log('DONE');
''')


def test_dirty_selection_recovery_opens_only_blocker_and_preserves_exact_scope():
    run_js(r'''
A.items=[{id:'one',serial:'A',platform:'vk',login:'alice'},
 {id:'two',serial:'B',platform:'vk',login:'bob'}];
A.sel=new Set(['one','two']);A.active='two';A.query='bob';nodes.accSearch.value='bob';
A.drafts.set('one',{login:'alice edited'});A.drafts.set('two',{note:'bob draft'});
let renders=0,opened=[],focused=[];
c.renderAccounts=()=>{renders++};c.accOpen=(id,user)=>{A.active=id;A.opened=user;opened.push(id);c.accEditorFeedback()};
const fields=['login','note'].map(edit=>({dataset:{edit},focus:()=>focused.push(edit)}));
c.document.querySelectorAll=()=>fields;
c.openRunDialog=opts=>calls.push(opts);
c.accPrepareScenario();
assert.deepEqual(opened,['one']);assert.equal(A.opened,true);assert.equal(renders,1);
assert.equal(A.query,'');assert.equal(nodes.accSearch.value,'');assert.deepEqual([...A.sel],['one','two']);
assert.equal(A.drafts.get('one').login,'alice edited');assert.equal(focused[0],'login');
assert.match(nodes.accEditError.textContent,/Подготовить сценарий/);assert.equal(calls.length,0);
// Reverting/saving the first blocker does not dispatch; the next explicit action checks current state.
A.drafts.delete('one');c.accEditorFeedback();assert.equal(nodes.accEditError.textContent,'');assert.equal(calls.length,0);
A.query='bob';nodes.accSearch.value='bob';c.accPrepareScenario();
assert.deepEqual(opened,['one','two']);assert.equal(A.query,'bob','visible blocker must not clear filters');
assert.equal(renders,1);assert.equal(focused[1],'note');
A.saving.add('two');c.accPrepareScenario();assert.equal(opened.length,2);assert.equal(calls.length,0);A.saving.clear();
A.errors.set('two','Save failed');c.accEditorFeedback();assert.equal(nodes.accEditError.textContent,'Save failed');
A.errors.clear();A.drafts.delete('two');A.items[1].serial='UPDATED';c.accEditorFeedback();
c.accPrepareScenario();assert.equal(calls.length,1);
assert.deepEqual(JSON.parse(JSON.stringify(calls[0].accountTargets)),[
 {account_id:'one',serial:'A',platform:'vk'},{account_id:'two',serial:'UPDATED',platform:'vk'}]);
assert.deepEqual([...A.sel],['one','two']);console.log('DONE');
''')


def test_dirty_editor_replaces_delete_with_real_discard_and_restores_after_save():
    run_js(r'''
A.items=[{id:'one',serial:'A',platform:'vk',login:'alice'}];A.active='one';A.sel=new Set(['one']);
c.renderAccounts=()=>c.accEditorFeedback();c.renderAccDetail=()=>c.accEditorFeedback();c.accRefreshDraftMarks=()=>{};
(async()=>{
c.accEditorFeedback();assert.equal(nodes.accDelete.hidden,false);
c.accDraftSet('login','alice changed');assert.equal(nodes.accDelete.hidden,true);assert.equal(nodes.accReset.hidden,false);
A.prepareBlockedId='one';c.accEditorFeedback();
assert.equal(nodes.accSaveState.textContent,'accounts.unsaved','screen reader status must retain draft state');
assert.equal(nodes.accSaveState.className,'acc-status-sr');
A.saving.add('one');c.accEditorFeedback();assert.equal(nodes.accSaveState.className,'');assert.equal(nodes.accSaveState.textContent,'accounts.saving');A.saving.clear();
c.accResetDetail();assert.equal(A.drafts.has('one'),false);assert.equal(nodes.accDelete.hidden,false);assert.equal(nodes.accReset.hidden,true);
assert.equal(nodes.accSaveState.className,'');
c.accDraftSet('login','alice saved');let posts=0;c.api=async()=>{posts++;return {...A.items[0],login:'alice saved'}};
await c.accSaveDetail();assert.equal(posts,1);assert.equal(A.items[0].login,'alice saved');
assert.equal(nodes.accDelete.hidden,false);assert.equal(nodes.accReset.hidden,true);assert.equal(A.drafts.size,0);
console.log('DONE');})().catch(e=>{console.error(e);process.exitCode=1});
''')


def test_exact_rows_limits_locked_identity_compatibility_and_resume():
    run_js(r'''
const targets=[{account_id:'one',serial:'A',platform:'vk'},{account_id:'two',serial:'A',platform:'vk'},{account_id:'unbound',serial:'',platform:'vk'},{account_id:'gone',serial:'',platform:'',missing:true}];
const handoff={scenario:'vk',serials:['A'],accountTargets:targets,repeat:2,schema:{},values:{}};
const grid=c.tpDraftBuild(handoff);
assert.equal(grid.rows.length,8,'deduplicated or dropped selected account rows');assert.equal(grid.accounts,true);
assert.deepEqual(Array.from(grid.rows,r=>[r.account_id,r.serial]),[['one','A'],['one','A'],['two','A'],['two','A'],['unbound',''],['unbound',''],['gone',''],['gone','']]);
assert.throws(()=>c.tpDraftBuild({...handoff,repeat:51}),/200/);
const payload=c.tpDraftPayload(grid);assert.equal(payload.mapping.c1,'account_id');assert.ok(payload.csv.includes('"A","two"'));
targets[0].serial='MUTATED';assert.equal(grid.rows[0].serial,'A');
const state={draftId:'old',scenario:'vk',grid,...payload};c.TP=state;c.tpCurrent=()=>true;c.tpChange=()=>{};
c.tpDraftCell(0,-1,'replacement');c.tpDraftAccounts(false);assert.equal(grid.rows[0].account_id,'one');assert.equal(grid.accounts,true);
const html=c.tpDraftGridHtml(state);assert.ok(html.includes('не привязан'));assert.ok(html.includes('недоступен'));assert.ok(html.includes('Исключить'));
const prepared=c.tpDraftPrepare(state,'vk',{handoff:{...handoff,accountTargets:[{account_id:'new',serial:'B',platform:'vk'}]}},null);assert.ok(prepared.draftChoice);
const resumed=c.tpDraftPrepare(null,'vk',{resume:true},null);assert.equal(resumed.grid.rows.length,8);assert.equal(resumed.grid.rows[0].account_id,'one');
const mixed=c.tpDraftBuild({...handoff,accountTargets:[{account_id:'a',serial:'A',platform:'vk'},{account_id:'b',serial:'B',platform:'tg'}],repeat:1});
assert.match(c.tpDraftSchemaIssue({scenario:'vk',grid:mixed}),/платформ/);
c.S.scenarios[0].needs_accounts=['tg'];assert.match(c.tpDraftSchemaIssue(state),/платформ/);
c.S.scenarios[0].needs_accounts=['vk','tg'];assert.match(c.tpDraftSchemaIssue(state),/платформ/);
console.log('DONE');
''')


def test_account_run_form_is_preparation_and_preserves_owner():
    run_js(r'''
const targets=[{account_id:'one',serial:'A',platform:'vk'},{account_id:'two',serial:'B',platform:'vk'},{account_id:'three',serial:'A',platform:'vk'}];
c.openRunDialog({accountTargets:targets});
assert.ok(nodes.mActs.innerHTML.includes('rdOpenTable()'));assert.ok(!nodes.mActs.innerHTML.includes('rdGo()'));
assert.ok(nodes.mBody.innerHTML.includes('Подготовка'));assert.ok(!nodes.rdWho.innerHTML.includes('Изменить телефоны'));
const original=nodes.rdScen;targets[0].serial='MUTATED';c.tpOpen=(scenario,opts)=>calls.push(opts);
c.rdOpenTable();assert.equal(calls.length,1);assert.deepEqual(JSON.parse(JSON.stringify(calls[0].handoff.accountTargets)),[{account_id:'one',serial:'A',platform:'vk'},{account_id:'two',serial:'B',platform:'vk'},{account_id:'three',serial:'A',platform:'vk'}]);
c.rdGo();c.rdAutobind('vk');assert.equal(calls.length,1);
// Replacing the modal owner cannot reuse the previous account selection.
nodes.rdScen={value:'vk'};c.rdOpenTable();assert.equal(calls.length,1);
assert.equal(original._rdAccountTargets.length,3);console.log('DONE');
''')


def test_stale_saved_binding_and_explicit_exclusion_preserve_other_rows():
    run_js(r'''
A.loaded=true;A.items=[{id:'one',serial:'A',platform:'vk'},{id:'two',serial:'B',platform:'vk'}];
const grid=c.tpDraftBuild({scenario:'vk',schema:{},accountTargets:[{account_id:'one',serial:'A',platform:'vk'},{account_id:'two',serial:'B',platform:'vk'}]});
const state={scenario:'vk',grid};c.TP=state;c.tpCurrent=()=>true;c.tpChange=()=>{};
assert.equal(c.tpDraftSchemaIssue(state),'');A.items[0].serial='NEW';
assert.match(c.tpDraftSchemaIssue(state),/привязка изменились/);assert.equal(grid.rows[0].serial,'A','stale binding must not silently update');
c.tpDraftExcludeAccount(0);assert.equal(grid.rows.length,1);assert.equal(grid.rows[0].account_id,'two');assert.equal(c.tpDraftSchemaIssue(state),'');
A.saving.add('two');assert.match(c.tpDraftSchemaIssue(state),/сохранения/);A.saving.clear();
A.drafts.set('two',{note:'changed'});assert.match(c.tpDraftSchemaIssue(state),/несохранённые/);A.drafts.clear();
A.items=[];assert.match(c.tpDraftSchemaIssue(state),/изменились/);assert.equal(grid.rows[0].account_id,'two');
state.busy=true;c.tpDraftExcludeAccount(0);assert.equal(grid.rows.length,1);state.busy=false;state.pending={};c.tpDraftExcludeAccount(0);assert.equal(grid.rows.length,1);
console.log('DONE');
''')


def test_reload_does_not_silently_drop_selected_deleted_record():
    run_js(r'''
A.sel=new Set(['kept','removed']);A.items=[{id:'kept',serial:'A',platform:'vk'},{id:'removed',serial:'B',platform:'vk'}];
c.api=async()=>[{id:'kept',serial:'A',platform:'vk'}];c.renderAccounts=()=>{};c.openRunDialog=opts=>calls.push(opts);
(async()=>{await c.loadAccounts();assert.deepEqual([...A.sel],['kept','removed']);c.accPrepareScenario();
assert.equal(calls[0].accountTargets.length,2);assert.equal(calls[0].accountTargets[1].account_id,'removed');assert.equal(calls[0].accountTargets[1].missing,true);console.log('DONE');})().catch(e=>{console.error(e);process.exitCode=1});
''')


def test_actual_preview_then_changed_binding_blocks_both_accept_entry_points():
    run_js(r'''
const storage=new Map();c.sessionStorage={getItem:k=>storage.get(k)||null,setItem:(k,v)=>storage.set(k,v),removeItem:k=>storage.delete(k)};
c.crypto={randomUUID:()=>{throw Error('blocked accept must not allocate a command')}};c.api=async()=>[];
vm.runInContext(fs.readFileSync(process.argv[1]+'/task-package.js','utf8'),c);
A.loaded=true;A.items=[{id:'one',serial:'A',platform:'vk'}];
c.post=async(url,payload)=>{calls.push({url,payload});if(url==='/api/task-packages/preview')return {valid:true,preview_id:'preview',preview_revision:'rev',headers:['c0','c1'],rows:[{row_id:'1',line:2,serial:'A',account_id:'one',errors:[],warnings:[]}]};
 if(url==='/api/devices/readiness')return {receipt_id:'receipt',devices:{A:{status:'measured',age_ms:0,report:{signals:[]}}}};
 throw Error('unexpected command '+url)};
(async()=>{
c.tpOpen('vk',{handoff:{scenario:'vk',schema:{},accountTargets:[{account_id:'one',serial:'A',platform:'vk'}]}});
await new Promise(setImmediate);await c.tpPreview();const state=c.window.TP;
assert.equal(state.preview.valid,true);assert.equal(state.trial,'1');assert.equal(calls[0].payload.mapping.c1,'account_id');assert.ok(calls[0].payload.csv.includes('"A","one"'));
A.items[0].serial='CHANGED';const before=calls.length;
await c.tpPrepareCommand('accept');assert.equal(calls.length,before);assert.match(state.error,/привязка изменились/);
state.error='';await c.tpCommand('accept');assert.equal(calls.length,before);assert.match(state.error,/привязка изменились/);
assert.equal(storage.size,0);assert.equal(state.grid.rows[0].serial,'A');assert.equal(state.grid.rows[0].account_id,'one');
console.log('DONE');})().catch(e=>{console.error(e);process.exitCode=1});
''')


def test_account_csv_replacement_is_blocked_but_pending_command_is_reconciled():
    run_js(r'''
const storage=new Map();c.sessionStorage={getItem:k=>storage.get(k)||null,setItem:(k,v)=>storage.set(k,v),removeItem:k=>storage.delete(k)};
c.crypto={randomUUID:()=>{throw Error('recovery must reuse original command')}};c.api=async()=>[];
vm.runInContext(fs.readFileSync(process.argv[1]+'/task-package.js','utf8'),c);
A.loaded=true;A.items=[{id:'one',serial:'A',platform:'vk'}];
(async()=>{
c.tpOpen('vk',{handoff:{scenario:'vk',schema:{},accountTargets:[{account_id:'one',serial:'A',platform:'vk'}]}});
await new Promise(setImmediate);const state=c.window.TP,originalCsv=state.csv;let read=false;
await c.tpFile({name:'other.csv',size:10,text:async()=>{read=true;return 'serial\nOTHER'}});
assert.equal(read,false);assert.equal(state.csv,originalCsv);assert.equal(state.grid.rows[0].account_id,'one');assert.match(state.error,/аккаунт/);
const pending={action:'accept',package_id:'',payload:{command_id:'original-command',preview_id:'preview',preview_revision:'rev',trial_row_id:'1'}};
c.tpPendingSave(pending);state.pending=pending;A.items[0].serial='CHANGED';
c.post=async(url,payload)=>{calls.push({url,payload});return {package_id:'synthetic-package'}};
c.api=async url=>({package_id:'synthetic-package',rows:[]});
await c.tpPrepareCommand('accept');assert.equal(calls.length,1);assert.equal(calls[0].url,'/api/task-packages');assert.deepEqual(calls[0].payload,pending.payload);
assert.equal(storage.size,0);assert.equal(state.package.package_id,'synthetic-package');assert.equal(state.pending,null);
console.log('DONE');})().catch(e=>{console.error(e);process.exitCode=1});
''')


def test_account_scenario_switch_keeps_parameter_input_and_normal_table_access():
    run_js(r'''
// Use the owning form renderer: changing scenarios must reveal real editable fields.
const source=fs.readFileSync(process.argv[1]+'/scenarios.js','utf8');
vm.runInContext(source.slice(source.indexOf('function paramField('),source.indexOf('/* Что нужно сценарию')),c);
c.S.scenarios.push({key:'with-params',name:'With parameters',needs_accounts:['vk'],params:{count:{type:'number',label:'Количество',default:3}}});
c.tpOpen=(scenario,opts)=>calls.push({scenario,...opts});
c.openRunDialog({scenario:'vk',accountTargets:[{account_id:'one',serial:'A',platform:'vk'}]});
assert.equal(nodes.rdParameters.hidden,true,'empty account preparation section should not occupy space');
nodes.rdScen.value='with-params';c.rdScenarioChanged();
assert.equal(nodes.rdParameters.hidden,false,'parameterized scenario needs its editable inputs');
assert.ok(nodes.rdParams.innerHTML.includes('id="rd_count"'));nodes.rd_count.value='7';c.rdOpenTable();
assert.equal(calls[0].handoff.values.count,'7');assert.equal(calls[0].handoff.accountTargets[0].account_id,'one');
nodes.rdScen.value='vk';c.rdScenarioChanged();assert.equal(nodes.rdParameters.hidden,true);assert.equal(nodes.rdParams.innerHTML,'');
// The ordinary device flow uses this section to enter the per-phone table even without parameters.
c.openRunDialog({scenario:'vk',serials:['A']});assert.equal(nodes.rdParameters.hidden,false);c.rdOpenTable();
assert.equal(calls[1].scenario,'vk');assert.deepEqual(Array.from(calls[1].handoff.serials),['A']);assert.equal(calls[1].handoff.accountTargets,undefined);
console.log('DONE');
''')


def test_account_first_table_keeps_identity_errors_and_distinct_accessible_targets():
    run_js(r'''
A.loaded=true;A.items=[{id:'one',serial:'A',platform:'vk',login:'First account'},{id:'two',serial:'A',platform:'vk',login:'Second account'}];
const schema={message:{type:'string',label:'Сообщение'}};c.S.scenarios[0].params=schema;
const grid=c.tpDraftBuild({scenario:'vk',schema,accountTargets:[{account_id:'one',serial:'A',platform:'vk'},{account_id:'two',serial:'A',platform:'vk'}],devices:[{serial:'A',name:'Phone A'}]});
const state={scenario:'vk',grid,...c.tpDraftPayload(grid),preview:{valid:false,rows:[{row_id:'1',errors:[{column:'account_id',message:'Binding mismatch'}]},{row_id:'2',errors:[]}]}};
c.tpErrorText=errors=>errors.map(e=>e.message).join(' · ');
const before=c.tpDraftPayload(grid),html=c.tpDraftGridHtml(state);
assert.ok(html.includes('scope="col">Аккаунт'));assert.ok(html.indexOf('scope="col">Аккаунт')<html.indexOf('scope="col">Телефон'),'account identity must precede its device');
assert.ok(html.includes('First account'));assert.ok(html.includes('Second account'));
assert.ok(html.indexOf('First account')<html.indexOf('<strong>Phone A</strong>'));
assert.ok(html.includes('value="one"'));assert.ok(html.includes(' readonly'));assert.ok(html.includes('Binding mismatch'));
assert.equal((html.match(/id="tpDraftCell-0--1"/g)||[]).length,1,'account input duplicated after reordering');
assert.match(html,/aria-label="First account[^"]*Сообщение"/);assert.match(html,/aria-label="Second account[^"]*Сообщение"/);
assert.match(html,/aria-label="Проба: First account/);assert.match(html,/aria-label="Проба: Second account/);
assert.deepEqual(c.tpDraftPayload(grid),before,'display order changed serialized binding');
assert.ok(!JSON.stringify(grid).includes('First account'),'display label leaked into snapshot');
A.items=[];assert.ok(c.tpDraftGridHtml(state).includes('<strong>one</strong>'),'missing current account must keep exact identity');
console.log('DONE');
''')


def test_excluding_all_account_rows_gives_empty_selection_not_platform_mismatch():
    run_js(r'''
const grid=c.tpDraftBuild({scenario:'vk',schema:{},accountTargets:[{account_id:'one',serial:'A',platform:'vk'}]});
const state={scenario:'vk',grid};c.TP=state;c.tpCurrent=()=>true;c.tpChange=()=>{};
c.tpDraftExcludeAccount(0);
assert.equal(grid.rows.length,0);assert.match(c.tpDraftAccountIssue(state),/строки исключены/);
const html=c.tpDraftGridHtml(state);assert.ok(!html.includes('нужна одна платформа'));assert.ok(!html.includes('Закройте пакет'));
assert.ok(!html.includes('tpOpen(TP.scenario)'),'empty account selection must not send user to CSV import');
console.log('DONE');
''')


def test_readonly_account_table_has_no_edit_prompt_and_one_identity_disclosure():
    run_js(r'''
const handoff={scenario:'vk',schema:{},accountTargets:[{account_id:'one',serial:'A',platform:'vk'}],devices:[{serial:'A',name:'Phone A'}]};
const state=c.tpDraftPrepare(null,'vk',{handoff},null),html=c.tpDraftGridHtml(state);
assert.ok(html.includes('нет индивидуальных параметров'));assert.ok(!html.includes('Измените нужные ячейки'));
assert.equal((html.match(/<details>/g)||[]).length,1,'account and phone identity should share one disclosure');
assert.ok(html.includes('ID аккаунта'));assert.ok(html.includes('ID телефона'));assert.ok(html.includes('<code>A</code>'));
assert.ok(!/<td class="tp-draft-phone">[\s\S]*?<details>[\s\S]*?<\/td>/.test(html),'phone cell adds a second disclosure');
const restored=c.tpDraftPrepare(state,'vk',{resume:true},null);assert.ok(c.tpDraftGridHtml(restored).includes('Подготовка восстановлена'));
console.log('DONE');
''')


def test_data_mode_prepares_phone_rows_without_dispatch_and_resets_on_normal_entry():
    run_js(r'''
c.tpOpen=(scenario,opts)=>calls.push({scenario,...opts});
c.openRunDialog({scenario:'vk',serials:['A','B'],dataMode:true});
assert.ok(nodes.mActs.innerHTML.includes('rdOpenTable()'));assert.ok(!nodes.mActs.innerHTML.includes('rdGo()'));
assert.equal(nodes.rdParameters.hidden,true);assert.ok(nodes.rdWho.innerHTML.includes('Изменить телефоны'));
c.rdGo();c.rdAutobind('vk');assert.equal(calls.length,0);
c.rdOpenTable();assert.deepEqual(Array.from(calls[0].handoff.serials),['A','B']);assert.equal(calls[0].handoff.accountTargets,undefined);
c.openRunDialog({scenario:'vk',serials:['A']});assert.ok(nodes.mActs.innerHTML.includes('rdGo()'));assert.equal(nodes.rdParameters.hidden,false);
console.log('DONE');
''')


def test_mixed_accounts_are_split_by_explicit_platform_only():
    run_js(r"""
A.items=[{id:'one',serial:'A',platform:'vk',login:'one'}, {id:'two',serial:'B',platform:'tg',login:'two'}];
A.sel=new Set(['two','one']);
c.S.scenarios.push({key:'two-platforms',name:'Unsupported',needs_accounts:['vk','tg']});
c.renderAccSelBar();
assert.match(nodes.accSelBar.innerHTML,/Разные платформы/);
assert.match(nodes.accSelBar.innerHTML,/Telegram · 1 — нет сценария/);
assert.ok(nodes.accSelBar.innerHTML.includes('data-platform="vk"'));
c.accPrepareScenario();assert.equal(nodes.rdScen._rdAccountTargets,undefined);
c.accPrepareScenario('vk');
assert.equal(nodes.rdScen.value,'vk');
assert.ok(!nodes.mBody.innerHTML.includes('two-platforms'));
assert.deepEqual(Array.from(nodes.rdScen._rdAccountTargets,r=>r.account_id),['one']);
assert.deepEqual([...A.sel],['two','one']);assert.equal(calls.length,0);
console.log('DONE');
""")


def test_deselect_visible_preserves_hidden_scope_until_explicit_clear_all():
    run_js(r"""
c.S.devices=[{serial:'a',online:true,name:'First'},{serial:'b',online:true,name:'Second'}];
c.openRunDialog({scenario:'vk',serials:['a','b']});
const rd=c.window.RD;rd.query='First';
assert.match(c.rdPickerHtml(),/вне списка 1/);
c.rdPickShown(false);assert.deepEqual([...rd.picked],['b']);
assert.match(c.rdPickerHtml(),/Second/);
c.rdPickShown(false,true);assert.equal(rd.picked.size,0);
assert.equal(calls.length,0);
console.log('DONE');
""")
