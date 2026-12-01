"""Offline regressions: a failed list request is not an empty list or endless loader."""
import subprocess
from pathlib import Path

import pytest

from _node import require_node


JS = Path(__file__).resolve().parents[2] / "frontend" / "js"
SCRIPT = r"""
const fs = require('fs'), vm = require('vm'), assert = require('assert');
const [dir, name, mode] = process.argv.slice(1);
const specs = {
  scenarios: {box:'scList', load:'loadScenarios()', state:'S.scenarios', loaded:'S.scenariosLoaded',
    row:{key:'one',name:'Saved scenario',description:''}, marker:'Saved scenario'},
  jobs: {box:'jobList', load:'pollJobs()', state:'S.jobs', loaded:'S.jobsLoaded',
    row:{id:'one',scenario_name:'Saved run',device_name:'Phone',status:'passed'}, marker:'Saved run'},
  schedule: {box:'schList', load:'loadSchedules()', state:'SCH.items', loaded:'SCH.loaded',
    row:{id:'one',name:'Saved shift',scenario_name:'Scenario',enabled:true,runs_per_day:1,
      target:{kind:'all'},days:[0],window:{from:'09:00',to:'18:00'}}, marker:'Saved shift'},
  apklib: {box:'apkList', load:'apkShow()', state:'APK_LIB.list', loaded:'APK_LIB.list !== null',
    row:{package:'org.example',name:'Saved app',version_code:1}, marker:'Saved app'},
};
const spec = specs[name], nodes = new Map();
function node(id) {
  if (!nodes.has(id)) {
    let html = '';
    nodes.set(id, {id, writes:0, hidden:false, textContent:'',
      classList:{toggle(){}}, querySelectorAll:()=>[], addEventListener(){},
      get innerHTML(){return html}, set innerHTML(value){
        this.writes++; html=value;
        for (const match of value.matchAll(/id="([^"]+)"/g)) node(match[1]);
      }});
  }
  return nodes.get(id);
}
let fail = true, response = [], requests = 0;
const strings = JSON.parse(fs.readFileSync(dir+'/../strings/ru.json','utf8'));
const ctx = {console, S:{scenarios:[],jobs:[],scenario:null,job:null},
  $:id => ['scTools','scCards','scQ'].includes(id) ? nodes.get(id) : node(id),
  document:{querySelectorAll:()=>[],querySelector:()=>null},
  api:async()=>{requests++; if(fail) throw Error('<unsafe network failure>'); return response;},
  t:key=>strings[key] || key, esc:s=>String(s ?? '').replaceAll('<','&lt;'),
  toast(){}, emptyArtSvg:()=>'', setText:(el,text)=>{if(el) el.textContent=text;},
  jobStatusWord:s=>s, renderRunbar(){}, declOfNum:()=> 'items'};
ctx.window=ctx;
vm.createContext(ctx);
const core = fs.readFileSync(dir+'/core.js','utf8');
for (const fn of ['emptyBig','startPanel','setHTML']) {
  vm.runInContext(core.match(new RegExp('function '+fn+'\\([^]*?^}', 'm'))[0],ctx);
}
vm.runInContext(fs.readFileSync(dir+'/'+name+'.js','utf8'),ctx);
// The parameter editor and log fetching are separate components; keep list rendering real.
if(name==='scenarios') vm.runInContext('renderParams=()=>{}',ctx);
if(name==='jobs') vm.runInContext('refreshJobLog=()=>{}',ctx);
const run = code=>vm.runInContext(code,ctx);
const settle = async code=>{await run(code); await new Promise(resolve=>setImmediate(resolve));};
const html = ()=>node(spec.box).innerHTML + (nodes.get('scCards')?.innerHTML || '');
(async()=>{
  node(spec.box).innerHTML='<div aria-busy="true">loading</div>';
  if(mode==='retry') {
    await settle(spec.load);
    assert.match(html(), /Не удалось загрузить/, 'initial failure must remain visible in the list');
    assert.doesNotMatch(html(), /aria-busy="true"|<unsafe network failure>/);
    assert.ok(!run(spec.loaded), 'failed request must not mark data as loaded');
    const retry = html().match(/<button[^>]*onclick="([^"]+)"[^>]*>[\s\S]*?Повторить/);
    assert.ok(retry, 'persistent error must offer an actual retry button');
    await settle(retry[1]);
    assert.match(html(), /Не удалось загрузить/, 'another failure keeps recovery available');
    fail=false; response=[spec.row];
    const before=requests;
    await settle(retry[1]);
    assert.equal(requests, before+1, 'clicking retry fetches again');
    assert.match(html(),new RegExp(spec.marker));
    assert.doesNotMatch(html(),/Не удалось загрузить|aria-busy="true"/);
    assert.ok(run(spec.loaded));
  } else {
    fail=false; response=mode==='empty' ? [] : [spec.row];
    await settle(spec.load);
    assert.ok(run(spec.loaded));
    run("S.scenario='one'; S.job='one';");
    if(name==='schedule') run("SCH.open.add('one'); SCH.plans.one={draft:'keep'}");
    node('editor').innerHTML='unsaved editor';
    const saved=run(spec.state), before=html(), writes=node(spec.box).writes;
    fail=true;
    await settle(spec.load);
    assert.strictEqual(run(spec.state),saved,'network failure must preserve the cached list');
    assert.equal(html(),before,'later failure must preserve list/empty state');
    assert.equal(node(spec.box).writes,writes,'failure must not recreate existing controls');
    assert.equal(ctx.S.scenario,'one'); assert.equal(ctx.S.job,'one');
    assert.equal(node('editor').innerHTML,'unsaved editor');
    if(name==='schedule') assert.ok(run("SCH.open.has('one') && SCH.plans.one.draft==='keep'"));
  }
})().catch(e=>{console.error(e);process.exitCode=1});
"""


@pytest.mark.parametrize("name", ["scenarios", "jobs", "schedule", "apklib"])
@pytest.mark.parametrize("mode", ["retry", "loaded", "empty"])
def test_list_load_error_recovery_and_cached_state(name, mode):
    result = subprocess.run(
        [require_node(), "-e", SCRIPT, str(JS), name, mode],
        capture_output=True, text=True,
    )
    assert result.returncode == 0, result.stderr
