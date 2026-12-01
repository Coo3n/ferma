"""Saved failure panel ignores stale replies and escapes artifact-derived text."""
from pathlib import Path
import json
import shutil
import subprocess

import pytest


def test_failure_analysis_panel_owns_requests_and_escapes_text(monkeypatch, tmp_path):
    node = shutil.which('node')
    if not node:
        pytest.skip('node unavailable')
    source = Path(__file__).resolve().parents[2] / 'frontend/js/jobs.js'
    # Use the real serializer and replay endpoint. A valid on-disk report can
    # exist while the job's artifact index is still empty (as in older seeds).
    from farm import config, execution, scenarios
    from farm.api import jobs as api
    from farm.devices import runner as R
    from farm.recorder import save, steps
    root = tmp_path / 'artifacts'
    directory = root / 'aaaaaa'
    directory.mkdir(parents=True)
    source_dir = tmp_path / 'scenarios'
    source_dir.mkdir()
    monkeypatch.setattr(config, 'ARTIFACTS_DIR', root)
    monkeypatch.setattr(config, 'SCENARIOS_DIR', source_dir)
    step = steps.normalize_step({'kind': 'click', 'selector': {
        'call': 'click', 'args': 'resourceId="com.demo:id/go"', 'fallbacks': []}})
    path = save.save('demo', {'name': 'Demo', 'description': '', 'watch_popups': False}, {}, [step])
    scenario = execution.freeze(scenarios._load_file(path))
    job = R.Job('aaaaaa', 'demo', 'Demo', 'fake', 'Fake phone', {}, _scenario=scenario)
    job.status, job.finished_at = 'failed', 100
    job.timeline = [{'i': 0, 'label': 'Continue', 'status': 'failed'}]
    monkeypatch.setattr(api.runner, 'get', lambda identity: job if identity == job.id else None)
    monkeypatch.setattr(R, '_app_version', lambda _: None)
    before_report = api.failure_analysis(job.id)
    R._finish_timeline(job, directory)
    (directory / 'failure_size.json').write_text('{"width":1000,"height":2000}')
    without_xml = api.failure_analysis(job.id)
    (directory / 'failure_hierarchy.xml').write_text(
        '<hierarchy><node bounds="[100,0][400,100]" resource-id="com.demo:id/go" '
        'visible-to-user="true" enabled="true"/></hierarchy>')
    payload = {'job': api.get_job(job.id), 'analysis': api.failure_analysis(job.id),
               'before_report': before_report, 'without_xml': without_xml}
    assert payload['job']['artifacts'] == []
    assert payload['analysis']['state'] == 'unique'
    assert before_report['state'] == without_xml['state'] == 'unknown'
    script = r'''
const assert=require('assert'),vm=require('vm'),fs=require('fs');
const actual=JSON.parse(process.argv[2]);
const panel={innerHTML:''},requests=[],nodes={};
let currentJob;
const ctx={window:{},document:{},S:{job:'aaaaaa'},
  $:id=>id==='jobReplay'?panel:(nodes[id]??={innerHTML:'',textContent:'',scrollHeight:0,scrollTop:0,clientHeight:0}),
  t:(key,args)=>key+(args?' '+JSON.stringify(args):''),
  esc:v=>String(v??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c])),
  setHTML:(n,h)=>n.innerHTML=h,setText:(n,h)=>n.textContent=h,
  api:url=>url.endsWith('/failure-analysis')
    ?new Promise((resolve,reject)=>requests.push({url,resolve,reject}))
    :Promise.resolve(currentJob)};
vm.createContext(ctx);vm.runInContext(fs.readFileSync(process.argv[1],'utf8'),ctx);
// Keep the real polling entry point and replay rendering, but omit unrelated UI.
ctx.syncJobLive=()=>{};ctx.isActive=()=>false;ctx.jobStatusWord=v=>v;
ctx.decisionBar=()=>'';ctx.jobRepairHtml=()=>'';ctx.renderArtifacts=()=>{};
ctx.paintJobSteps=job=>{panel.innerHTML=ctx.jobReplayHtml(job.id)};
const job=(id,extra={})=>({id,status:'failed',finished_at:100,artifacts:['report.json'],log:[],...extra});
const show=async value=>{currentJob=value;ctx.S.job=value.id;await ctx.refreshJobLog()};
const settle=()=>new Promise(setImmediate);
(async()=>{
  // Wait for completion, then let the actual endpoint inspect the saved files.
  await show({...actual.job,finished_at:null});
  assert.equal(requests.length,0);
  assert(panel.innerHTML.includes('Сохраняем данные сбоя'));
  await show(actual.job);
  assert.equal(requests.length,1,'opening a completed failure must analyze without a click');
  assert.equal(requests[0].url,'/api/jobs/aaaaaa/failure-analysis');
  assert(panel.innerHTML.includes('jobs.replay_loading'));
  assert(!panel.innerHTML.includes('<button'));
  await show(actual.job);await show(actual.job);
  assert.equal(requests.length,1,'polling must not duplicate an in-flight replay');
  requests[0].resolve(actual.analysis);
  await settle();await show(actual.job);
  await show({...actual.job,artifacts:['report.json']});
  assert.equal(requests.length,1,'completed local diagnosis is reused while this job is selected');
  assert(panel.innerHTML.includes('jobs.replay_unique'));assert(!panel.innerHTML.includes('<button'));

  await show(job('bbbbbb'));assert.equal(requests.length,2);
  await show(job('cccccc'));assert.equal(requests.length,3);const before=panel.innerHTML;
  requests[1].resolve({basis:'saved_snapshot',state:'unique',checks:[],step:{index:0,label:'old'}});
  await settle();assert.equal(panel.innerHTML,before,'old run must not paint the new run');
  requests[2].resolve({basis:'saved_snapshot',state:'absent',message:'',
    step:{index:1,kind:'wait_gone',label:'<img src=x onerror=alert(1)>'},
    checks:[{label:'<script>bad()</script>',matches:0,visible_matches:null,enabled_matches:0}]});
  await settle();assert(panel.innerHTML.includes('jobs.replay_absent'));
  assert(!panel.innerHTML.includes('<script>')&&!panel.innerHTML.includes('<img'));
  assert(panel.innerHTML.includes('&lt;script&gt;'));
  assert(panel.innerHTML.includes('jobs.replay_snapshot'));
  assert(panel.innerHTML.includes('jobs.replay_disappearance'));
  assert(!panel.innerHTML.includes('<button'));

  await show(job('dddddd'));
  requests[3].resolve({basis:'saved_snapshot',state:'unknown',checks:[],message:'<b>Нет XML</b>'});
  await settle();await show(job('dddddd'));assert.equal(requests.length,4);
  assert(panel.innerHTML.includes('&lt;b&gt;Нет XML&lt;/b&gt;'));
  assert(panel.innerHTML.indexOf('<details')<panel.innerHTML.indexOf('Нет XML'),'missing evidence explanation belongs in the disclosure');
  assert(panel.innerHTML.includes('Данных для разбора недостаточно'));
  assert(!/<details[^>]* open/.test(panel.innerHTML));
  assert(!panel.innerHTML.includes('<button'),'unknown is not a request error');

  await show(job('eeeeee'));requests[4].reject(Error('<b>network error</b>'));await settle();
  assert(panel.innerHTML.includes('&lt;b&gt;network error&lt;/b&gt;'));
  assert(panel.innerHTML.includes('Повторить разбор'));
  assert(!panel.innerHTML.includes('<details'),'load error and retry remain visible, unlike missing evidence');
  await show(job('eeeeee'));assert.equal(requests.length,5,'errors must not retry on every poll');
  const retry=ctx.jobReplayAnalyze('eeeeee');assert.equal(requests.length,6);
  requests[5].resolve({basis:'saved_snapshot',state:'ambiguous',checks:[]});await retry;
  assert(panel.innerHTML.includes('jobs.replay_ambiguous'));assert(!panel.innerHTML.includes('<button'));

  await show(job('ffffff'));const closedView=panel.innerHTML;
  ctx.jobReplayReset();ctx.S.job=null;
  requests[6].resolve({basis:'saved_snapshot',state:'unique',checks:[]});await settle();
  assert.equal(panel.innerHTML,closedView,'closed view must ignore late replies');
  for(const extra of [{status:'passed'},{status:'running'},
      {error_info:{kind:'operation_uncertain'}},{error_info:{kind:'operation_unavailable'}}]){
    await show(job('aabbcc',extra));
  }
  assert.equal(requests.length,7,'ineligible outcomes must not start local analysis');

  // Completion can precede report writing. Retry unknown once when the report
  // becomes listed, but never retry every poll or fabricate a missing-file reason.
  await show(job('bbccdd',{artifacts:[]}));assert.equal(requests.length,8);
  requests[7].resolve(actual.before_report);await settle();
  assert(panel.innerHTML.includes(ctx.esc(actual.before_report.message)));
  await show(job('bbccdd',{artifacts:[]}));assert.equal(requests.length,8);
  await show(job('bbccdd'));assert.equal(requests.length,9);
  await show(job('bbccdd'));assert.equal(requests.length,9);
  requests[8].resolve(actual.without_xml);await settle();
  await show(job('bbccdd'));await show(job('bbccdd'));
  assert.equal(requests.length,9,'unknown after the bounded recheck must remain stable');
  assert(panel.innerHTML.includes(ctx.esc(actual.without_xml.message)));
  assert(!panel.innerHTML.includes('<button'));
  assert(requests.every(r=>r.url.endsWith('/failure-analysis')),'replay must only use its read-only route');
})().catch(e=>{console.error(e);process.exitCode=1;});
'''
    result = subprocess.run([node, '-e', script, str(source), json.dumps(payload)], capture_output=True, text=True)
    assert result.returncode == 0, result.stdout + result.stderr
