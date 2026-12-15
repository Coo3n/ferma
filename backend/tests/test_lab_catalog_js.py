"""Lab tools are read only and only queried on explicit disclosure."""
import subprocess
from pathlib import Path

from _node import require_node


def run_js(body):
    js = Path(__file__).resolve().parents[2] / "frontend/js/lab-catalog.js"
    setup = r"""
const assert=require('node:assert/strict'), vm=require('node:vm'), fs=require('node:fs');
let calls=[], result={packages:['org.mlm.batstats']};
const ctx={api:async (...args)=>{calls.push(args);if(result instanceof Error)throw result; return result}};
vm.runInNewContext(fs.readFileSync(process.argv[1],'utf8'),ctx);
function mount(extra={}) {
    const d={serial:'phone:55',lab_only:true,available:false,online:true,battery:80,temperature:31.2,...extra};
    const statuses=Array.from({length:12},()=>({dataset:{},parentElement:{}})), note={}, summary={}, button={}, filter={value:'all'}, report={};
    const p={isConnected:true,open:false,querySelector:s=>({
        '.lab-measure span':note,button,'summary span':summary,select:filter,'.lab-toolbar span':report
    })[s],querySelectorAll:s=>statuses};
    const box={replaceChildren(){this.innerHTML=''},querySelector:s=>p};
    ctx.labCatalogMount(box,d);
    return {box,p,note,summary,button,statuses,filter,report,async expand(){
        p.open=true;await p.ontoggle();return statuses.map(s=>s.textContent);
    }};
}
(async()=>{
"""
    script = setup + body + "\n})().catch(err=>{console.error(err); process.exitCode=1;});"
    subprocess.run([require_node(), "-e", script, str(js)], check=True, timeout=10)


def test_lab_tools_require_explicit_disclosure_and_free_phone():
    run_js(r"""
for(const d of [{lab_only:false},{lab_only:'true'},{lab_state_error:true}]){
    assert.equal(mount(d).box.innerHTML,'');
}
for(const d of [{online:false},{busy_job:'job'},{busy_action:true},{rest:'hot'},{enabled:false}]){
    const c=mount(d);await c.expand();assert.match(c.report.textContent,/недоступна/);
}
const c=mount();
assert.match(c.box.innerHTML,/tswistak\/Battery-Monitor/);
assert.match(c.box.innerHTML,/mlm-games\/BatStats/);
assert.match(c.box.innerHTML,/performance.md/);
await c.p.ontoggle();
assert.equal(calls.length,0);
assert.deepEqual((await c.expand()).slice(0,2),['Не найдено','Установлено']);
assert.match(c.report.textContent,/1 из 12/);
assert.deepEqual(calls,[['/api/devices/phone%3A55/lab-tools']]);
for(result of [new Error(),null,{packages:['other']},{packages:null}]){
    assert((await c.expand()).every(value=>value==='—'));assert.match(c.report.textContent,/Не удалось проверить/);
}
result={packages:['codes.swistak.batterymonitor']};
assert.deepEqual((await c.expand()).slice(0,2),['Установлено','Не найдено']);
result={packages:['org.fossify.gallery','org.fossify.filemanager','com.island.recorder']};
await c.expand();
const visible=()=>c.statuses.filter(el=>!el.parentElement.hidden);
c.filter.value='found';c.filter.onchange();assert.equal(visible().length,3);
const count=calls.length;
c.filter.value='media';c.filter.onchange();assert.equal(visible().length,4);
assert.match(c.report.textContent,/2 из 4/);
assert.equal(calls.length,count);
""")


def test_lab_measurements_are_local_and_per_phone():
    run_js(r"""
assert(mount().button.disabled);
assert(mount({serial:'two',battery:23}).button.disabled);
const c=mount({battery:75,temperature:32.7});
assert.match(c.note.textContent,/-5 п. п./);
assert.match(c.note.textContent,/\+1,5 °C/);
c.button.onclick();
assert(c.button.disabled);
assert(mount({online:false,battery:0}).button.disabled);
const other=mount({temperature:null});
assert.match(other.note.textContent,/\+5 п. п./);
assert(!other.note.textContent.includes('°C'));
assert.match(mount({serial:'two',battery:22}).note.textContent,/-1 п. п./);
assert.equal(calls.length,0);
""")

def test_lab_catalog_keeps_server_and_browser_in_sync():
    import json
    from farm.api.devices import _LAB_TOOLS
    js = Path(__file__).resolve().parents[2] / "frontend/js/lab-catalog.js"
    tools = json.loads(js.read_text().split("const tools = ", 1)[1].split(";", 1)[0])
    assert len(tools) == len(_LAB_TOOLS) == 12
    assert {row[2] for row in tools} == _LAB_TOOLS
