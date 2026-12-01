"""Result insights preserve launch scope and never fabricate measurements."""
from pathlib import Path
import subprocess
from _node import require_node


def test_result_insights_filter_metrics_and_fixed_export():
    source = Path(__file__).resolve().parents[2] / 'frontend/js/task-package.js'
    script = r'''
const fs=require('fs'),vm=require('vm'),assert=require('assert');
const nodes={mActs:{},modal:{classList:{contains:()=>true}}};
const c={window:{},S:{scenarios:[]},Date,$:id=>nodes[id],esc:s=>String(s).replaceAll('&','&amp;').replaceAll('<','&lt;').replaceAll('>','&gt;').replaceAll('"','&quot;')};
vm.createContext(c);vm.runInContext(fs.readFileSync(process.argv[1],'utf8'),c);
const row=(id,status,attempts=[])=>({row_id:id,line:Number(id)+1,serial:'PHONE-'+id,status,attempts});
const rows=[row('1','passed',[{clean_trial:true}]),row('2','passed',[{}, {clean_trial:true}]),row('3','failed',[{}]),row('4','pending'),row('5','running',[{}]),row('6','unknown',[{}]),row('7','held',[{}]),row('8','passed',[{clean_trial:false}]),row('9','cancelling',[{}])];
rows[2].retry_eligible=true;
const summary={version:1,total_rows:9,attempted_rows:8,clean_rows:2,first_pass_clean_rows:1,attention_rows:4,pending_rows:1,active_rows:2,unknown_rows:1,total_attempts:9,retry_attempts:1,timing:{known_attempts:2,total_attempts:9,seconds:90},assistance:{known_attempts:1,total_attempts:9,actions:0}};
const state={package:{package_id:'a'.repeat(32),manifest_revision:'r',scenario:'Demo',rows,execution_summary:summary,can_start:true,can_retry:true},root:{},commands:{start:'unchanged'},error:'',busy:false};
nodes.tpRoot=state.root;c.state=state;vm.runInContext('TP=window.TP=state',c);
const render=()=>{c.tpRenderPackage(state);return state.root.innerHTML;};
const scopeBefore=JSON.stringify(c.tpReadinessScope(state,'start')),retryBefore=JSON.stringify(c.tpReadinessScope(state,'retry-failed'));
let html=render(),actionsBefore=nodes.mActs.innerHTML;
assert.ok(html.includes('С первой попытки'),'first-pass metric missing');
assert.ok(html.includes('В работе: 2') && html.includes('Нужна проверка: 2'),'cancelling must stay active in header as in filter');
assert.ok(html.includes('Останавливается'),'cancelling status must be readable');
assert.ok(html.includes('1 из 8'),'denominator must count attempted rows');
assert.ok(html.includes('1 мин 30 с'),'known attempt duration missing');
assert.ok(html.includes('Измерено попыток: 2 из 9'),'partial timing coverage missing');
assert.ok(html.includes('Измерено попыток: 1 из 9'),'zero assistance requires coverage');
assert.ok(html.includes('href="/api/task-packages/'+ 'a'.repeat(32) +'/results.csv"'));
assert.ok(html.includes('download'),'download must stay a browser download');
const rowsBefore=JSON.stringify(rows),commandsBefore=JSON.stringify(state.commands);
c.tpResultFilter('attention');html=state.root.innerHTML;
for(const id of ['3','6','7','8'])assert.ok(html.includes('id="tpResult-'+id+'"'));
for(const id of ['1','2','4','5','9'])assert.ok(!html.includes('id="tpResult-'+id+'"'),'unexpected visible row '+id);
assert.ok(html.includes('Без замечаний: 2 из 9'),'header counts changed with filter');
assert.ok(html.includes('Все · 9') && html.includes('Требуют внимания · 4'));
assert.equal(nodes.mActs.innerHTML,actionsBefore,'filter changed launch controls');
assert.equal(JSON.stringify(c.tpReadinessScope(state,'start')),scopeBefore);
assert.equal(JSON.stringify(c.tpReadinessScope(state,'retry-failed')),retryBefore);
assert.equal(JSON.stringify(rows),rowsBefore);assert.equal(JSON.stringify(state.commands),commandsBefore);
c.tpResultFilter('unknown');assert.equal(state.resultFilter,'attention','invalid filter accepted');
c.tpResultFilter('all');assert.ok(state.root.innerHTML.includes('id="tpResult-1"'));
c.tpResultFilter('attention');let focused=false;nodes['tpResult-1']={scrollIntoView(){},focus(){focused=true;}};
c.tpInspectRow('1');assert.equal(state.resultFilter,'all');assert.ok(focused);
for(const value of [undefined, {...summary,version:2}, {...summary,attempted_rows:-1}, {...summary,first_pass_clean_rows:9}]){
 state.package.execution_summary=value;html=render();assert.ok(html.includes('Нет данных'),'missing summary fabricated metrics');assert.ok(!html.includes('1 мин 30 с'));assert.ok(!html.includes('/results.csv'),'legacy or malformed summary must not advertise export');
}
state.package.execution_summary={...summary,timing:{known_attempts:0,total_attempts:9,seconds:null},assistance:{known_attempts:0,total_attempts:9,actions:null}};
html=render();assert.ok(html.includes('Нет измерений'));assert.ok(html.includes('Измерено попыток: 0 из 9'));assert.ok(html.includes('/results.csv'),'new backend legacy attempts remain exportable');
for(const measurement of [{known_attempts:1,total_attempts:9,seconds:-1},{known_attempts:12,total_attempts:9,seconds:123},{known_attempts:1,total_attempts:8,seconds:123},{known_attempts:1,total_attempts:9,seconds:'<img>'}]){
 state.package.execution_summary={...summary,timing:measurement};html=render();assert.ok(html.includes('Нет данных'));assert.ok(!html.includes('<img>'));
}
state.package.execution_summary={...summary,timing:{known_attempts:1,total_attempts:9,seconds:0}};
html=render();assert.ok(html.includes('0 с'),'measured zero is legitimate');
state.package.execution_summary={...summary,assistance:{known_attempts:1,total_attempts:9,actions:1.5}};
html=render();assert.ok(html.includes('Нет данных'),'fractional human action count accepted');
state.package.package_id='../../evil\" onmouseover=\"alert(1)';html=render();assert.ok(!html.includes('/results.csv'),'invalid ID generated download URL');
state.package.package_id='a'.repeat(32);state.package.rows=[row('1','passed',[{clean_trial:true}])];delete state.package.execution_summary;
c.tpResultFilter('attention');html=state.root.innerHTML;assert.ok(html.includes('Нет строк, требующих внимания'));assert.ok(html.includes('Показать все строки'));
assert.ok(html.includes('Все задания завершены · 1'));assert.ok(!html.includes('<table role="table">'),'empty filter must not show a blank table');
c.tpResultFilter('all');assert.ok(state.root.innerHTML.includes('id="tpResult-1"'));
console.log('DONE');
'''
    result = subprocess.run([require_node(), '-e', script, str(source)], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    assert 'DONE' in result.stdout
