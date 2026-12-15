"""User-visible filter, escaping and async ownership contract for matrix UI."""
from pathlib import Path
import subprocess

from _node import require_node


def test_matrix_filters_actions_and_stale_response():
    root = Path(__file__).resolve().parents[2]
    script = r'''
const fs=require('fs'),vm=require('vm'),assert=require('assert');
const strings=JSON.parse(fs.readFileSync(process.argv[1]+'/frontend/strings/ru.json','utf8'));
const t=(key,vars={})=>(strings[key]||key).replace(/\{(\w+)\}/g,(_,name)=>String(vars[name]??''));
const body={innerHTML:''},rows={innerHTML:''},count={textContent:''};
let owner={dataset:{scenario:'a'},open:true,querySelector:s=>s==='[data-cm-body]'?body:null};
const pending=[],opened=[];
const c={Date,encodeURIComponent,t,esc:x=>String(x??'').replace(/[&<>"']/g,ch=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[ch])),
$:id=>id==='compatibilityMatrix'?owner:id==='cmRows'?rows:id==='cmCount'?count:null,
api:url=>new Promise((resolve,reject)=>pending.push({url,resolve,reject})),
openRunDialog:opts=>opened.push(opts),deviceInfo:serial=>opened.push(serial)};
vm.createContext(c);vm.runInContext(fs.readFileSync(process.argv[1]+'/frontend/js/compatibility-matrix.js','utf8'),c);
const row={serial:'private/phone',name:'<img src=x onerror=alert(1)>',online:true,state:'clean',tested_current:true,
 profile:{historical:true,status:'partial',checked_at:'2026-11-29T10:00:00Z',values:{android:'14',api:34,build_type:'userdebug',security_patch:null}},
 evidence:{job_id:'id',finished_at:100,status:'passed'}};
const other={...row,serial:'b',name:'Phone B',state:'needs_recheck',tested_current:false};
const updated={...row,app_version_review:{state:'changed',apps:[{package:'com.example.app',state:'changed',tested:{version_name:'1',version_code:'10',observed_at:90},current:{version_name:'2',version_code:'20',observed_at:110}}]}};
const data={scenario_key:'a',summary:{total:2,tested:1,untested:1},rows:[row,other]};
const dimensionRow={...row,environment:{current:{},combinations:[
 {package:'com.first.app',tested:{android:'14',version_name:'1',language:'en-US'},run_state:'clean'},
 {package:'com.second.app',tested:{android:'15',version_name:'2',language:null},run_state:'failed'}]}};
assert.equal(c.compatibilityFilterRows([dimensionRow],'','all',{android:'14',version_name:'2'}).length,0,'filters must match one run combination');
assert.equal(c.compatibilityFilterRows([dimensionRow],'','all',{android:'15',language:'__unknown__'}).length,1);
assert.equal(c.compatibilityFilterRows([dimensionRow],'com.first.app','all').length,1);
assert.ok(c.compatibilityEnvironmentHtml(dimensionRow).includes('Нет') === false);
assert.ok(c.compatibilityEnvironmentHtml(dimensionRow).includes('Недостаточно замеров'));
const untested={serial:'new',name:'New phone',online:true,state:'untested',tested_current:false,profile:{},environment:{combinations:[],current:{}}};
let compact=c.compatibilityRowHtml(untested,0);
assert(compact.includes('Проверить сценарий'));
assert.equal((compact.match(/<button /g)||[]).length,1,'no-result state has one useful next action');
assert.equal((compact.match(/<details/g)||[]).length,0,'no-result row has no disclosure before its primary action');
assert(compact.includes('cm-device-main'),'phone and action are presented together');
assert(!compact.includes('Проверка покажет'),'the action does not need a duplicate explanation');
assert(!compact.includes('Профиль ещё не измерен')&&!compact.includes('ещё не измерены'));
assert(!c.compatibilityRowHtml({...untested,profile:{checked_at:100,values:{android:null,api:null,security_patch:null}}},0).includes('cm-diagnostics'),'all-unknown profile is not useful diagnostic content');
compact=c.compatibilityRowHtml({...untested,online:false},0);
assert(compact.includes(' disabled')&&compact.includes('Подключите телефон'));
compact=c.compatibilityRowHtml({...untested,profile:{last_error:{code:'offline',checked_at:100}}},0);
assert(compact.includes('role="alert"')&&compact.includes('Повторить замер'),'measurement errors remain visible and actionable');
vm.runInContext("CM.package='com.example.app'",c);
assert(c.compatibilityRowHtml(untested,0).includes('compatibilityMeasure(0)'),'explicit measurement setup retains measurement action');
vm.runInContext("CM.package=''",c);

(async()=>{
 assert.ok(c.compatibilityMatrixHtml('a').includes('Проверки на телефонах'));
 const warning=c.compatibilityRowHtml(updated,0);
 const heading=warning.split('cm-device-data')[0];
 assert.ok(heading.includes('Версия приложения изменилась'));
 assert.ok(!heading.includes('Чистый прогон'),'past success must not appear as current readiness');
 assert.ok(warning.includes('Нужна повторная проверка'));
 assert.ok(warning.includes('v1 (10) → v2 (20)'));
 assert.ok(warning.includes('compatibilityRun(0)'),'reuse existing one-phone run dialog');
 assert.equal(c.compatibilityFilterRows([updated],'','app_updated').length,1);
 assert.equal(c.compatibilityFilterRows([updated],'','clean').length,0);
 for (const state of ['same','unknown','stale']) {
   const unchanged={...updated,app_version_review:{state,apps:[{...updated.app_version_review.apps[0],state}]}};
   assert.ok(!c.compatibilityRowHtml(unchanged,0).split('cm-device-data')[0].includes('Версия приложения изменилась'));
 }
 const html=c.compatibilityRowHtml(row,0);
 assert(html.includes('cm-device-main')&&html.includes('cm-diagnostics'),'measured data remains accessible after the primary action');
 assert.ok(html.includes('&lt;img'));
 assert.ok(!html.includes('<img'));
 assert.ok(!html.includes('Обновление безопасности'),'unknown profile fields do not add empty rows');
 assert.ok(html.includes('14 / 34')&&html.includes('userdebug'),'measured profile values remain visible');
 assert.ok(html.includes('Исторический снимок'));
 assert.equal(c.compatibilityFilterRows(data.rows,'userdebug','all').length,2);
 assert.equal(c.compatibilityFilterRows(data.rows,'','untested')[0].serial,'b');
 assert.equal(c.compatibilityFilterRows(data.rows,'phone b','clean').length,0);
 let request=c.loadCompatibilityMatrix('a');
 assert.equal(pending[0].url,'/api/scenarios/a/compatibility');
 owner={dataset:{scenario:'b'},open:true,querySelector:()=>body};
 pending[0].resolve(data);await request;
 assert.ok(!body.innerHTML.includes('cmSearch'),'old scenario response rendered');
 owner={dataset:{scenario:'a'},open:true,querySelector:()=>body};
 request=c.loadCompatibilityMatrix('a');pending[1].resolve(data);await request;
 c.compatibilityRun(0);assert.equal(opened[0].scenario,'a');assert.equal(opened[0].serials[0],'private/phone');
 c.compatibilityDevice(1);assert.equal(opened[1],'b');
 owner={dataset:{scenario:'b'},open:true,querySelector:()=>body};
 c.compatibilityRun(0);assert.equal(opened.length,2,'actions cannot reuse stale selection');
 owner={dataset:{scenario:'a'},open:true,querySelector:()=>body};
 request=c.loadCompatibilityMatrix('a');pending[2].reject(new Error('storage failed'));await request;
 assert.ok(!body.innerHTML.includes('storage failed'),'raw transport error stays out of the interface');assert.ok(body.innerHTML.includes('Не удалось загрузить результаты'));assert.ok(body.innerHTML.includes('Повторить'));assert.ok(body.innerHTML.includes('role="alert"'));
 assert.ok(!body.innerHTML.includes('Нет устройств'));
 request=c.loadCompatibilityMatrix('a');
 pending[3].resolve({scenario_key:'a',summary:{total:1,tested:0,untested:1},rows:[untested]});await request;
 assert.ok(body.innerHTML.includes('Проверок пока нет'));
 assert.ok(body.innerHTML.includes('Выберите телефон и нажмите «Проверить».'));
 assert.ok(!body.innerHTML.includes('id="cmFilter"'),'result filters are unnecessary before the first result');
 assert.ok(!body.innerHTML.includes('cm-explanation'),'empty results need a concise next step, not a result-reading guide');
 assert.ok(body.innerHTML.includes('id="cmMeasureOptions"'),'advanced environment measurement stays reachable');
 assert.ok(!body.innerHTML.includes('id="cmSearch"'),'one phone needs no search');
 request=c.loadCompatibilityMatrix('a');
 pending[4].resolve({...data,summary:{total:2,tested:0,untested:2},rows:[{...row,state:'needs_recheck',tested_current:false},other]});await request;
 assert.ok(body.innerHTML.includes('id="cmFilter"')&&body.innerHTML.includes('cm-explanation'),'historical results retain comparison and guidance');
})().catch(e=>{console.error(e);process.exit(1)});
'''
    result = subprocess.run([require_node(), '-e', script, str(root)], capture_output=True, text=True)
    assert result.returncode == 0, result.stdout + result.stderr
