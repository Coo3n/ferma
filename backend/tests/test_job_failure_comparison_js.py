"""Read-only baseline comparison owns requests and preserves evidence semantics."""
from pathlib import Path
import json
import subprocess

from _node import require_node

SOURCE = Path(__file__).resolve().parents[2] / 'frontend/js/jobs.js'


def run_js(script, payload=None):
    result = subprocess.run([require_node(), '-e', script, str(SOURCE), json.dumps(payload)],
                            capture_output=True, text=True)
    assert result.returncode == 0, result.stdout + result.stderr


HARNESS = r'''
const assert=require('assert'),vm=require('vm'),fs=require('fs');
const panel={innerHTML:''},requests=[],nodes={};
let currentJob;
const ctx={window:{},document:{},S:{job:'aaaaaa'},
  $:id=>id==='jobComparison'?panel:(nodes[id]??={innerHTML:'',textContent:'',scrollHeight:0,scrollTop:0,clientHeight:0}),
  t:(key,args)=>key+(args?' '+JSON.stringify(args):''),
  esc:v=>String(v??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c])),
  setHTML:(n,h)=>{if(n&&n._html!==h){n._html=h;n.innerHTML=h}},setText:(n,h)=>n.textContent=h,
  api:url=>url.endsWith('/failure-comparison')
    ?new Promise((resolve,reject)=>requests.push({url,resolve,reject}))
    :Promise.resolve(currentJob)};
vm.createContext(ctx);vm.runInContext(fs.readFileSync(process.argv[1],'utf8'),ctx);
ctx.syncJobLive=()=>{};ctx.isActive=()=>false;ctx.jobStatusWord=v=>v;
ctx.decisionBar=()=>'';ctx.jobRepairHtml=()=>'';ctx.renderArtifacts=()=>{};ctx.jobReplaySync=()=>{};
ctx.paintJobSteps=job=>{panel.innerHTML=ctx.jobComparisonHtml(job.id)};
const job=(id,extra={})=>({id,status:'failed',finished_at:100,artifacts:['report.json'],log:[],...extra});
const show=async value=>{currentJob=value;ctx.S.job=value.id;await ctx.refreshJobLog()};
const settle=()=>new Promise(setImmediate);
const unknown=(id,reason='no_clean_history',message='В журнале нет подходящего запуска')=>({schema:1,basis:'saved_run_comparison',job_id:id,state:'no_comparable',reason,message,
  scope:{jobs_scanned:1,reports_read:0,truncated:false},comparison:null});
const matched=(id,options={})=>({schema:1,basis:'saved_run_comparison',job_id:id,state:'matched',reason:null,message:'',
  scope:{jobs_scanned:2,reports_read:1,truncated:false},comparison:{confidence:'trusted',detail_state:'available',
    baseline:{job_id:'112233',finished_at:50},step:{index:1,kind:'click',label:'Продолжить'},inputs_equal:true,unknown_environment:[],
    current:{status:'failed',layer:null,shot:'99_failure.jpg'},baseline_step:{status:'ok',layer:'selector',shot:'step_02.jpg'},
    current_target:{state:'absent',checks:[{target_index:0,matches:0,visible_matches:0,enabled_matches:0}]},...options}});
'''


