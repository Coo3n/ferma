import subprocess
from pathlib import Path
from _node import require_node


def test_verification_ui_keeps_device_ownership_and_escapes_results():
    root = Path(__file__).resolve().parents[2]
    script = r'''
const fs=require('fs'),vm=require('vm'),assert=require('assert');
const n={devCapabilityReport:{},ddRoot:{innerHTML:'',querySelector:()=>({focus(){}})},modal:{classList:{contains:()=>true}}};
const pending=[];
const c={S:{active:'one'},$:id=>n[id],esc:s=>String(s??'').replace(/[<>&"]/g,x=>({'<':'&lt;','>':'&gt;','&':'&amp;','"':'&quot;'}[x])),devCapabilityTime:s=>s,api:(url,options)=>new Promise((resolve,reject)=>pending.push({url,options,resolve,reject}))};
c.t=k=>JSON.parse(fs.readFileSync(process.argv[1]+'/frontend/strings/ru.json','utf8'))[k]||k;vm.createContext(c);
for(const f of ['device-diagnostics','device-verification'])vm.runInContext(fs.readFileSync(process.argv[1]+'/frontend/js/'+f+'.js','utf8'),c);
vm.runInContext("DD_VIEW={serial:'one',name:'Test',root:$('ddRoot'),tab:'session',report:null,items:[],busy:false,loading:false,error:'',sequence:0}",c);
const view=vm.runInContext('DD_VIEW',c);
(async()=>{
 let work=c.ddVerificationAction('load');c.S.active='two';pending.shift().resolve({session:{id:'stale'}});await work;assert(!view.verification);
 c.S.active='one';view.busy=false;work=c.ddVerificationAction('start');assert(pending[0].options.method==='POST');
 pending.shift().reject(Error('<img onerror=alert(1)>'));await work;assert(!n.ddRoot.innerHTML.includes('<img'));assert(n.ddRoot.innerHTML.includes('&lt;img'));
 work=c.ddVerificationAction('load');pending.shift().resolve({session:{id:'a/b',state:'pending',issued_at:1,expires_at:Math.floor(Date.now()/1000)+60}});await work;
 work=c.ddVerificationAction('finish');assert(pending[0].url.endsWith('/a%2Fb/finish'));
 n.ddRoot={innerHTML:'another view'};pending.shift().resolve({session:{id:'late'}});await work;assert(n.ddRoot.innerHTML==='another view');
 const result=c.ddVerificationResult({decision:'insufficient_evidence',coverage:{completed_layers:0,total_layers:6},layers:[{id:'play',title:'<script>bad</script>',status:'setup_required',reason:'<img>',checks:[]}],limitations:['<svg>']});
 assert(!result.includes('<script>')&&!result.includes('<img>')&&!result.includes('<svg>'));
 assert(result.includes('Участие человека не установлено')&&result.includes('Нужна настройка'));
 const stale=c.ddVerificationResult({requires_recheck:true,decision:'no_obvious_anomalies',authenticated_telemetry:true,coverage:{completed_layers:6,total_layers:6},layers:[{id:'keystore',title:'Ключ',status:'verified',checks:[]}],limitations:[]});
 assert(stale.includes('Нужно повторить проверку'));assert(!stale.includes('Подпись отчёта и аппаратное доверие подтверждены.'));assert(!stale.includes('6 из 6'));assert(stale.includes('Архив'));
})().catch(e=>{console.error(e);process.exit(1)});
'''
    result = subprocess.run([require_node(), '-e', script, str(root)], text=True, capture_output=True)
    assert result.returncode == 0, result.stdout + result.stderr
