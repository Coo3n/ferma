import subprocess
from pathlib import Path
from _node import require_node


def test_fleet_ui_isolated_requests_escaping_and_stops_polling_after_close():
    root=Path(__file__).resolve().parents[2]
    script=r'''
const fs=require('fs'),vm=require('vm'),assert=require('assert');
let visible=true;
const root=()=>({innerHTML:'',contains:()=>false,querySelector:()=>null});
const n={fdRoot:root(),mBody:root(),mActs:root(),mTitle:root(),modal:{classList:{contains:()=>visible}}};
const pending=[],timers=new Map();let tid=0;
const c={t:k=>k,S:{active:null,devices:[]},document:{activeElement:null},$:id=>n[id],esc:s=>String(s??'').replace(/[<>&"']/g,x=>({'<':'&lt;','>':'&gt;','&':'&amp;','"':'&quot;',"'":'&#39;'}[x])),modalSheet(){},openModal(){visible=true},ddIcon:()=>'',ddCheckHtml:check=>'<p>'+c.esc(check.title)+'</p>',devCapabilityTime:s=>s,
 api:(url,options)=>new Promise((resolve,reject)=>pending.push({url,options,resolve,reject})),
 setTimeout:fn=>{timers.set(++tid,fn);return tid},clearTimeout:id=>timers.delete(id)};
vm.createContext(c);vm.runInContext(fs.readFileSync(process.argv[1]+'/frontend/js/fleet-diagnostics.js','utf8'),c);
const scope={total:2,online:1,offline:1,limit:500};
const row={serial:'one/phone',name:'<img onerror=alert(1)>',status:'completed',summary:{measured:1,total:2,unknown:1,attention:0,setup_required:0},report_id:17,history_saved:true,checked_at:'date'};
const job={id:'batch',status:'running',total:2,finished:1,counts:{queued:1,running:0,completed:1,error:0,skipped:0,cancelled:0},devices:[row,{serial:'two',name:'Second',status:'queued'}]};
const complete={...job,status:'completed',finished:2,counts:{...job.counts,queued:0,completed:2}};
assert(c.fdEvidenceBrief(complete).includes('допуск вашим сервисом не проверен'));
assert(c.fdEvidenceBrief(complete).includes('Проверок без измерений: 1'));
assert(c.fdEvidenceBrief(complete).includes('Телефонов без отчёта: 1'));
assert(c.fdEvidenceBrief({...complete,devices:[{...row,summary:{...row.summary,attention:1}}]}).includes('требуют разбора'));
assert(!c.fdEvidenceBrief(job),'in-progress batch must not claim a settled conclusion');
(async()=>{
 let first=c.fleetDiagnosticsOpen();assert(c.S.active===null);assert(pending[0].url==='/api/diagnostics/fleet');
 n.fdRoot=root();let second=c.fleetDiagnosticsOpen();
 pending.shift().resolve({scope,job:{...job,id:'OLD'}});await first;assert(!n.fdRoot.innerHTML.includes('OLD'));
 pending.shift().resolve({scope,job:null});await second;assert(n.fdRoot.innerHTML.includes('Начать проверку'));assert(timers.size===0);
 const start=c.fdStart();assert(pending[0].options.method==='POST');pending.shift().resolve(job);await start;
 assert(n.fdRoot.innerHTML.includes('&lt;img'));assert(!n.fdRoot.innerHTML.includes('<img'));assert(timers.size===1);
 const oldDetail=c.fdDetails(0);assert(pending[0].url.includes('one%2Fphone/diagnostics/history'));
 c.fdCloseDetails();pending.shift().resolve({items:[{id:17,report:{checks:[{title:'STALE'}]}}]});await oldDetail;
 assert(!n.fdRoot.innerHTML.includes('STALE'));
 const detail=c.fdDetails(0);pending.shift().resolve({items:[{id:18,report:{checks:[{title:'OTHER PHONE REPORT'}]}}]});await detail;
 assert(!n.fdRoot.innerHTML.includes('OTHER PHONE REPORT'));assert(n.fdRoot.innerHTML.includes('не найден'));
 const errorDetail=c.fdDetails(0);pending.shift().reject(Error('<script>secret</script>'));await errorDetail;
 assert(!n.fdRoot.innerHTML.includes('<script>'));assert(n.fdRoot.innerHTML.includes('&lt;script'));
 const poll=[...timers.values()][0];timers.clear();visible=false;await poll();assert(pending.length===0);assert(timers.size===0);
 n.fdRoot=root();const reopen=c.fleetDiagnosticsOpen();pending.shift().resolve({scope,job});await reopen;
 assert(n.fdRoot.innerHTML.includes('Остановить очередь'));assert(c.S.active===null);
 const cancelling=c.fdCancel();assert(pending[0].url==='/api/diagnostics/fleet/batch/cancel');pending.shift().resolve({...job,status:'cancelled',finished:2,counts:{...job.counts,queued:0,cancelled:1}});await cancelling;
 assert(n.fdRoot.innerHTML.includes('Очередь остановлена'));assert(timers.size===0);
})().catch(error=>{console.error(error);process.exit(1)});
'''
    result=subprocess.run([require_node(),'-e',script,str(root)],text=True,capture_output=True)
    assert result.returncode==0,result.stdout+result.stderr
