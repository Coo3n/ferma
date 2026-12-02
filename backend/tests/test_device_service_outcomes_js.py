"""Owned-service decisions in device history are a compact, factual workflow."""
import subprocess
from pathlib import Path
from _node import require_node


def test_service_outcomes_history_import_and_stale_device_guard():
    source = Path(__file__).resolve().parents[2] / 'frontend/js/device-diagnostics.js'
    script = r'''
const assert=require('assert'),vm=require('vm'),fs=require('fs');
const nodes={ddRoot:{innerHTML:'',querySelector:()=>null},modal:{classList:{contains:()=>true}}};
const pending=[];
const ctx={S:{active:'one'},$:id=>nodes[id],esc:v=>String(v??'').replace(/</g,'&lt;'),
 devCapabilityTime:v=>v,ddIcon:()=>'',api:(url,opts)=>new Promise((resolve,reject)=>pending.push({url,opts,resolve,reject}))};
vm.createContext(ctx);vm.runInContext(fs.readFileSync(process.argv[1],'utf8'),ctx);
vm.runInContext("DD_VIEW={serial:'one',name:'Phone',root:$('ddRoot'),tab:'history',report:null,items:[],busy:false,loading:false,error:'',sequence:0,outcomeReport:null,outcomeLoading:false,outcomeError:'',outcomeSequence:0}",ctx);
ctx.ddViewRender=()=>{};
(async()=>{
 const view=vm.runInContext('DD_VIEW',ctx);
 let html=ctx.ddOutcomeHtml(view);
 assert(html.includes('Исходы вашего сервиса') && html.includes('Записать исход') && html.includes('Ферма не проверяет его подлинность'));
 assert(html.includes('datetime-local') && !html.includes('job_id'));
 let loading=ctx.ddOutcomeLoad(view);
 assert(pending[0].url.endsWith('/one/diagnostics/service-outcomes'));
 pending.shift().resolve({coverage:{outcomes:1,matched:1},facts:[{id:'a',outcome:'deny',decided_at:'2026-12-01T10:00:00+00:00',match_status:'fresh_prior_snapshot',diagnostic:{checked_at:'2026-12-01T09:50:00+00:00',age_seconds:600,summary:{measured:5,attention:2,unknown:1}}}]});
 await loading;html=ctx.ddOutcomeHtml(view);
 assert(html.includes('Указано: Отклонён') && html.includes('2 замечания') && html.includes('1 без данных'));
 assert(html.includes('Причина решения не установлена'));
 view.outcomeReport={facts:[{id:'x',outcome:'challenge',decided_at:'<img>',match_status:'no_fresh_prior_snapshot',diagnostic:null}]};
 html=ctx.ddOutcomeHtml(view);assert(!html.includes('<img>') && html.includes('Нет замера до решения'));
 const form={elements:{outcome:{value:'allow'},decided_at:{value:'2026-12-01T12:30'}},reportValidity:()=>true};
 let saving=ctx.ddOutcomeSave({preventDefault(){},currentTarget:form});
 const posted=JSON.parse(pending[0].opts.body);
 assert(pending[0].opts.method==='POST' && posted.events[0].outcome==='allow');
 assert(posted.events[0].decided_at.endsWith('Z'));
 pending.shift().resolve({inserted:1});
 await new Promise(setImmediate);
 assert(pending[0].url.endsWith('/one/diagnostics/service-outcomes'));
 ctx.S.active='two';pending.shift().resolve({facts:[],coverage:{outcomes:0,matched:0}});await saving;
 assert(view.outcomeReport.facts[0].outcome==='challenge','late result from old device is discarded');
 ctx.S.active='one';saving=ctx.ddOutcomeSave({preventDefault(){},currentTarget:{elements:{outcome:{value:'deny'},decided_at:{value:'2026-12-01T11:15'}},reportValidity:()=>true}});
 pending.shift().reject(Error('Save failed'));await saving;
 html=ctx.ddOutcomeHtml(view);assert(html.includes('Save failed')&&html.includes('value="deny" selected')&&html.includes('value="2026-12-01T11:15"'),'failed save keeps the input');
 loading=ctx.ddOutcomeLoad(view);pending.shift().reject(Error('<unsafe>'));await loading;
 html=ctx.ddOutcomeHtml(view);assert(html.includes('&lt;unsafe>')&&!html.includes('<unsafe>'));
})().catch(error=>{console.error(error);process.exitCode=1});
'''
    result = subprocess.run([require_node(), '-e', script, str(source)], capture_output=True, text=True)
    assert result.returncode == 0, result.stdout + result.stderr
