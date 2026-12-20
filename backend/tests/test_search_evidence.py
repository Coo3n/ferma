"""Reaching a declared second selector does not itself put the screen proof in doubt."""
from pathlib import Path
import subprocess

from farm.report import render_html
from _node import require_node


def test_html_recovery_hint_requires_real_fallback():
    step = {'i': 3, 'status': 'ok', 'layer': 'selector', 'selector_rank': 2,
            'detail': 'private-selector'}
    result = {'state': 'not_confirmed', 'scope': 'screen'}
    report = {'status': 'passed', 'steps': [step], 'expected_outcome': result}
    html = render_html(report, {})
    assert 'Селектор №2 · запасной' in html and 'private-selector' not in html
    assert 'Проверьте итоговый экран' not in html
    assert 'Результат требует проверки' not in html
    for rank in [1, '2', 2.5, None, False]:
        step['selector_rank'] = rank
        assert 'Селектор №' not in render_html(report, {})
    step.update(layer='template', selector_rank=2, degraded=True, detail='score <.90>')
    report['review_flags'] = ['fallback']
    html = render_html(report, {})
    assert 'На шаге 4 использован запасной способ. Проверьте итоговый экран.' in html
    assert 'по картинке' in html and 'score &lt;.90&gt;' in html
    assert 'Ожидаемый экран не подтверждён' in html
    assert 'Селектор №' not in html and 'Цель найдена запасным способом' not in html
    step['private_screen'] = True
    html = render_html(report, {})
    assert 'score' not in html and 'На шаге 4' not in html
    assert 'Использован запасной способ' in html
    for state in ['confirmed', 'unknown', 'not_requested']:
        result['state'] = state
        assert 'Проверьте итоговый экран' not in render_html(report, {})


def test_local_rule_verification_never_confirms_the_final_screen():
    step = {'i': 1, 'status': 'failed', 'layer': 'template', 'degraded': True}
    report = {'status': 'failed', 'steps': [step],
              'expected_outcome': {'scope': 'screen', 'state': 'not_confirmed'}}
    for value in [False, 'true', 1, None]:
        step['situation_verified'] = value
        assert 'Правило помогло' not in render_html(report, {})
    step['situation_verified'] = True
    html = render_html(report, {})
    assert html.count('Правило помогло') == 1
    assert 'по картинке' in html and 'Запасной способ' in html
    assert 'Ожидаемый экран не подтверждён' in html and 'Ожидаемый экран подтверждён' not in html


def test_live_step_marks_and_result_explanation():
    script = r"""
const assert=require('node:assert/strict'), vm=require('node:vm');
const ctx={document:{},S:{},$(){},esc:String,t:(key,params)=>key+(params?.n??'')};
ctx.window=ctx; vm.createContext(ctx);
vm.runInContext(require('node:fs').readFileSync(process.argv[1],'utf8'),ctx);
const step={i:3,status:'ok',layer:'selector',selector_rank:2,label:'Click',detail:'private-selector'};
const result={state:'not_confirmed',scope:'screen'};
const job={id:'run',status:'passed',timeline:[step],expected_outcome:result};
assert.match(ctx.jobVisualStepsHtml(job),/jobs.search_selector_alt2/);
assert.doesNotMatch(ctx.jobExpectedOutcomeHtml(job),/check_fallback/);
for(const rank of [1,0,'2',2.5,undefined]) assert.equal(ctx.jobSearchMethod({...step,selector_rank:rank}),'');
const labels={'tree-text':'tree',template:'template',ocr:'ocr',point:'point',vlm:'vlm',other:'fallback'};
for(const [layer,label] of Object.entries(labels)){
    const method=ctx.jobSearchMethod({...step,layer,degraded:true});
    assert(method.includes('jobs.search_'+label));
    assert(!method.includes('private-selector')&&!method.includes('selector_alt'));
}
for(const value of [false,'true',1,null]){
    step.situation_verified=value;
    assert.doesNotMatch(ctx.jobVisualStepsHtml(job),/jobs.rule_helped/);
}
step.situation_verified=true;
assert.match(ctx.jobVisualStepsHtml(job),/jobs.rule_helped[\s\S]*jobs.search_selector_alt2/);
Object.assign(step,{degraded:true,layer:'template'});
assert.match(ctx.jobVisualStepsHtml(job),/jobs.rule_helped[\s\S]*jobs.search_template/);
assert.doesNotMatch(ctx.jobExpectedOutcomeHtml(job),/jobs.rule_helped|Ожидаемый текст найден/);
assert.match(ctx.jobExpectedOutcomeHtml(job),/jobs.check_fallback_step4/);
assert.doesNotMatch(ctx.jobExpectedOutcomeHtml({...job,status:'running'}),/check_fallback/);
assert.match(ctx.jobExpectedOutcomeHtml({...job,timeline:[],review_flags:['fallback']}),/jobs.check_fallback/);
assert.doesNotMatch(ctx.jobExpectedOutcomeHtml({...job,resume:{enabled:true}}),/check_fallback/);
step.private_screen=true;
assert.equal(ctx.jobSearchMethod(step),'');
assert.doesNotMatch(ctx.jobExpectedOutcomeHtml(job),/jobs.check_fallback_step4/);
for(const state of ['confirmed','unknown','not_requested']) {
    result.state=state;
    assert.doesNotMatch(ctx.jobExpectedOutcomeHtml(job),/check_fallback/);
}
"""
    path = Path(__file__).resolve().parents[2] / "frontend/js/jobs.js"
    subprocess.run([require_node(), "-e", script, str(path)], check=True)
