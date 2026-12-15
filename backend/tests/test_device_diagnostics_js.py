import subprocess
from pathlib import Path
from _node import require_node


def test_diagnostic_ui_unknown_escaping_and_stale_device_responses():
    root=Path(__file__).resolve().parents[2]
    script=r'''
const fs=require('fs'),vm=require('vm'),assert=require('assert');
const node=()=>({innerHTML:'',hidden:true,classList:{contains:()=>true,toggle(){}}});
const n={devCapabilityReport:node(),devOut:node(),devOutput:node(),modal:node()};
const pending=[];
const c={S:{active:'one'},$:id=>n[id],esc:s=>String(s??'').replace(/[<>&"]/g,x=>({'<':'&lt;','>':'&gt;','&':'&amp;','"':'&quot;'}[x])),api:url=>new Promise((resolve,reject)=>pending.push({url,resolve,reject}))};
c.t=k=>JSON.parse(fs.readFileSync(process.argv[1]+'/frontend/strings/ru.json','utf8'))[k]||k;vm.createContext(c);
for(const f of ['device-tools','device-diagnostics'])vm.runInContext(fs.readFileSync(process.argv[1]+'/frontend/js/'+f+'.js','utf8'),c);
const report={checked_at:'2026-12-01T10:00:00Z',history:{saved:true},checks:[{id:'play_integrity',group:'google',title:'Google Play Integrity',status:'setup_required',value:true,detail:'<img onerror=alert(1)>',method:'Google API'}],integrity_setup:{steps:['<script>bad</script>']}};
(async()=>{
 let html=c.ddReportHtml(report);assert(html.includes('Измерено 0 из 1'));assert(html.includes('Нужна настройка'));assert(!html.includes('<img'));assert(!html.includes('<script>'));assert(!html.includes('>Да<'));
 const first=c.showDeviceDiagnostics();c.S.active='two';pending.shift().resolve(report);await first;assert(!n.devCapabilityReport.innerHTML.includes('Измерено'));
 const second=c.showDeviceDiagnostics();c.clearDevOut();pending.shift().resolve(report);await second;assert(n.devCapabilityReport.hidden);
 const third=c.showDeviceDiagnostics();pending.shift().resolve(report);await third;assert(n.devCapabilityReport.innerHTML.includes('Измерено 0'));
 const fourth=c.showDeviceDiagnosticHistory();pending.shift().resolve({items:[]});await fourth;assert(n.devCapabilityReport.innerHTML.includes('Проверок пока нет'));
 const fifth=c.showDeviceDiagnostics();pending.shift().reject(Error('<img>'));await fifth.catch(()=>{});assert(n.devCapabilityReport.innerHTML.includes('role="alert"'));assert(!n.devCapabilityReport.innerHTML.includes('<img>'));
})().catch(e=>{console.error(e);process.exit(1)});
'''
    r=subprocess.run([require_node(),'-e',script,str(root)],text=True,capture_output=True)
    assert r.returncode==0,r.stdout+r.stderr


def test_dedicated_view_discards_late_lab_and_history_results():
    root=Path(__file__).resolve().parents[2]
    script=r'''
const fs=require('fs'),vm=require('vm'),assert=require('assert');
const n={ddRoot:{innerHTML:'',querySelector:()=>({focus(){}})},modal:{classList:{contains:()=>true}},devCapabilityReport:{}};
const pending=[];const c={S:{active:'one'},$:id=>n[id],esc:s=>String(s??'').replace(/</g,'&lt;'),devCapabilityTime:s=>s,api:(url,options)=>new Promise((resolve,reject)=>pending.push({url,options,resolve,reject}))};c.t=k=>JSON.parse(fs.readFileSync(process.argv[1]+'/frontend/strings/ru.json','utf8'))[k]||k;vm.createContext(c);vm.runInContext(fs.readFileSync(process.argv[1]+'/frontend/js/device-diagnostics.js','utf8'),c);
vm.runInContext("DD_VIEW={serial:'one',name:'Test',root:$('ddRoot'),tab:'lab',report:null,items:[],busy:false,loading:false,error:'',sequence:0}",c);
(async()=>{
 let work=c.ddLabAction('install');assert(pending[0].options.method==='POST');assert(pending[0].url.endsWith('/lab/install'));
 c.S.active='two';pending.shift().resolve({status:'installed'});await work;
 assert(!n.ddRoot.innerHTML.includes('Device Lab установлен'));
 c.S.active='one';vm.runInContext("DD_VIEW.busy=false",c);
 work=c.ddLabAction('report');pending.shift().reject(Error('<unsafe>'));await work;
 assert(n.ddRoot.innerHTML.includes('&lt;unsafe>'));assert(!n.ddRoot.innerHTML.includes('<unsafe>'));
 const view=vm.runInContext('DD_VIEW',c);work=c.ddViewHistory(view);n.ddRoot={innerHTML:'replacement'};pending.shift().resolve({items:[]});await work;assert(n.ddRoot.innerHTML==='replacement');
 assert(c.ddCheckCount(1)==='1 проверка');assert(c.ddCheckCount(22)==='22 проверки');assert(c.ddCheckCount(15)==='15 проверок');
})().catch(e=>{console.error(e);process.exit(1)});
'''
    r=subprocess.run([require_node(),'-e',script,str(root)],text=True,capture_output=True)
    assert r.returncode==0,r.stdout+r.stderr
