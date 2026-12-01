"""Package results lead while pending first-wave decisions remain expanded."""
from pathlib import Path
import subprocess
from _node import require_node


def test_result_hierarchy_preserves_wave_decisions_and_uncertain_outcomes():
    source = Path(__file__).resolve().parents[2] / 'frontend/js/task-package.js'
    script = r'''
const fs=require('fs'),vm=require('vm'),assert=require('assert');
const actions={},c={window:{},S:{scenarios:[]},esc:String,$:()=>actions};
vm.createContext(c);vm.runInContext(fs.readFileSync(process.argv[1],'utf8'),c);
c.tpReadinessHtml=()=>'<div>READINESS</div>';
c.tpReadinessFor=()=>null;
c.tpLaunchButton=(_state,action,label)=>`<button data-action="${action}">${label}</button>`;
const rows=Array.from({length:8},(_,i)=>({row_id:String(i+1),line:i+2,serial:'PHONE-'+i,status:'pending',attempts:[]}));
const plan={wave_selection:'csv',first_wave_row_ids:['2','3','4','5','6'],known_selected:0,known_total:0,unknown_rows:8,warnings:['Нет измерений']};
const pkg={scenario:'Demo',rollout_mode:'waves',wave_size:5,trial_row_id:'1',trial_status:'passed',can_start:true,next_wave_index:1,next_wave_count:5,rows,wave_plan:plan};
const state={package:pkg,root:{},error:''};
function render(){c.tpRenderPackage(state);return state.root.innerHTML;}
rows[0].status='passed';rows[0].attempts=[{clean_trial:true,wave_index:0}];
let html=render();
assert.ok(!html.includes('class="tp-wave-history"'),'pending first wave was hidden');
assert.ok(html.includes('Нет данных об окружении.'));
assert.ok(html.includes('Без полного измерения: 8 строк.'));
assert.ok(!html.includes('0 из 0'));
assert.ok(html.includes('READINESS'));assert.ok(actions.innerHTML.includes('Запустить следующую волну · 5'));
rows[1].status='queued';rows[1].attempts=[{wave_index:1}];pkg.can_start=false;
html=render();assert.match(html,/<details class="tp-wave-history">/);
assert.ok(!html.includes('tp-wave-history" open'));
assert.ok(html.includes('В работе: 1'));assert.ok(html.includes('Не запускались: 6'));
assert.ok(html.includes('Нет измерений'),'historical diagnostics disappeared');
for(const row of rows){row.status='passed';row.attempts=[{clean_trial:true,job_id:'job-'+row.row_id}];}
pkg.next_wave_index=null;pkg.next_wave_count=0;pkg.snapshot_state='completed';pkg.snapshot_available=false;
state.unavailableJobs=new Set(['job-2']);
html=render();assert.ok(html.includes('Все задания завершены · 8'));
assert.ok(html.indexOf('Все задания завершены · 8')<html.indexOf('tp-wave-history'));
assert.ok(!html.includes('Поэтапный запуск:'),'completed result repeats rollout instructions');
assert.ok(html.includes('Журнал запуска недоступен. Сохранённый результат — в этой строке.'));
assert.ok(html.includes('id="tpResult-2"'));assert.ok(!html.includes('READINESS'));
assert.ok(html.includes('class="tp-table tp-results-table"'));
assert.ok(html.includes('<table role="table">'));
assert.ok(!html.includes('role="columnheader">Аккаунт'),'empty account column consumes result space');
for(const label of ['Строка','Телефон','Состояние','Результат']){
 assert.ok(html.includes(`scope="col" role="columnheader">${label}`));
 assert.ok(html.includes(`class="tp-result-label" aria-hidden="true">${label}`));
}
rows[0].account={id:'ACCOUNT-A'};html=render();
assert.ok(html.includes('role="columnheader">Аккаунт'));assert.ok(html.includes('aria-hidden="true">Аккаунт</span>ACCOUNT-A'));
assert.ok(html.includes('aria-hidden="true">Аккаунт</span>—'),'missing account must remain explicit when others have accounts');
delete rows[0].account;rows[0].account_id='   ';html=render();
assert.ok(!html.includes('role="columnheader">Аккаунт'),'blank account treated as data');
delete rows[0].account_id;

rows[1].status='unknown';rows[2].status='failed';rows[3].attempts[0].clean_trial=false;
pkg.can_retry=true;
html=render();assert.ok(!html.includes('Все задания завершены · 8'));
assert.ok(html.includes('Без замечаний: 5 из 8'));
assert.ok(html.includes('Результат неизвестен: 1'));assert.ok(html.includes('Ошибки: 1'));assert.ok(html.includes('Нужна проверка: 1'));
assert.ok(html.includes('Проверьте результат вручную. Эта строка не будет запущена повторно.'));
assert.ok(html.includes('tpInspectRow(this.dataset.row)'));assert.ok(html.includes('READINESS'));
assert.ok(actions.innerHTML.includes('retry-failed'));
// A cancellation before the first wave is not evidence that the wave started.
for(const row of rows.slice(1)){row.status='cancelled';row.attempts=[];}
pkg.cancelled=true;pkg.can_retry=false;html=render();assert.ok(!html.includes('class="tp-wave-history"'));
assert.ok(html.includes('Отменены: 7'));
// Preview always exposes the planned cohort, including when preview rows carry a status.
c.tpWavePlanFor=()=>plan;
const preview=c.tpWavePlanHtml({rollout_mode:'waves',preview:{rows}});
assert.ok(!preview.includes('tp-wave-history'));assert.ok(preview.includes('PHONE-1'));
console.log('DONE');
'''
    result = subprocess.run([require_node(), '-e', script, str(source)], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    assert 'DONE' in result.stdout