def test_comparison_loads_once_and_owns_late_responses():
    run_js(HARNESS + r'''
(async()=>{
  assert.equal(typeof ctx.jobComparisonSync,'function','automatic baseline comparison is missing');
  await show(job('aaaaaa',{finished_at:null}));assert.equal(requests.length,0);
  await show(job('aaaaaa'));assert.equal(requests.length,1);
  assert.equal(requests[0].url,'/api/jobs/aaaaaa/failure-comparison');
  assert(panel.innerHTML.includes('Ищем сохранённый запуск'));
  await show(job('aaaaaa'));assert.equal(requests.length,1);
  requests[0].resolve(matched('aaaaaa'));await settle();await show(job('aaaaaa'));
  assert.equal(requests.length,1);assert(panel.innerHTML.includes('Сопоставимый запуск'));
  await show(job('bbbbbb'));await show(job('cccccc'));const prior=panel.innerHTML;
  requests[1].resolve(matched('bbbbbb'));await settle();assert.equal(panel.innerHTML,prior);
  ctx.jobComparisonReset();ctx.S.job=null;
  requests[2].resolve(matched('cccccc'));await settle();assert.equal(panel.innerHTML,prior);
  for(const extra of [{status:'passed'},{status:'running'},{finished_at:NaN},
    {error_info:{kind:'operation_uncertain'}},{error_info:{kind:'operation_unavailable'}},
    {error_info:{kind:'account_screen_check'}},{timeline:[{i:0,status:'failed',private_screen:true}]}]){
      await show(job('ddeeff',extra));
  }
  assert.equal(requests.length,3,'ineligible outcomes must not read comparison evidence');
  await show(job('aaaaaa'));assert.equal(requests.length,4,'reopening must recheck retained history');
  requests[3].resolve(unknown('aaaaaa'));await settle();await show(job('aaaaaa'));
  assert.equal(requests.length,4);assert(!panel.innerHTML.includes('<button'));
})().catch(e=>{console.error(e);process.exitCode=1;});
''')


def test_comparison_errors_are_manual_and_report_appearance_rechecks_once():
    run_js(HARNESS + r'''
(async()=>{
  await show(job('aaaaaa'));requests[0].reject(Error('<script>network</script>'));await settle();
  assert(panel.innerHTML.includes('Не удалось загрузить сравнение'));
  assert(!panel.innerHTML.includes('<script>'));assert(panel.innerHTML.includes('Повторить'));
  await show(job('aaaaaa'));assert.equal(requests.length,1);
  let retry=ctx.jobComparisonLoad('aaaaaa');assert.equal(requests.length,2);
  requests[1].resolve({schema:1,state:'matched'});await retry;
  assert(panel.innerHTML.includes('Повторить'),'schema errors are retryable, not absent evidence');
  retry=ctx.jobComparisonLoad('aaaaaa');requests[2].resolve(unknown('bbbbbb'));await retry;
  assert(panel.innerHTML.includes('Повторить'),'another job DTO must not be accepted');
  retry=ctx.jobComparisonLoad('aaaaaa');requests[3].resolve(unknown('aaaaaa','report_invalid'));await retry;
  await ctx.jobComparisonLoad('aaaaaa');await show(job('aaaaaa'));assert.equal(requests.length,4);
  await show(job('bbbbbb',{artifacts:[]}));
  requests[4].resolve({...unknown('bbbbbb','report_missing'),state:'unknown'});await settle();
  await show(job('bbbbbb',{artifacts:[]}));assert.equal(requests.length,5);
  await show(job('bbbbbb'));await show(job('bbbbbb'));assert.equal(requests.length,6);
  requests[5].resolve({...unknown('bbbbbb','report_missing'),state:'unknown'});await settle();
  await show(job('bbbbbb'));assert.equal(requests.length,6);
  assert(!panel.innerHTML.includes('<button'),'bounded report check does not create endless retry');
  await show(job('cccccc',{artifacts:[]}));requests[6].resolve({...unknown('cccccc','report_invalid'),state:'unknown'});await settle();
  await show(job('cccccc'));assert.equal(requests.length,8,'a report read during writing is rechecked on publication');
  requests[7].resolve({...unknown('cccccc','report_invalid'),state:'unknown'});await settle();
  await show(job('cccccc'));await show(job('cccccc'));assert.equal(requests.length,8,'publication permits only one recheck');
  await show(job('dddddd'));requests[8].resolve({...unknown('dddddd','report_invalid'),state:'unknown'});await settle();
  await show(job('dddddd'));await ctx.jobComparisonLoad('dddddd');
  assert.equal(requests.length,9,'already-published invalid reports must not be retried');
  assert(requests.every(r=>r.url.endsWith('/failure-comparison')));
})().catch(e=>{console.error(e);process.exitCode=1;});
''')


