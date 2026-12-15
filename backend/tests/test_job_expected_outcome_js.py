"""Run summaries show only backend-provided screen proof, never infer from passed."""
from pathlib import Path
import subprocess
from _node import require_node


def test_expected_screen_summary_states_and_escaping():
    source = Path(__file__).resolve().parents[2] / 'frontend/js/jobs.js'
    script = r'''
const assert=require('assert'),vm=require('vm'),fs=require('fs');
const strings=JSON.parse(fs.readFileSync(require('path').join(require('path').dirname(process.argv[1]),'../strings/ru.json'),'utf8'));
const ctx={t:key=>strings[key]||key,document:{},jobStatusWord:status=>({failed:'сбой',passed:'готово'}[status]||status),
 esc:v=>String(v??'').replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/"/g,'&quot;')};
ctx.window=ctx;vm.createContext(ctx);vm.runInContext(fs.readFileSync(process.argv[1],'utf8'),ctx);
for(const [state,label] of [
 ['confirmed','Ожидаемый текст найден'],
 ['not_confirmed','Экранный результат не подтверждён'],
 ['not_requested','Проверка результата не задана'],
 ['unknown','Нет данных о проверке результата'],
 ['invalid','Нет данных о проверке результата']]) {
 const html=ctx.jobExpectedOutcomeHtml({status:'passed',expected_outcome:{state,scope:'screen'}});
 assert(html.includes(label),state);
 assert(html.includes('<svg')&&html.includes('aria-hidden="true"'));
 assert(!html.includes('<button')&&!html.includes('<section'));
}
assert(ctx.jobExpectedOutcomeHtml({status:'passed'}).includes('Нет данных о проверке результата'));
assert(ctx.jobExpectedOutcomeHtml({status:'running',expected_outcome:{scope:'screen',state:'not_confirmed'}}).includes('Ожидаемый текст ещё не проверен'));
assert(!ctx.jobExpectedOutcomeHtml({status:'passed',expected_outcome:{scope:'backend',state:'confirmed'}}).includes('Ожидаемый текст найден'));
const html=ctx.jobExpectedOutcomeHtml({status:'passed',expected_outcome:{state:'confirmed',scope:'screen',text:'"><script>x</script>',package:'com.example.app'}});
assert(!html.includes('<script>')&&html.includes('&lt;script>'));
assert(html.includes('com.example.app'));
assert(html.includes('Ожидалось на экране: «&quot;>&lt;script>x&lt;/script>»'),'screen criterion must be visible, not hover-only');
assert(html.includes('Подтверждён только экран приложения'),'screen proof must not imply platform success');
assert(!html.includes('job-platform-outcome'),'no duplicate platform warning without receipt data');
for (const status of ['queued','running','held','cancelling']) assert.equal(ctx.jobExpectedOutcomeHtml({status}), '', 'no premature result warning');
const noProof=ctx.jobExpectedOutcomeHtml({status:'cancelled'});
assert(noProof.includes('Нет данных о проверке результата'));
assert(!noProof.includes('#i-check')&&!noProof.includes('Шаги выполнены'));
assert.equal((noProof.match(/<p /g)||[]).length,1,'one neutral explanation without duplicate warning');
assert(ctx.jobExpectedOutcomeHtml({status:'passed',expected_outcome:{state:'confirmed',scope:'screen'},operations:[{state:'confirmed',external_id:'receipt-1'}]}).includes('Действие на платформе подтверждено квитанцией'));
assert(ctx.jobExpectedOutcomeHtml({status:'passed',expected_outcome:{state:'confirmed',scope:'screen'},operations:[{state:'uncertain'}]}).includes('Результат действия на платформе неизвестен'));
const receiptOnly=ctx.jobExpectedOutcomeHtml({status:'passed',operations:[{state:'confirmed',external_id:'receipt-1'}]});
assert(receiptOnly.includes('Действие на платформе подтверждено квитанцией'));
assert(!receiptOnly.includes('Нет данных о проверке результата'),'receipt is itself a result check');
// Resume's screen observations supersede the generic interpreter outcome.
for (const [coverage,subject] of [['full','всего сценария'],['suffix','оставшейся части сценария']]) {
 for (const [state,status,word] of [['confirmed','passed','подтверждены'],['not_confirmed','failed','не подтверждены'],['not_confirmed','running','ещё проверяются']]) {
  const resumed=ctx.jobExpectedOutcomeHtml({status,resume:{enabled:true,outcome:{scope:'screen',coverage,state}},expected_outcome:{scope:'screen',state:state==='confirmed'?'not_confirmed':'confirmed'}});
  assert(resumed.includes(`Контрольные экраны ${subject} ${word}`));
  assert(resumed.includes('Только экран приложения'));
  assert(!resumed.includes('Ожидаемый текст найден'));
  assert.equal(resumed.includes('#i-check'),state==='confirmed');
 }
}
for(const outcome of [undefined,{scope:'backend',coverage:'full',state:'confirmed'},{scope:'screen',coverage:'other',state:'confirmed'},{scope:'screen',coverage:'suffix',state:'other'}]) {
 const resumed=ctx.jobExpectedOutcomeHtml({status:'passed',resume:{enabled:true,outcome},expected_outcome:{scope:'screen',state:'confirmed'}});
 assert(resumed.includes('Экранный результат продолжения не проверен'));
 assert(!resumed.includes('#i-check'));
}
assert(ctx.jobExpectedOutcomeHtml({status:'passed',resume:{enabled:false},expected_outcome:{scope:'screen',state:'confirmed'}}).includes('Ожидаемый текст найден'));
const passed={status:'passed',finished_at:100,expected_outcome:{scope:'screen',state:'confirmed'}};
assert(ctx.jobResultBadge(passed).includes('Экран подтверждён'));
assert(ctx.jobResultBadge({...passed,expected_outcome:{scope:'screen',state:'not_requested'}}).includes('Шаги прошли'));
assert(ctx.jobResultBadge({...passed,expected_outcome:undefined}).includes('Шаги прошли'));
assert(!ctx.jobResultBadge({...passed,expected_outcome:undefined}).includes('b-passed'));
assert(ctx.jobResultBadge({...passed,finished_at:null}).includes('Шаги прошли'));
assert(ctx.jobResultBadge({status:'failed'}).includes('сбой'));
const resumed={...passed,expected_outcome:{scope:'screen',state:'unknown'},
 resume:{enabled:true,outcome:{scope:'screen',coverage:'full',state:'confirmed'}}};
assert(ctx.jobResultBadge(resumed).includes('Экран подтверждён'));
for(const resume of [
 {enabled:true,outcome:{scope:'screen',coverage:'suffix',state:'confirmed'}},
 {enabled:true,outcome:{scope:'screen',coverage:'full',state:'not_confirmed'}},
 {enabled:false,outcome:{scope:'screen',coverage:'full',state:'confirmed'}},
]) assert(ctx.jobResultBadge({...resumed,resume}).includes('Шаги прошли'));
assert(ctx.jobResultBadge({...resumed,finished_at:null}).includes('Шаги прошли'));
assert(ctx.jobResultBadge({...resumed,expected_outcome:{scope:'screen',state:'confirmed'},
 resume:{enabled:true,outcome:{scope:'screen',coverage:'suffix',state:'not_confirmed'}}}).includes('Шаги прошли'),
 'partial resume must not inherit generic full-run proof');

'''
    result = subprocess.run([require_node(), '-e', script, str(source)], capture_output=True, text=True)
    assert result.returncode == 0, result.stdout + result.stderr
