"""History UI: unknown is not absence, errors not empty, stale results are ignored."""
import subprocess
from pathlib import Path
from _node import require_node


def test_diagnostic_history_and_signal_evidence():
    root = Path(__file__).resolve().parents[2]
    script = r'''
const fs=require('fs'),vm=require('vm'),assert=require('assert');
const node=()=>({textContent:'',innerHTML:'',hidden:true,classList:{toggle(){},contains:()=>true}});
const nodes={devOut:node(),devOutput:node(),devCapabilityReport:node(),devDiagnosticStatus:node(),modal:node()};
const pending=[];
const downloads=[],blobs=[],revoked=[];
const c={$:id=>nodes[id],S:{active:'phone/a'},encodeURIComponent,
Blob,URL:{createObjectURL:blob=>{blobs.push(blob);return 'blob:report'},revokeObjectURL:url=>revoked.push(url)},
document:{body:{appendChild(){}},createElement:()=>({click(){downloads.push(this.download)},remove(){}})},setTimeout:fn=>fn(),
esc:x=>String(x??'').replace(/[&<>"']/g,ch=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[ch])),
api:url=>new Promise((resolve,reject)=>pending.push({url,resolve,reject}))};
vm.createContext(c);vm.runInContext(fs.readFileSync(process.argv[1]+'/frontend/js/device-tools.js','utf8'),c);
const changes=[{signal_id:'os.security_patch',before:'2026-10-05',after:null,before_status:'measured',after_status:'unknown'}];
const report={checked_at:'2026-11-30T10:00:00Z',status:'partial',os:{release:'14'},signals:[
 {id:'os.security_patch',value:null,status:'unknown',method:'getprop ro.build.version.security_patch',confidence:'none',reason:'unavailable_or_invalid',action:'Проверьте обновление'},
 {id:'server_acceptance',value:null,status:'unknown',method:'not_checked',confidence:'none',reason:'requires_app_integration',action:'Ответ тестовой среды'},
 {id:'su_present',value:false,status:'measured',method:'command -v su',confidence:'high',reason:'observed_in_adb_shell',action:'<script>alert(1)</script>'}
],history:{saved:true,report_id:2,previous_report_id:1,changes}};
(async()=>{
 assert.equal(typeof c.devCapabilityHistoryHtml,'function','history renderer missing');
 const html=c.devCapabilitiesHtml(report);
 for(const text of ['Сохранён','getprop ro.build.version.security_patch','Высокая','Неизвестно','Проверьте обновление','Нет','&lt;script&gt;','2026-10-05','Потеря наблюдения']) assert.ok(html.includes(text),text);
 assert.ok(!html.includes('<script>'));
 assert.ok(c.devCapabilitiesHtml({...report,history:{saved:false}}).includes('Не сохранён'));
 const exported=c.devCapabilityExport({...report,serial:'private-phone',api_key:'secret',backend:{token:'secret'}});
 assert.ok(!JSON.stringify(exported).includes('secret'));
 assert.ok(!JSON.stringify(exported).includes('private-phone'));
 assert.equal(exported.signals[0].status,'unknown');
 assert.equal(exported.signals[0].value,null);
 assert.equal(exported.signals[0].method,'getprop ro.build.version.security_patch');
 const items=[{id:3,checked_at:report.checked_at,status:'error',report:null,error_code:'offline'},
 {id:2,checked_at:report.checked_at,status:'partial',report,previous_report_id:1,changes}];
 const history=c.devCapabilityHistoryHtml(items);
 assert.ok(history.includes('Телефон был не в сети'));
 assert.ok(history.includes('Снимки прошлого'));
 assert.ok(history.includes('2026-10-05'));
 assert.ok(c.devCapabilityHistoryHtml([]).includes('Сохранённых отчётов пока нет'));
 let request=c.showCapabilityHistory();assert.equal(pending[0].url,'/api/devices/phone%2Fa/capabilities/history?limit=20');
 c.clearDevOut();pending[0].resolve({items});await request;
 assert.equal(nodes.devCapabilityReport.innerHTML,'');
 request=c.showCapabilityHistory();nodes.devOut=node();pending[1].resolve({items});await request;
 assert.equal(nodes.devCapabilityReport.innerHTML,'');
 request=c.showCapabilityHistory();c.S.active='phone-b';pending[2].resolve({items});await request;
 assert.equal(nodes.devCapabilityReport.innerHTML,'');
 request=c.showCapabilityHistory();pending[3].resolve({items});await request;
 assert.equal(nodes.devCapabilityReport.hidden,false);assert.equal(nodes.devOutput.hidden,false);
 c.devCapabilityDownload(0);assert.equal(downloads.length,0,'failed attempts have no report');
 c.devCapabilityDownload(1);assert.equal(downloads[0],'android-diagnostic-report.json');
 assert.equal(JSON.parse(await blobs[0].text()).signals[0].status,'unknown');
 assert.deepEqual(revoked,['blob:report']);
 c.S.active='different-phone';c.devCapabilityDownload(1);assert.equal(downloads.length,1,'old phone download');
 c.S.active='phone-b';c.clearDevOut();c.devCapabilityDownload(1);assert.equal(downloads.length,1,'cleared report download');
 request=c.showCapabilityHistory();pending[4].reject(new Error('Хранилище недоступно'));await request;
 assert.equal(nodes.devCapabilityReport.hidden,true);assert.ok(nodes.devDiagnosticStatus.textContent.includes('Хранилище недоступно'));
 assert.ok(!nodes.devDiagnosticStatus.textContent.includes('пока нет'));
})().catch(e=>{console.error(e);process.exit(1)});
'''
    result = subprocess.run([require_node(), '-e', script, str(root)], capture_output=True, text=True)
    assert result.returncode == 0, result.stdout + result.stderr