def test_comparison_rendering_is_phase_accurate_and_escaped():
    run_js(HARNESS + r'''
(async()=>{
  await show(job('aaaaaa'));requests[0].resolve(matched('aaaaaa'));await settle();
  let html=panel.innerHTML;
  assert(html.includes('Сравнить шаг 2'));
  assert(html.includes('/api/jobs/112233/report.html#step-1'));
  assert(html.includes('При сбое')&&html.includes('После успешного шага'));
  assert.equal((html.match(/<img /g)||[]).length,2);
  assert(html.includes('0 совпадений цели')&&html.includes('по селектору'));
  assert(html.toLowerCase().includes('результат поиска не записан'));
  assert(!html.includes('по id')&&!html.includes('Отличий нет'));
  await show(job('bbbbbb'));requests[1].resolve(matched('bbbbbb',{
    confidence:'reference',unknown_environment:['language','language_source','version_code','android'],
    step:{index:1,kind:'wait_gone',label:'<script>hostile</script>'},
    current:{status:'failed',layer:null,shot:null},baseline_step:{status:'ok',layer:'selector',shot:null}}));await settle();
  html=panel.innerHTML;
  assert(html.includes('Среда проверена не полностью')&&html.includes('Язык приложения не измерен'));
  assert(html.includes('Цель отсутствует')&&html.includes('ожидания исчезновения'));
  assert(!html.includes('<script>')&&html.includes('&lt;script&gt;'));
  assert(!html.includes('<img '));assert(!html.includes('Снимок не сохранён'),'comparison facts do not need empty image placeholders');
  await show(job('cccccc'));requests[2].resolve(matched('cccccc',{detail_state:'limited',current_target:null,
    current:{status:'failed',layer:null,shot:null},baseline_step:{status:'ok',layer:null,shot:null}}));await settle();
  assert(panel.innerHTML.includes('Подходящий запуск найден, но подробности этого шага не сохранены'));
  assert(!panel.innerHTML.includes('Цель отсутствует'));
  await show(job('dddddd'));requests[3].resolve(unknown('dddddd','no_matching_inputs','<b>Входы отличаются</b>'));await settle();
  assert.equal(panel.innerHTML,'','no comparable baseline creates no fake action');
  assert(!panel.innerHTML.includes('<button'));
  await show(job('eeeeee'));const unsafe=matched('eeeeee');unsafe.comparison.baseline.job_id='../sibling';
  requests[4].resolve(unsafe);await settle();assert(panel.innerHTML.includes('Не удалось загрузить сравнение'));
  await show(job('ffffff'));const wrongShot=matched('ffffff');wrongShot.comparison.baseline_step.shot='step_01.jpg';
  requests[5].resolve(wrongShot);await settle();assert(panel.innerHTML.includes('Не удалось загрузить сравнение'));
})().catch(e=>{console.error(e);process.exitCode=1;});
''')


def test_comparison_node_survives_step_refresh_with_focus_and_images():
    run_js(r'''
const assert=require('assert'),vm=require('vm'),fs=require('fs');
let panel;
const focused={dataset:{},focus(){this.restored=true}};
const box={_html:'old',contains:n=>n===focused,querySelector:selector=>selector==='#jobComparison'?panel:null};
const original={dataset:{jobId:'aaaaaa'},open:true,image:{loaded:true},contains:n=>n===focused};
panel=original;
const ctx={window:{},document:{activeElement:focused},S:{job:'aaaaaa'},$:id=>id==='jobSteps'?box:panel,
  setHTML:(node,html)=>{if(node._html===html)return;node._html=html;if(node===box){panel={replaceWith(old){panel=old}};}},esc:v=>String(v)};
vm.createContext(ctx);vm.runInContext(fs.readFileSync(process.argv[1],'utf8'),ctx);
// Emulate the browser's innerHTML replacement at the DOM boundary; run the
// actual repaint method responsible for retaining the evidence node.
ctx.jobVisualStepsHtml=()=>'<steps changed by polling>';
ctx.paintJobSteps({id:'aaaaaa',status:'failed',timeline:[]});
assert.strictEqual(panel,original,'polling must retain comparison node and loaded images');
assert(panel.open&&panel.image.loaded);assert(focused.restored,'retained focused control regains focus');
box._html='old';focused.restored=false;
ctx.S.job='bbbbbb';ctx.paintJobSteps({id:'bbbbbb',status:'failed',timeline:[]});
assert.notStrictEqual(panel,original,'another job must never inherit comparison evidence');
''')


