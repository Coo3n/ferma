"""Package diagnostics survive reopen without changing command replay or launch policy."""
from pathlib import Path
import subprocess
from _node import require_node


def test_accepted_rules_receipts_and_command_replay():
    source = Path(__file__).resolve().parents[2] / 'frontend/js/task-package.js'
    script = r'''
const fs=require('fs'),vm=require('vm'),assert=require('assert');
const nodes={tpRoot:{},mTitle:{},mBody:{},mActs:{},modal:{classList:{contains:()=>true}}};
const requests=[],pending=[],storage=new Map();let seq=0,loaded;
const rules={schema:1,min_api:33,apps:[{package:'com.example.app',version_code:'900719925474099300001'}],emulator_policy:'physical_only'};
const pkg={package_id:'a'.repeat(32),manifest_revision:'rev',scenario:'demo',requirements:rules,requirements_revision:'rules-rev',can_start:true,can_retry:true,
 rows:[{row_id:'1',line:2,serial:'A',status:'passed',attempts:[{clean_trial:true}]},{row_id:'2',line:3,serial:'B',status:'pending'},
 {row_id:'3',line:4,serial:'C',status:'failed',retry_eligible:true}]};loaded=pkg;
const c={window:{},console,S:{scenarios:[{key:'demo',name:'Demo',params:{}}],devices:[]},$:id=>nodes[id],
 esc:s=>String(s).replaceAll('&','&amp;').replaceAll('<','&lt;').replaceAll('"','&quot;'),modalSheet(){},openModal(){},
 crypto:{randomUUID:()=>String(++seq)},sessionStorage:{getItem:k=>storage.get(k)||null,setItem:(k,v)=>storage.set(k,v),removeItem:k=>storage.delete(k)},
 post:(url,data)=>new Promise((resolve,reject)=>{requests.push({url,data:JSON.parse(JSON.stringify(data))});pending.push({resolve,reject});}),
 api:async url=>url==='/api/task-assets'?[]:loaded};
vm.createContext(c);vm.runInContext(fs.readFileSync(process.argv[1],'utf8'),c);
function open(){nodes.tpRoot={};c.tpOpen('demo');const s=c.window.TP;s.preview={valid:true,preview_id:'p',preview_revision:'v',rows:[{row_id:'1',serial:'A'},{row_id:'2',serial:'B'},{row_id:'3',serial:'A'}]};s.trial='1';return s;}
function device(){return {status:'measured',checked_at:new Date().toISOString(),age_ms:0,report:{os:{sdk:34}},requirements_check:{status:'mismatch',checks:[]}};}
function resolveCheck(receipt,serials){pending.shift().resolve({receipt_id:receipt,receipt_saved:true,devices:Object.fromEntries(serials.map(serial=>[serial,device()]))});}
(async()=>{
 let state=open();Object.assign(state.requirements,{min_api:'33',apps:rules.apps.map(a=>({...a})),emulator_policy:'physical_only'});
 let task=c.tpPrepareCommand('accept');assert.deepEqual(requests.at(-1).data.serials,['A','B'],'accept lost full-preview scope');resolveCheck('receipt-accept',['A','B']);await task;
 assert.equal(requests.length,1,'diagnostic launched automatically');assert.equal(state.readiness.hasErrors,false,'mismatch blocked launch');
 task=c.tpPrepareCommand('accept');const original=JSON.stringify(requests.at(-1));assert.equal(requests.at(-1).data.readiness_receipt_id,'receipt-accept');assert.deepEqual(requests.at(-1).data.requirements,rules);
 pending.shift().reject(Error('response lost'));await task;
 state=open();assert.ok(state.pending);state.requirements.min_api='22';task=c.tpPrepareCommand('accept');assert.equal(JSON.stringify(requests.at(-1)),original,'recovery changed receipt/rules/command payload');
 pending.shift().resolve({package_id:pkg.package_id});await task;assert.equal(state.requirements.min_api,'33');assert.equal(state.requirements.apps[0].version_code,'900719925474099300001');assert.equal(state.pending,null);
 const acceptedHtml=c.tpRequirementsHtml(state);
 assert.ok(acceptedHtml.includes('class="tp-requirements tp-requirements-accepted"'));
 assert.ok(!/<(?:input|select|textarea)\b/.test(acceptedHtml),'accepted rules exposed editable controls');
 assert.ok(acceptedHtml.includes(rules.apps[0].version_code));assert.ok(acceptedHtml.includes('<code>rules-rev</code>'));
 assert.match(acceptedHtml,/<button\b[^>]*onclick="tpOpen\(TP\.package\.scenario\)"[^>]*>[^<]+<\/button>/,'missing explicit new preparation for this scenario');
 c.tpRequirementsEdit('min_api','1');c.tpRequirementsAdd();c.tpRequirementsRemove(0);assert.equal(c.tpRequirements(state).value.min_api,33);assert.equal(state.requirements.apps.length,1);
 state.requirements.min_api='1';task=c.tpPrepareCommand('start');assert.deepEqual(requests.at(-1).data.serials,['B']);assert.deepEqual(requests.at(-1).data.requirements,rules,'start used stale dialog draft');resolveCheck('receipt-start',['B']);await task;
 task=c.tpPrepareCommand('start');assert.equal(requests.at(-1).data.readiness_receipt_id,'receipt-start');assert.ok(!('requirements' in requests.at(-1).data),'start changed accepted rules');pending.shift().resolve({package_id:pkg.package_id});await task;
 task=c.tpPrepareCommand('retry-failed');assert.deepEqual(requests.at(-1).data.serials,['C']);assert.deepEqual(requests.at(-1).data.requirements,rules);resolveCheck('receipt-retry',['C']);await task;
 task=c.tpPrepareCommand('retry-failed');const retryOriginal=JSON.stringify(requests.at(-1));assert.equal(requests.at(-1).data.readiness_receipt_id,'receipt-retry');pending.shift().reject(Error('lost retry'));await task;
 task=c.tpResume();assert.equal(JSON.stringify(requests.at(-1)),retryOriginal);pending.shift().resolve({package_id:pkg.package_id});await task;
 await c.tpShow(pkg.package_id);state=c.window.TP;assert.equal(state.requirements.min_api,'33');assert.equal(c.tpReadinessScope(state,'start').requirements.apps[0].version_code,rules.apps[0].version_code);
 loaded={...pkg,requirements:null,requirements_revision:null};await c.tpRefresh();assert.equal(c.tpRequirements(state).value,null,'legacy package inherited stale draft rules');assert.equal(state.requirements.min_api,'');
 state=open();assert.equal(c.tpRequirements(state).value,null,'new package inherited immutable conditions');
 task=c.tpCheckReadiness('accept');pending.shift().resolve({receipt_id:null,receipt_saved:false,devices:{A:device(),B:device()}});await task;
 assert.match(nodes.tpRoot.innerHTML,/<p class="tp-readiness-meta">Проверка получена, но сохранить её для истории [^<]+ не удалось\.<\/p>/,'unsaved receipt must stay visible independently of product terminology');
 assert.ok(!c.tpLaunchButton(state,'accept','Launch').includes(' disabled'),'receipt failure became a launch gate');
 console.log('DONE');
})().catch(e=>{console.error(e);process.exitCode=1});
'''
    result = subprocess.run([require_node(), '-e', script, str(source)], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    assert 'DONE' in result.stdout


def test_historical_evidence_stays_historical_collapsed_and_escaped():
    source = Path(__file__).resolve().parents[2] / 'frontend/js/task-package.js'
    script = r'''
const fs=require('fs'),vm=require('vm'),assert=require('assert');
const c={window:{},console,esc:s=>String(s).replaceAll('&','&amp;').replaceAll('<','&lt;').replaceAll('"','&quot;')};
vm.createContext(c);vm.runInContext(fs.readFileSync(process.argv[1],'utf8'),c);
const check={status:'unknown',checks:[{id:'app:<img>',status:'unknown',expected:'<img>',observed:'<script>',observed_at:'2026-11-30T12:00:00Z',method:'<script>',reason:'stale_observation'}]};
const entry={command_id:'<command>',mode:'accept',manifest_revision:'<manifest>',receipt_id:'<receipt>',status:'recorded',requirements_revision:'<rules>',
 checked_at:'2026-11-30T12:00:00Z',decided_at:'2026-11-30T12:01:00Z',row_ids:['1'],serials:['A'],checked_serials:['A','<B>'],devices:{
 A:{status:'measured',checked_at:'2026-11-30T12:00:00Z',age_ms:60000,source_age_ms:0,observation_fresh:false,source_requirements_check:{status:'matched',checks:[]},requirements_check:check,report:{os:{sdk:32}}},
 '<B>':{status:'error',error:{message:'<failure>'},requirements_check:{status:'unknown',checks:[]}}}};
const pkg={rows:[{row_id:'1',line:2,serial:'A'},{row_id:'2',line:3,serial:'<B>'}],readiness_history:[entry]};
let html=c.tpReadinessHistoryHtml(pkg);
assert.ok(html.startsWith('<details class="tp-readiness-history"><summary>'),'history expanded by default');
assert.equal((html.match(/class="tp-readiness-history"/g)||[]).length,1);assert.ok(!html.includes('<table'),'history duplicated row matrices');
assert.ok(html.includes('не описывают текущее состояние'));assert.ok(html.includes('не подтверждают допуск'));assert.ok(html.includes('Исходное сравнение: Условия совпали'));assert.ok(html.includes('На момент команды: Не хватает данных'));assert.ok(html.includes('Возраст при команде: 60 с'));
assert.ok(html.includes('измерение устарело или его время неизвестно'));assert.ok(html.includes('Перед пробой проверены все телефоны таблицы'));assert.ok(html.includes('Команда запускает только выбранную строку'));
assert.ok(html.includes('Android неизвестно, API 32'));assert.ok(html.includes('tpInspectRow(this.dataset.row)'));assert.ok(!html.includes('tpCheckReadiness'));
for(const unsafe of ['<img>','<script>','<B>','<command>','<manifest>','<receipt>','<rules>','<failure>'])assert.ok(!html.includes(unsafe),unsafe+' unescaped');
assert.ok(html.includes('&lt;rules>'));assert.equal(c.tpReadinessHistoryHtml(pkg),html,'historical age recalculated during render');
const unavailable={...entry,status:'unavailable',reason:'scope_mismatch',devices:{},checked_serials:[],decided_at:'2026-11-30T12:02:00Z'};
pkg.readiness_history.push(unavailable);html=c.tpReadinessHistoryHtml(pkg);assert.ok(html.includes('Последняя: Проба · Проверка недоступна'));assert.ok(html.includes('Набор проверенных телефонов не соответствует команде'));
for(const reason of ['not_provided','receipt_unavailable','requirements_mismatch','storage_unavailable','history_limit','<unknown>']){
 html=c.tpReadinessHistoryHtml({...pkg,readiness_history:[{...unavailable,reason}]});assert.ok(html.includes('Результат неизвестен'));assert.ok(!html.includes('<unknown>'));assert.ok(!html.includes('Условия совпали'));
}
html=c.tpReadinessHistoryHtml({rows:[]});assert.ok(html.includes('Нет сохранённых проверок'));assert.ok(html.includes('не приложены проверки'));assert.ok(!html.includes('Условия совпали'));
const malformed={...entry,devices:{A:null},checked_serials:['A']};assert.ok(c.tpReadinessHistoryHtml({...pkg,readiness_history:[malformed]}).includes('Результат неизвестен'));
const noConditions={...entry,devices:{A:{status:'measured',observation_fresh:false,requirements_check:{status:'not_configured',checks:[]}}},checked_serials:['A']};
assert.ok(c.tpHistorySummary(noConditions).includes('Не хватает данных'));
assert.ok(c.tpHistoryDeviceHtml('A',noConditions.devices.A).includes('Измерение устарело или время неизвестно'));
assert.ok(c.tpHistorySummary({...noConditions,devices:{A:{status:'offline',requirements_check:{status:'not_configured'}}}}).includes('Не хватает данных'));
console.log('DONE');
'''
    result = subprocess.run([require_node(), '-e', script, str(source)], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    assert 'DONE' in result.stdout
