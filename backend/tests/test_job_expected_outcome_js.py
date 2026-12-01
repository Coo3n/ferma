"""Run summaries show only backend-provided screen proof, never infer from passed."""
from pathlib import Path
import subprocess
from _node import require_node


def test_expected_screen_summary_states_and_escaping():
    source = Path(__file__).resolve().parents[2] / 'frontend/js/jobs.js'
    script = r'''
const assert=require('assert'),vm=require('vm'),fs=require('fs');
const ctx={document:{},esc:v=>String(v??'').replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/"/g,'&quot;')};
ctx.window=ctx;vm.createContext(ctx);vm.runInContext(fs.readFileSync(process.argv[1],'utf8'),ctx);
for(const [state,label] of [
 ['confirmed','Ожидаемый текст найден'],
 ['not_confirmed','Экранный результат не подтверждён'],
 ['not_requested','Проверка результата не задана'],
 ['unknown','Результат не проверен'],
 ['invalid','Результат не проверен']]) {
 const html=ctx.jobExpectedOutcomeHtml({status:'passed',expected_outcome:{state,scope:'screen'}});
 assert(html.includes(label),state);
 assert(html.includes('<svg')&&html.includes('aria-hidden="true"'));
 assert(!html.includes('<button')&&!html.includes('<section'));
}
assert(ctx.jobExpectedOutcomeHtml({status:'passed'}).includes('Результат не проверен'));
assert(ctx.jobExpectedOutcomeHtml({status:'running',expected_outcome:{scope:'screen',state:'not_confirmed'}}).includes('Ожидаемый текст ещё не проверен'));
assert(!ctx.jobExpectedOutcomeHtml({status:'passed',expected_outcome:{scope:'backend',state:'confirmed'}}).includes('Ожидаемый текст найден'));
const html=ctx.jobExpectedOutcomeHtml({status:'passed',expected_outcome:{state:'confirmed',scope:'screen',text:'"><script>x</script>',package:'com.example.app'}});
assert(!html.includes('<script>')&&html.includes('&lt;script>'));
assert(html.includes('com.example.app'));
'''
    result = subprocess.run([require_node(), '-e', script, str(source)], capture_output=True, text=True)
    assert result.returncode == 0, result.stdout + result.stderr
