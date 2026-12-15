import subprocess
from pathlib import Path
from _node import require_node


def test_resilience_ui_runs_without_phone_and_ignores_stale_requests():
    root=Path(__file__).resolve().parents[2]
    script=r'''
const fs=require('fs'),vm=require('vm'),assert=require('assert');
let visible=true;const node=()=>({innerHTML:'',contains:()=>false,querySelector:()=>null});
const n={fdRoot:node(),mTitle:node(),mBody:node(),mActs:node(),modal:{classList:{contains:()=>visible}}};
const pending=[];
const c={document:{activeElement:null},$:id=>n[id],esc:s=>String(s??'').replace(/[<>&]/g,x=>({'<':'&lt;','>':'&gt;','&':'&amp;'}[x])),ddIcon:()=>'',devCapabilityTime:s=>s,modalSheet(){},openModal(){},setTimeout(){},clearTimeout(){},api:(url,options)=>new Promise((resolve,reject)=>pending.push({url,options,resolve,reject}))};
const strings=JSON.parse(fs.readFileSync(process.argv[1]+'/frontend/strings/ru.json','utf8'));
c.t=key=>{assert(Object.hasOwn(strings,key),key);return strings[key]};
vm.createContext(c);vm.runInContext(fs.readFileSync(process.argv[1]+'/frontend/js/fleet-diagnostics.js','utf8'),c);
(async()=>{
 let opening=c.fleetDiagnosticsOpen();pending.shift().resolve({scope:{online:0,total:0,limit:500},job:null});await opening;
 assert(n.fdRoot.innerHTML.includes('Надёжность проверок'));
 assert(n.fdRoot.innerHTML.includes('Нет телефонов в сети'));
 let load=c.fdMode('resilience');assert(pending[0].url.endsWith('/resilience'));pending.shift().resolve({items:[]});await load;
 assert(n.fdRoot.innerHTML.includes('Запустить подмены'));
 let run=c.fdResilienceRun();assert(pending[0].options.method==='POST');await c.fdResilienceRun();assert(pending.length===1);
 const report={id:'a',status:'attention',checked_at:'date',summary:{detected:2,missed:1,error:1,control_passed:1,control_failed:0,not_tested:3},cases:[{id:'one',group:'telemetry',title:'<img>',status:'missed',expected:'reject',actual:'<script>',action:'fix'}],code_version:'v',suite_version:1};
 pending.shift().resolve(report);await run;
 assert(n.fdRoot.innerHTML.includes('Подмена прошла: 1'));assert(n.fdRoot.innerHTML.includes('Тест не выполнен: 1'));assert(n.fdRoot.innerHTML.includes('Защита сработала: 2'));assert(!n.fdRoot.innerHTML.includes('Обнаружено:'));assert(n.fdRoot.innerHTML.includes('&lt;img&gt;'));assert(!n.fdRoot.innerHTML.includes('<script>'));

 // Only the introductory help is collapsible. Findings must stay visible.
 const help='<details class="fd-footer"><summary>Как работает проверка</summary>';
 assert(n.fdRoot.innerHTML.includes(help));
 assert(!n.fdRoot.innerHTML.replace(help,'').includes('<details'));
 assert(n.fdRoot.innerHTML.indexOf('</details>')<n.fdRoot.innerHTML.indexOf('id="frResult"'));
 c.fdResilienceCaseOpen(0);assert(n.fdRoot.innerHTML.includes('&lt;script&gt;'));assert(n.fdRoot.innerHTML.includes('К результатам'));
 c.fdResilienceCaseClose();assert(!n.fdRoot.innerHTML.includes('&lt;script&gt;'));
 c.fdResilienceFilter('history');assert(n.fdRoot.innerHTML.includes('Подмена прошла: 1'));assert(!n.fdRoot.innerHTML.includes('&lt;img&gt;'));
 c.fdResilienceSelect(0);assert(n.fdRoot.innerHTML.includes('Подмена прошла: 1'));
 const many={...report,cases:Array.from({length:14},(_,i)=>({id:'c'+i,group:i<8?'parser':'session',status:'detected',title:'CASE_'+i}))};
 let page=c.fdResilienceResults({items:[many],filter:'detected'},many);assert(page.includes('CASE_0'));assert(!page.includes('CASE_6'));
 page=c.fdResilienceResults({items:[many],filter:'detected',page:1},many);assert(page.includes('CASE_6'));assert(!page.includes('CASE_0'));
 page=c.fdResilienceResults({items:[many],filter:'detected',group:'session'},many);assert(page.includes('CASE_8'));assert(!page.includes('CASE_0'));

 let old=c.fdResilienceLoad();n.fdRoot=node();let fresh=c.fleetDiagnosticsOpen();
 pending.shift().resolve({items:[{...report,id:'OLD_REPORT'}]});await old;
 assert(!n.fdRoot.innerHTML.includes('OLD_REPORT'));pending.shift().resolve({scope:{online:0,total:0,limit:500},job:null});await fresh;
 let archive=c.fdMode('resilience');pending.shift().resolve({items:[{...report,requires_recheck:true}]});await archive;
 assert(n.fdRoot.innerHTML.includes('Архив'));assert(n.fdRoot.innerHTML.includes('Повторите'));
 let failed=c.fdResilienceRun();pending.shift().reject(Error('Storage unavailable'));await failed;
 assert(n.fdRoot.innerHTML.includes('Storage unavailable'));assert(n.fdRoot.innerHTML.includes('Архив'));
})().catch(e=>{console.error(e);process.exit(1)});
'''
    r=subprocess.run([require_node(),'-e',script,str(root)],text=True,capture_output=True)
    assert r.returncode==0,r.stdout+r.stderr