def test_real_backend_comparison_dto_reaches_the_failed_step(monkeypatch, tmp_path):
    from test_failure_comparison import make_pair
    from farm import config, adb, execution, compatibility_environment
    from farm.api import jobs as api

    def forbidden(*args, **kwargs):
        raise AssertionError('UI fixture must not run a device, model or scenario')

    monkeypatch.setattr(adb, 'shell', forbidden)
    monkeypatch.setattr(execution, 'freeze', forbidden)
    monkeypatch.setattr(compatibility_environment, 'probe_many', forbidden)
    monkeypatch.setattr(compatibility_environment, 'current', forbidden)
    monkeypatch.setattr(api.runner, 'submit', forbidden)
    failed, clean = make_pair(tmp_path)
    (tmp_path / failed.id / '99_failure.jpg').write_bytes(b'synthetic failure frame')
    (tmp_path / clean.id / 'step_02.jpg').write_bytes(b'synthetic clean frame')
    monkeypatch.setattr(config, 'ARTIFACTS_DIR', tmp_path)
    monkeypatch.setattr(api.runner, 'jobs', {failed.id: failed, clean.id: clean})
    monkeypatch.setattr(api.runner, 'order', [clean.id, failed.id])
    data = api.failure_comparison(failed.id)
    assert data['state'] == 'matched'
    run_js(HARNESS + r'''
const actual=JSON.parse(process.argv[2]);
(async()=>{
  await show(actual.job);assert.equal(requests.length,1);
  requests[0].resolve(actual.comparison);await settle();
  assert(panel.innerHTML.includes('/api/jobs/aaaaaa/report.html#step-1'));
  assert(panel.innerHTML.includes('/api/jobs/bbbbbb/artifacts/99_failure.jpg'));
  assert(panel.innerHTML.includes('/api/jobs/aaaaaa/artifacts/step_02.jpg'));
  assert(panel.innerHTML.includes('0 совпадений цели'));
  const html=ctx.jobVisualStepsHtml(actual.job);
  assert(html.indexOf('class="jerr')<html.indexOf('id="jobComparison"'));
  assert(html.indexOf('id="jobComparison"')<html.indexOf('id="jobReplay"'));
  assert(!html.includes('первое расхождение'));
  await show(job("bad'id"));assert.equal(requests.length,1,'malformed ids cannot enter inline retry handlers');
})().catch(e=>{console.error(e);process.exitCode=1;});
''', {'job': failed.to_dict(with_log=True), 'comparison': data})


def test_partial_report_dto_recovers_once_after_artifact_publication(tmp_path):
    from test_failure_comparison import make_pair, write_report
    from farm.failure_comparison import compare

    failed, clean = make_pair(tmp_path)
    report = tmp_path / failed.id / 'report.json'
    report.write_text('{"job":')
    partial = compare(failed, [failed, clean], tmp_path)
    assert partial['state'] == 'unknown' and partial['reason'] == 'report_invalid'
    write_report(tmp_path, failed)
    complete = compare(failed, [failed, clean], tmp_path)
    assert complete['state'] == 'matched'
    run_js(HARNESS + r'''
(async()=>{
  const payload=JSON.parse(process.argv[2]), id=payload.partial.job_id;
  await show(job(id,{artifacts:[]}));
  requests[0].resolve(payload.partial);await settle();
  await show(job(id,{artifacts:[]}));assert.equal(requests.length,1);
  await show(job(id));assert.equal(requests.length,2,'published complete report must replace the partial read');
  requests[1].resolve(payload.complete);await settle();
  assert(panel.innerHTML.includes('Сопоставимый запуск'));
  await show(job(id));await show(job(id));assert.equal(requests.length,2);
})().catch(e=>{console.error(e);process.exitCode=1;});
''', {'partial': partial, 'complete': complete})
