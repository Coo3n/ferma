"""Owned-service decisions in device history are a compact, factual workflow."""
import subprocess
from pathlib import Path
from _node import require_node


def test_service_outcomes_history_import_and_stale_device_guard():
    source = Path(__file__).resolve().parents[2] / 'frontend/js/device-diagnostics.js'
    script = r'''
const assert=require('assert'),vm=require('vm'),fs=require('fs');
const nodes={ddRoot:{innerHTML:'',querySelector:()=>null,contains:()=>true},modal:{classList:{contains:()=>true}}};
const pending=[];
const ctx={S:{active:'one'},$:id=>nodes[id],esc:v=>String(v??'').replace(/</g,'&lt;'),
 devCapabilityTime:v=>v,ddIcon:()=>'',api:(url,opts)=>new Promise((resolve,reject)=>pending.push({url,opts,resolve,reject}))};
ctx.t=k=>JSON.parse(fs.readFileSync(require('path').join(require('path').dirname(process.argv[1]),'../strings/ru.json'),'utf8'))[k]||k;vm.createContext(ctx);vm.runInContext(fs.readFileSync(process.argv[1],'utf8'),ctx);
vm.runInContext("DD_VIEW={serial:'one',name:'Phone',root:$('ddRoot'),tab:'history',report:null,items:[],busy:false,loading:false,error:'',sequence:0,outcomeReport:null,outcomeLoading:false,outcomeError:'',outcomeSequence:0}",ctx);
ctx.ddViewRender=()=>{};
(async()=>{
 const view=vm.runInContext('DD_VIEW',ctx);
 let html=ctx.ddOutcomeHtml(view);
 assert(html.includes('id="ddOutcomeEditor" hidden'),'form starts collapsed');
 ctx.ddOutcomeToggle();assert(view.outcomeFormOpen,'add result opens editor');
 view.outcomeDraft={outcome:'deny',decided_at:'2026-12-01T10:30',job_id:''};
 ctx.ddOutcomeToggle();assert(!view.outcomeFormOpen);ctx.ddOutcomeToggle();
 assert(view.outcomeDraft.outcome==='deny'&&view.outcomeDraft.decided_at==='2026-12-01T10:30','collapse preserves the draft');
 assert(!ctx.ddOutcomeHtml(view).includes('id="ddOutcomeEditor" hidden'));
 assert(html.includes('Результаты сервиса · вручную') && html.includes('Записать исход') && html.includes('Ферма не проверяет его подлинность'));
 assert(html.includes('datetime-local') && html.includes('Запуск (необязательно)') && html.includes('Без привязки'));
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
 assert(!view.outcomeFormOpen,'successful save closes editor');
 assert(pending[0].url.endsWith('/one/diagnostics/service-outcomes'));
 ctx.S.active='two';pending.shift().resolve({facts:[],coverage:{outcomes:0,matched:0}});await saving;
 assert(view.outcomeReport.facts[0].outcome==='challenge','late result from old device is discarded');
 ctx.S.active='one';saving=ctx.ddOutcomeSave({preventDefault(){},currentTarget:{elements:{outcome:{value:'deny'},decided_at:{value:'2026-12-01T11:15'}},reportValidity:()=>true}});
 pending.shift().reject(Error('Save failed'));await saving;
 assert(view.outcomeFormOpen,'failed save keeps editor open');
 html=ctx.ddOutcomeHtml(view);assert(html.includes('Save failed')&&html.includes('value="deny" selected')&&html.includes('value="2026-12-01T11:15"'),'failed save keeps the input');
 loading=ctx.ddOutcomeLoad(view);pending.shift().reject(Error('<unsafe>'));await loading;
 html=ctx.ddOutcomeHtml(view);assert(html.includes('&lt;unsafe>')&&!html.includes('<unsafe>'));
})().catch(error=>{console.error(error);process.exitCode=1});
'''
    result = subprocess.run([require_node(), '-e', script, str(source)], capture_output=True, text=True)
    assert result.returncode == 0, result.stdout + result.stderr


