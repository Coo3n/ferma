"""Draft conditions remain editable; accepted conditions are immutable advice."""
from pathlib import Path
import subprocess
from _node import require_node


def test_environment_requirements_payload_invalidation_and_rendering():
    source = Path(__file__).resolve().parents[2] / 'frontend/js/task-package.js'
    script = r'''
const fs=require('fs'),vm=require('vm'),assert=require('assert');
const nodes={mTitle:{},mBody:{},mActs:{},modal:{classList:{contains:()=>true}}};
const requests=[],pending=[],storage=new Map();let uuid=0;
const c={console,window:{},sessionStorage:{getItem:k=>storage.get(k)||null,setItem:(k,v)=>storage.set(k,v),removeItem:k=>storage.delete(k)},crypto:{randomUUID:()=>String(++uuid)},
 S:{scenarios:[{key:'demo',name:'Demo',params:{}}],devices:[]},
 $:id=>nodes[id],esc:s=>String(s).replaceAll('&','&amp;').replaceAll('<','&lt;').replaceAll('"','&quot;'),modalSheet(){},openModal(){},
 post:(url,data)=>new Promise((resolve,reject)=>{requests.push({url,data});pending.push({resolve,reject});}),api:async()=>[]};
vm.createContext(c);vm.runInContext(fs.readFileSync(process.argv[1],'utf8'),c);
function open(){nodes.tpRoot={};c.tpOpen('demo');Object.assign(c.window.TP,{csv:'kept',preview:{preview_id:'p',preview_revision:'v',valid:true,rows:[{row_id:'1',serial:'A'}]},trial:'1',wavePlan:{sentinel:true}});c.tpRender();return c.window.TP;}
function measured(status='matched'){return {status:'measured',age_ms:0,checked_at:new Date().toISOString(),report:{os:{sdk:34}},requirements_check:{status,requirements_revision:'r',checks:[{id:'min_api',status,expected:33,observed:32,observed_at:new Date().toISOString(),method:'getprop',reason:'below_required_api',action:'Выберите API 33 или выше'}]}};}
(async()=>{
 let state=open();assert.equal(c.tpRequirements(state).value,null);assert.ok(nodes.tpRoot.innerHTML.includes('Условия проверки'));
 assert.ok(!nodes.tpRoot.innerHTML.includes('class="tp-requirements" open'));
 let task=c.tpCheckReadiness('accept');assert.ok(!('requirements' in requests.at(-1).data));pending.shift().resolve({devices:{A:measured('not_configured')}});await task;assert.ok(nodes.tpRoot.innerHTML.includes('class="tp-readiness-counts"'),'legacy measurement totals disappeared');
 const oldKey=c.tpReadinessScope(state,'accept').key,preview=state.preview,wavePlan=state.wavePlan;
 const beforeHtml=nodes.tpRoot.innerHTML;
 c.tpRequirementsEdit('min_api','33');assert.equal(state.readiness,null);assert.equal(state.preview,preview);assert.equal(state.wavePlan,wavePlan);assert.equal(state.csv,'kept');
 assert.equal(nodes.tpRoot.innerHTML,beforeHtml,'editing replaced the focused form');assert.notEqual(c.tpReadinessScope(state,'accept').key,oldKey);
 c.tpRequirementsAdd();c.tpRequirementsEdit('package','com.example.app',0);c.tpRequirementsEdit('version_code','000900719925474099300001',0);
 const normalized=c.tpRequirements(state).value;assert.equal(normalized.apps[0].version_code,'900719925474099300001');assert.equal(typeof normalized.apps[0].version_code,'string');
 c.tpRequirementsEdit('emulator_policy','physical_only');task=c.tpCheckReadiness('accept');assert.equal(requests.at(-1).data.requirements.schema,1);assert.equal(requests.at(-1).data.requirements.min_api,33);
 pending.shift().resolve({devices:{A:measured('mismatch')}});await task;
 assert.ok(nodes.tpRoot.innerHTML.includes('Есть расхождения'));assert.ok(!nodes.tpRoot.innerHTML.includes('class="tp-readiness-counts"'),'configured conditions duplicated measurement totals');assert.ok(nodes.tpRoot.innerHTML.includes('Ожидается: 33 → измерено: 32'));
 assert.ok(nodes.tpRoot.innerHTML.indexOf('tp-requirements-result')<nodes.tpRoot.innerHTML.indexOf('Измерения и способы проверки'));
 assert.equal(state.readiness.hasErrors,false,'mismatch became an error acknowledgement gate');assert.ok(!c.tpLaunchButton(state,'accept','Launch').includes(' disabled'));
 state.readiness.devices[0].requirements_check.status='unknown';assert.ok(!c.tpLaunchButton(state,'accept','Launch').includes(' disabled'),'unknown conditions blocked launch');
 const matchedHtml=c.tpRequirementsResult(measured());
 assert.ok(matchedHtml.includes('<details class="tp-requirements-matched-details"><summary>Что проверено</summary>'));
 assert.ok(matchedHtml.indexOf('Что проверено')<matchedHtml.indexOf('tp-requirements-check'));
 for(const status of ['mismatch','unknown'])assert.ok(!c.tpRequirementsResult(measured(status)).includes('tp-requirements-matched-details'),'attention checks were collapsed');
 assert.equal((nodes.tpRoot.innerHTML.match(/Допуск приложения, сервера и Play Integrity неизвестны/g)||[]).length,1,'overall limitation should appear once');
 const unsafe=measured('unknown');Object.assign(unsafe.requirements_check.checks[0],{id:'app:<img>',expected:'<img>',observed:'<script>',action:'<script>',reason:'<img>',method:'<img>'});
 const escaped=c.tpRequirementsResult(unsafe);assert.ok(!escaped.includes('<img>'));assert.ok(!escaped.includes('<script>'));assert.ok(escaped.includes('&lt;script>'));
 for(const invalid of ['0','1000','1.5','-1','1e2']){c.tpRequirementsEdit('min_api',invalid);assert.ok(c.tpRequirements(state).error);}
 let count=requests.length;await c.tpCheckReadiness('accept');assert.equal(requests.length,count,'invalid requirements sent request');
 c.tpRequirementsEdit('min_api','33');c.tpRequirementsAdd();c.tpRequirementsEdit('package','com.example.app',1);c.tpRequirementsEdit('version_code','42',1);assert.ok(c.tpRequirements(state).error.includes('повторяется'));c.tpRequirementsRemove(1);
 c.tpRequirementsEdit('version_code','1'.repeat(25),0);assert.ok(c.tpRequirements(state).error);c.tpRequirementsEdit('version_code','42',0);
 const key=c.tpReadinessScope(state,'accept').key;task=c.tpCheckReadiness('accept');
 // A response for another normalized condition set must never be adopted.
 state.requirements.min_api='34';assert.notEqual(c.tpReadinessScope(state,'accept').key,key);pending.shift().resolve({devices:{A:measured()}});await task;assert.equal(c.tpReadinessFor(state,'accept'),null);
 state.busy=false;state.package={requirements:{schema:1,min_api:33,apps:[],emulator_policy:'unspecified'},package_id:'a'.repeat(32),manifest_revision:'r',can_start:true,rows:[{row_id:'2',serial:'A',status:'pending'}]};const pkg=state.package;c.tpRequirementsEdit('min_api','35');assert.equal(state.package,pkg);assert.equal(c.tpReadinessScope(state,'start').requirements.min_api,33);
 state=open();assert.equal(c.tpRequirements(state).value,null,'new dialog retained conditions');assert.equal(state.requirementsOpen,false);
 console.log('DONE');
})().catch(e=>{console.error(e);process.exitCode=1});
'''
    result = subprocess.run([require_node(), '-e', script, str(source)], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    assert 'DONE' in result.stdout
