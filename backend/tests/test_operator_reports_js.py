"""Operator recovery must preserve scenario settings and uncertain-operation gates."""
from pathlib import Path
import subprocess

from _node import require_node


def test_group_and_inbox_retry_barriers():
    folder = Path(__file__).resolve().parents[2] / 'frontend/js'
    checker = r"""
const fs=require('node:fs'),vm=require('node:vm'),assert=require('node:assert/strict');
const state={window:{},S:{},document:{addEventListener(){}},t:key=>key,esc:String, jobStatusWord:String};
vm.createContext(state);
for(const file of ['jobs','inbox']) vm.runInContext(fs.readFileSync(process.argv[1]+'/'+file+'.js','utf8'),state);
const first={id:'a',status:'failed',scenario_key:'post',params:{name:'A',n:1},serial:'x'};
const other={...first,id:'b',serial:'y',params:{n:1,name:'A'}};
assert.equal(state.rerunFailedPlan([first,other]).serials.length,2);
assert.equal(state.rerunFailedPlan([first,{...other,scenario_key:'video'}]),null);
assert.equal(state.rerunFailedPlan([first,{...other,params:{name:'B'}}]),null);
assert.ok(state.inboxCanRerun(first));
for (const options of [{origin:'recorder_draft'}, {scenario_available:false}, {resume:{enabled:true}},
    {error_info:{kind:'operation_uncertain'}}, {error_info:{kind:'operation_unavailable'}}]) {
    assert.ok(!state.inboxCanRerun({...first,...options}));
}
state.S.jobs=[{...first,finished_at:Date.now()/1000-60},{...other,finished_at:Date.now()/1000}];
assert.equal(state.inboxItems().failed[0].id,'b');
"""
    subprocess.run([require_node(), '-e', checker, str(folder)], check=True)


def test_repair_more_than_eight_targets_and_window_diagnostics():
    folder = Path(__file__).resolve().parents[2] / 'frontend/js'
    checker = r"""
const fs=require('node:fs'),vm=require('node:vm'),assert=require('node:assert/strict');
const strings=JSON.parse(fs.readFileSync(process.argv[1]+'/../strings/ru.json','utf8'));
const focus=[],box={innerHTML:'',querySelectorAll:()=>Array.from({length:10},(_,i)=>({focus:()=>focus.push(i)}))};
const state={window:{},S:{},document:{addEventListener(){}},t:(key,args={})=>strings[key].replace(/\{(\w+)\}/g,(_,name)=>args[name]),esc:s=>String(s).replaceAll('<','&lt;'),recIcon:()=>'', $:()=>box};
vm.createContext(state);
for(const file of ['repair','situations']) vm.runInContext(fs.readFileSync(process.argv[1]+'/'+file+'.js','utf8'),state);
vm.runInContext("RP.list=Array.from({length:10},(_,i)=>({text:'target-'+i,bounds:[0,0,1,1],selectors:[{call:'click'}]}));RP.dump={nodes:RP.list}",state);
state.repairRenderMatches('target');
assert.match(box.innerHTML,/Показать ещё · 2/);assert.doesNotMatch(box.innerHTML,/target-9/);
state.repairRenderMatches('target',16);assert.match(box.innerHTML,/target-9/);assert.deepEqual(focus,[8]);
const rule={enabled:false,app_version:'1',when:{any:[{all:[{text:'<control>'}],none:[{textContains:'Popup'}]}]}};
const html=state.situationCompareHtml(rule,{recognized:false,application_ok:true,window_ok:true,version_ok:false,
    groups:[{all:[false],none:[true]}]});
for(const term of ['Не найдено','Мешает распознаванию','Решение выключено','Версия приложения изменилась','&lt;control>']) assert.ok(html.includes(term));
"""
    subprocess.run([require_node(), '-e', checker, str(folder)], check=True)