def test_optional_job_selection_is_explicit_scoped_and_preserves_input():
    source = Path(__file__).resolve().parents[2] / 'frontend/js/device-diagnostics.js'
    script = r'''
const assert=require('assert'),vm=require('vm'),fs=require('fs');
const root={innerHTML:'',contains:()=>true},nodes={ddRoot:root,modal:{classList:{contains:()=>true}}};
const pending=[];
const ctx={S:{active:'one'},$:id=>nodes[id],esc:v=>String(v??'').replace(/</g,'&lt;'),devCapabilityTime:v=>v,
 api:(url,opts)=>new Promise((resolve,reject)=>pending.push({url,opts,resolve,reject}))};
ctx.t=k=>JSON.parse(fs.readFileSync(require('path').join(require('path').dirname(process.argv[1]),'../strings/ru.json'),'utf8'))[k]||k;vm.createContext(ctx);vm.runInContext(fs.readFileSync(process.argv[1],'utf8'),ctx);
vm.runInContext("DD_VIEW={serial:'one',root:$('ddRoot'),tab:'history',outcomeSequence:0,outcomeDraft:{outcome:'allow',decided_at:'2026-12-01T10:00',job_id:''}}",ctx);
ctx.ddViewRender=()=>{};
const form={elements:{outcome:{value:'deny'},decided_at:{value:'2026-12-01T12:30'},job_id:{value:''}},reportValidity:()=>true};
root.contains=node=>node===form;
const job=(id,serial='one',status='passed')=>({id,serial,status,finished_at:1796119202,scenario_name:'Demo'});
(async()=>{
 const view=vm.runInContext('DD_VIEW',ctx);
 let loading=ctx.ddOutcomeJobsLoad(view);
 assert(pending[0].url==='/api/jobs?serial=one&limit=20'&&!pending[0].opts);
 ctx.ddOutcomeDraftInput(form); // User types while the GET is outstanding.
 pending.shift().resolve([job('job-A'),job('job-B'),job('other-phone','two'),job('still-running','one','running')]);
 await loading;
 assert(view.outcomeDraft.outcome==='deny'&&view.outcomeDraft.decided_at==='2026-12-01T12:30');
 assert(view.outcomeDraft.job_id==='','no latest/first automatic selection');
 let html=ctx.ddOutcomeHtml(view);
 assert(html.includes('Без привязки')&&html.includes('job-A')&&html.includes('job-B'));
 assert(html.includes('· #job-A')&&html.includes('· #job-B'),'identical labels need distinct IDs');
 assert(!html.includes('other-phone')&&!html.includes('still-running'));
 assert(pending.length===0,'GET completion never posts');
 form.elements.job_id.value='job-B';ctx.ddOutcomeDraftInput(form);
 assert(view.outcomeDraft.job_id==='job-B');
 html=ctx.ddOutcomeHtml(view);assert(html.includes('value="job-B" selected'));
 let saving=ctx.ddOutcomeSave({preventDefault(){},currentTarget:form});
 assert(pending[0].opts.method==='POST');
 let posted=JSON.parse(pending[0].opts.body);assert(posted.events[0].job_id==='job-B'&&posted.events[0].outcome==='deny');
 pending.shift().reject(Error('Save failed'));await saving;
 assert(view.outcomeDraft.job_id==='job-B'&&view.outcomeDraft.decided_at==='2026-12-01T12:30');
 // Loading failure is unknown, not an empty list or permission to submit a cached ID.
 loading=ctx.ddOutcomeJobsLoad(view);pending.shift().reject(Error('Jobs unavailable'));await loading;
 html=ctx.ddOutcomeHtml(view);assert(html.includes('Jobs unavailable')&&!html.includes('Завершённых запусков пока нет'));
 assert(view.outcomeDraft.job_id==='job-B');
 let rejected=ctx.ddOutcomeSave({preventDefault(){},currentTarget:form});assert(pending.length===0);await rejected;
 loading=ctx.ddOutcomeJobsLoad(view);pending.shift().resolve([job('job-A'),job('job-B')]);await loading;
 form.elements.job_id.value='other-phone';rejected=ctx.ddOutcomeSave({preventDefault(){},currentTarget:form});assert(pending.length===0);await rejected;
 // Explicitly choosing no binding retains the legacy payload.
 form.elements.job_id.value='';saving=ctx.ddOutcomeSave({preventDefault(){},currentTarget:form});
 posted=JSON.parse(pending[0].opts.body);assert(!Object.hasOwn(posted.events[0],'job_id'));
 pending.shift().resolve({inserted:1});await new Promise(setImmediate);
 pending.shift().resolve({facts:[]});await saving;
 // A newer refresh wins; an older GET cannot restore a previous option set.
 let older=ctx.ddOutcomeJobsLoad(view),newer=ctx.ddOutcomeJobsLoad(view);
 pending.splice(1,1)[0].resolve([job('newer')]);await newer;
 pending.shift().resolve([job('older')]);await older;
 assert(view.outcomeJobs.length===1&&view.outcomeJobs[0].id==='newer');
 assert(!ctx.ddOutcomeHtml(view).includes('#newer'),'unique labels need no ID noise');
 // A detached old form cannot write its outcome into a new phone's view.
 ctx.nextView={...view,serial:'two',outcomeDraft:{outcome:'allow',decided_at:'2026-12-01T10:00',job_id:''}};
 vm.runInContext('DD_VIEW=nextView',ctx);ctx.S.active='two';root.contains=()=>false;
 const staleSaving=ctx.ddOutcomeSave({preventDefault(){},currentTarget:form});
 assert(pending.length===0,'stale form must never POST');
 await staleSaving;
 assert(ctx.nextView.outcomeDraft.outcome==='allow','stale form must not alter new phone draft');
 ctx.previousView=view;vm.runInContext('DD_VIEW=previousView',ctx);ctx.S.active='one';root.contains=node=>node===form;
 // History fetches can fill their cache after navigation, but must not repaint another tab.
 let paints=0;ctx.ddViewRender=()=>{paints++;};
 let outcomesRead=ctx.ddOutcomeLoad(view),jobsRead=ctx.ddOutcomeJobsLoad(view);
 const beforeCompletion=paints;view.tab='session';
 pending.shift().resolve({facts:[]});await outcomesRead;
 pending.shift().resolve([]);await jobsRead;
 assert(paints===beforeCompletion,'late history reads must not replace the session DOM');
 view.tab='history';
 // Saving from history and then navigating also leaves the new tab DOM alone.
 saving=ctx.ddOutcomeSave({preventDefault(){},currentTarget:form});
 const beforeSaveReply=paints;view.tab='session';
 pending.shift().resolve({inserted:1});await new Promise(setImmediate);
 pending.shift().resolve({facts:[]});await saving;
 assert(paints===beforeSaveReply,'late save and its refresh must not replace the session DOM');
 view.tab='history';
 // Late GET for a closed/replaced device view cannot populate current options.
 loading=ctx.ddOutcomeJobsLoad(view);ctx.S.active='two';pending.shift().resolve([job('late')]);await loading;
 assert(!view.outcomeJobs.some(j=>j.id==='late'));
 ctx.S.active='one';loading=ctx.ddOutcomeJobsLoad(view);
 vm.runInContext("DD_VIEW={serial:'one',root:$('ddRoot')}",ctx);
 pending.shift().resolve([job('reopened-late')]);await loading;
 assert(!view.outcomeJobs.some(j=>j.id==='reopened-late'));
})().then(()=>console.log('OPTIONAL_DONE')).catch(error=>{console.error(error);process.exitCode=1});
'''
    result = subprocess.run([require_node(), '-e', script, str(source)], capture_output=True, text=True)
    assert result.returncode == 0 and 'OPTIONAL_DONE' in result.stdout, result.stdout + result.stderr


