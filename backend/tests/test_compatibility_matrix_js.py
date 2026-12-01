"""User-visible filter, escaping and async ownership contract for matrix UI."""
from pathlib import Path
import subprocess

from _node import require_node


def test_matrix_filters_actions_and_stale_response():
    root = Path(__file__).resolve().parents[2]
    script = r'''
const fs=require('fs'),vm=require('vm'),assert=require('assert');
const body={innerHTML:''},rows={innerHTML:''},count={textContent:''};
let owner={dataset:{scenario:'a'},open:true,querySelector:s=>s==='[data-cm-body]'?body:null};
const pending=[],opened=[];
const c={Date,encodeURIComponent,esc:x=>String(x??'').replace(/[&<>"']/g,ch=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[ch])),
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
(async()=>{
 assert.ok(c.compatibilityMatrixHtml('a').includes('Проверки на телефонах'));
 const warning=c.compatibilityRowHtml(updated,0);
 const summary=warning.split('</summary>')[0];
 assert.ok(summary.includes('Версия приложения изменилась'));
 assert.ok(!summary.includes('Чистый прогон'),'past success must not appear as current readiness');
 assert.ok(warning.includes('Нужна повторная проверка'));
 assert.ok(warning.includes('v1 (10) → v2 (20)'));
 assert.ok(warning.includes('compatibilityRun(0)'),'reuse existing one-phone run dialog');
 assert.equal(c.compatibilityFilterRows([updated],'','app_updated').length,1);
 assert.equal(c.compatibilityFilterRows([updated],'','clean').length,0);
 for (const state of ['same','unknown','stale']) {
   const unchanged={...updated,app_version_review:{state,apps:[{...updated.app_version_review.apps[0],state}]}};
   assert.ok(!c.compatibilityRowHtml(unchanged,0).split('</summary>')[0].includes('Версия приложения изменилась'));
 }
 const html=c.compatibilityRowHtml(row,0);
 assert.ok(html.includes('&lt;img'));
 assert.ok(!html.includes('<img'));
 assert.ok(html.includes('Неизвестно'));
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
 assert.ok(body.innerHTML.includes('storage failed'));assert.ok(body.innerHTML.includes('Повторить'));
 assert.ok(!body.innerHTML.includes('Нет устройств'));
})().catch(e=>{console.error(e);process.exit(1)});
'''
    result = subprocess.run([require_node(), '-e', script, str(root)], capture_output=True, text=True)
    assert result.returncode == 0, result.stdout + result.stderr