def test_exact_outcome_rows_show_own_versions_and_explicit_unknowns():
    source = Path(__file__).resolve().parents[2] / 'frontend/js/device-diagnostics.js'
    script = r'''
const assert=require('assert'),vm=require('vm'),fs=require('fs');
const ctx={esc:v=>String(v??'').replace(/</g,'&lt;'),devCapabilityTime:v=>v,
 api:()=>{throw Error('render must not dispatch')}};
ctx.t=k=>JSON.parse(fs.readFileSync(require('path').join(require('path').dirname(process.argv[1]),'../strings/ru.json'),'utf8'))[k]||k;vm.createContext(ctx);vm.runInContext(fs.readFileSync(process.argv[1],'utf8'),ctx);
function fact(outcome,version,bundle){return {outcome,decided_at:'2026-12-01T10:00:10Z',source:'imported_claim',
 run_binding:{state:'matched',evidence:{bundle_revision:bundle.repeat(64),environment:{state:'observed',
 apps:[{package:'com.example.demo',version_code:version,android:'15',language:'en-US'}]}}}}}
const view={outcomeDraft:{outcome:'allow',decided_at:''},outcomeReport:{facts:[fact('allow','41','a'),fact('deny','42','b')]}};
let html=ctx.ddOutcomeHtml(view),rows=html.match(/<li class="dd-outcome-row">[\s\S]*?<\/li>/g);
assert(rows[0].includes('41')&&rows[0].includes('aaaaaaaaaaaa')&&!rows[0].includes('42'));
assert(rows[1].includes('42')&&rows[1].includes('bbbbbbbbbbbb')&&!rows[1].includes('41'));
assert(html.includes('Указанный запуск найден')&&html.includes('Причина решения не установлена'));
for(const [state,text] of [['not_retained','не найден в сохранённой истории'],['unavailable','История запусков недоступна'],
 ['device_mismatch','другому телефону'],['ambiguous','однозначно'],['conflicting','противоречивы'],
 ['unversioned','Запуск найден, версия не сохранена']]){
 view.outcomeReport={facts:[{outcome:'deny',run_binding:{state,evidence:null}}]};
 html=ctx.ddOutcomeHtml(view);assert(html.includes(text),state);assert(!html.includes('Указанный запуск найден'));
}
const unknown=fact('deny','42','b');unknown.run_binding.evidence.environment={state:'unknown',apps:[]};
view.outcomeReport={facts:[unknown]};html=ctx.ddOutcomeHtml(view);
assert(html.includes('Среда этого запуска не подтверждена')&&!html.includes('com.example'));
const hostile=fact('deny','<img src=x>','c');hostile.run_binding.evidence.environment.apps[0].package='<svg>';
view.outcomeReport={facts:[hostile]};html=ctx.ddOutcomeHtml(view);
assert(!html.includes('<img src=x>')&&!html.includes('<svg>')&&html.includes('&lt;svg>'));
view.outcomeReport={facts:[{outcome:'allow',run_binding:{state:'not_provided',evidence:null}}]};
assert(!ctx.ddOutcomeHtml(view).includes('Указанный запуск найден'));
view.outcomeReport={facts:[]};view.outcomeError='History unavailable';
html=ctx.ddOutcomeHtml(view);assert(html.includes('History unavailable')&&!html.includes('Решений пока нет.'));
'''
    result = subprocess.run([require_node(), '-e', script, str(source)], capture_output=True, text=True)
    assert result.returncode == 0, result.stdout + result.stderr
