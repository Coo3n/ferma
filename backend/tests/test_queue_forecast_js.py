"""No device calls: disclosure ownership, stale replies, escaped evidence."""
from pathlib import Path
import subprocess
from _node import require_node


def test_queue_ui_stale_responses_and_escaping():
    root = Path(__file__).resolve().parents[2]
    script = r'''
const fs=require('fs'),vm=require('vm'),assert=require('assert');
const nodes={queueForecast:{open:true,dataset:{}},queueForecastBody:{innerHTML:''},queueForecastStatus:{textContent:'',setAttribute(k,v){this[k]=v}},queueForecastRefresh:{disabled:false}};
const pending=[];
const c={t:k=>k,Date,Number,Math,S:{view:'jobs'},$:id=>nodes[id],window:{},
 esc:x=>String(x??'').replace(/[&<>"']/g,ch=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[ch])),
 setHTML:(node,html)=>node.innerHTML=html,
 api:url=>new Promise((resolve,reject)=>pending.push({url,resolve,reject}))};
vm.createContext(c);vm.runInContext(fs.readFileSync(process.argv[1]+'/frontend/js/queue-forecast.js','utf8'),c);
const data={basis:'retained_clean_runs',checked_at:100,waiting:2,active:1,blocked_devices:1,eta:null,devices:[
 {name:'<img src=x onerror=alert(1)>',serial:'x',state:'held',blocked:true,waiting:2,active:1,reason:'Ждёт решения',eta:null,
 jobs:[{scenario_name:'<script>',status:'held',sample_count:2,eta:null,observed_duration:{low_seconds:10,high_seconds:30},reason:'Ждёт решения'}]}]};
(async()=>{
 const html=c.queueForecastHtml(data);assert.ok(!html.includes('<img'));assert.ok(html.includes('&lt;img'));assert.ok(html.includes('Пока нет оценки'));assert.ok(html.includes('2'));
 const collapsed=html=>html.replace(/<details>(<summary[^>]*>[\s\S]*?<\/summary>)[\s\S]*?<\/details>/g,'$1');
 const visibleHtml=collapsed(html);
 assert.equal((visibleHtml.match(/Ждёт решения/g)||[]).length,1,'held state appears once per phone');
 assert.ok(!visibleHtml.includes('ждёт решения'),'matching scenario state is not repeated');
 assert.equal((visibleHtml.match(/Пока нет оценки/g)||[]).length,1,'unknown ETA appears once for the queue');
 assert.ok(!html.includes('queue-phone-estimate'),'unknown per-phone ETA is omitted');
 assert.ok(html.includes('Выборка: 2.') && html.includes('10 с–30 с'),'evidence stays available');
 const heldJob={...data.devices[0].jobs[0],id:'held"quoted',sample_count:0,observed_duration:null};
 const heldDetails=c.queueForecastHtml({...data,devices:[{...data.devices[0],jobs:[heldJob]}]});
 assert.ok(heldDetails.includes('data-id="queue-held&quot;quoted"'),'keepUi follows the escaped job id, not its index');
 assert.ok(heldDetails.includes('Нужна помощь') && !heldDetails.includes('Выборка: 0'));
 assert.equal((heldDetails.match(/Ждёт решения/g)||[]).length,1);
 const busy={...data.devices[0],state:'busy',reason:'',eta:{seconds:60,low_seconds:45,high_seconds:90},
   jobs:[{scenario_name:'active',status:'running',sample_count:3},{scenario_name:'next',status:'queued',sample_count:3}]};
 const busyHtml=c.queueForecastHtml({...data,devices:[busy]});
 const busyVisible=collapsed(busyHtml);
 assert.ok(busyVisible.includes('До завершения: около 1 мин'),'known ETA remains visible');
 assert.ok(busyVisible.includes('ожидает'),'queued job remains distinct from running job');
 assert.ok(!busyVisible.includes('выполняется'),'running state is conveyed by the busy phone');
 const distinct=c.queueForecastHtml({...data,devices:[{...data.devices[0],reason:'Нет согласованных данных о текущем запуске'}]});
 assert.ok(distinct.includes('class="queue-phone-reason">Нет согласованных данных'),'specific blocker stays visible');
 const heldOnly=c.queueForecastHtml({...data,waiting:0,active:0});
 assert.ok(heldOnly.includes('Пока нет оценки'),'held runs are still part of the queue');
 assert.ok(!heldOnly.includes('Запусков в очереди нет'),'held-only queue must not be called empty');
 const parkedJob={scenario_name:'Paused scenario',status:'parked',sample_count:3,eta:null,reason:'Серия на паузе; запуск ещё не начинался'};
 const parkedPhone={name:'Paused phone',serial:'p',state:'parked',blocked:false,parked:1,waiting:0,active:0,eta:null,jobs:[parkedJob]};
 const parkedHtml=c.queueForecastHtml({...data,waiting:0,active:0,parked:1,blocked_devices:0,devices:[parkedPhone]});
 assert.ok(parkedHtml.includes('На паузе'));
 assert.ok(parkedHtml.includes('не начинались') && !parkedHtml.includes('время части запусков неизвестно'));
 assert.ok(!parkedHtml.includes('До завершения') && !parkedHtml.includes('состояние неизвестно'));
 const mixedPaused=c.queueForecastHtml({...data,parked:1,eta:{seconds:60,low_seconds:45,high_seconds:90},devices:[busy,parkedPhone]});
 assert.ok(mixedPaused.includes('Без заданий на паузе: около 1 мин'));
 assert.ok(!mixedPaused.includes('До завершения очереди:'),'global ETA must not imply paused work will finish');
 const idle=n=>({name:'idle-'+n,serial:'idle-'+n,state:'idle',blocked:false,jobs:[],waiting:0,active:0});
 const unknown={...idle('unknown'),name:'unknown-phone',state:'unknown',blocked:true};
 const mixed=c.queueForecastHtml({...data,devices:[idle(1),idle(2),idle(3),unknown,...data.devices]});
 assert.equal((mixed.match(/class="queue-phone"/g)||[]).length,2,'idle phones must not consume rows');
 assert.ok(mixed.indexOf('&lt;img')<mixed.indexOf('unknown-phone'),'runs precede idle blockers');
 assert.ok(mixed.indexOf('unknown-phone')<mixed.indexOf('idle-1'),'unknown remains visible before free phones');
 assert.ok(mixed.includes('queue.free_phones</span><strong>3</strong>'));
 assert.ok(mixed.includes('queue-disclosure-chevron'));
 const idleOnly=c.queueForecastHtml({...data,waiting:0,active:0,blocked_devices:0,devices:[idle(1)]});
 assert.ok(!idleOnly.includes('queue-forecast-method'),'no calculation disclosure without observations or ETA');
 const noHistory=c.queueForecastHtml({...data,devices:[{...busy,eta:null,jobs:[{scenario_name:'new',status:'running',sample_count:0}]}]});
 assert.ok(!noHistory.includes('queue-forecast-method'),'unknown duration cannot invent a calculation');
 assert.ok(mixed.includes('<details class="queue-forecast-method">'),'recorded duration keeps calculation available');
 let prevented=0,focused=0;
 nodes.queueForecast.querySelector=()=>({focus:()=>focused++});
 nodes.queueForecast.contains=target=>target==='inside';
 const escape={type:'keydown',key:'Escape',preventDefault:()=>prevented++};
 c.S.view='device';c.queueForecastDismiss(escape);
 assert.equal(prevented,0,'hidden queue must not intercept device navigation');
 assert.equal(focused,0);assert.equal(nodes.queueForecast.open,true);
 c.S.view='jobs';c.queueForecastDismiss({type:'pointerdown',target:'inside'});
 assert.equal(nodes.queueForecast.open,true);
 c.queueForecastDismiss(escape);assert.equal(prevented,1);assert.equal(focused,1);
 assert.equal(nodes.queueForecast.open,false);
 nodes.queueForecast.open=true;c.queueForecastDismiss({type:'pointerdown',target:'outside'});
 assert.equal(nodes.queueForecast.open,false);nodes.queueForecast.open=true;
 const first=c.queueForecastRefresh(true);assert.equal(pending[0].url,'/api/queue-forecast');
 nodes.queueForecast.open=false;c.queueForecastToggle(nodes.queueForecast);
 nodes.queueForecast.open=true;const second=c.queueForecastRefresh(true);
 pending[1].resolve(data);await second;const latest=nodes.queueForecastBody.innerHTML;
 pending[0].resolve({...data,devices:[]});await first;assert.equal(nodes.queueForecastBody.innerHTML,latest);
 const third=c.queueForecastRefresh(true);const replacement={innerHTML:'replacement'};nodes.queueForecastBody=replacement;
 pending[2].reject(Error('late failure'));await third;assert.equal(replacement.innerHTML,'replacement');
 const fourth=c.queueForecastRefresh(true);c.S.view='fleet';pending[3].resolve(data);await fourth;assert.equal(replacement.innerHTML,'replacement');
 c.S.view='jobs';const fifth=c.queueForecastRefresh(true);pending[4].reject(Error('network'));
 await fifth;assert.equal(replacement.innerHTML,'');assert.equal(nodes.queueForecast.dataset.state,'error');assert.equal(nodes.queueForecastStatus.textContent,'queue.load_error');assert.equal(nodes.queueForecastStatus.role,'alert');assert.equal(nodes.queueForecastRefresh.disabled,false);
})().catch(e=>{console.error(e);process.exit(1)});
'''
    result = subprocess.run([require_node(), '-e', script, str(root)], capture_output=True, text=True)
    assert result.returncode == 0, result.stdout + result.stderr


def test_parked_job_labels_filters_and_batch_counts_are_distinct():
    root = Path(__file__).resolve().parents[2]
    script = r'''
const fs=require('fs'),vm=require('vm'),assert=require('assert');
const nodes={jobBatch:{innerHTML:'',insertAdjacentHTML:(where,html)=>{nodes.filters=html;}}};
const c={console,Set,Map,Date,window:{addEventListener:()=>{}},
 document:{readyState:'loading',addEventListener:()=>{},getElementById:id=>nodes[id]},
 t:(key,p)=>key+JSON.stringify(p||{}),declOfNum:(n,words)=>words[0]};
vm.createContext(c);
for(const name of ['core','jobs'])vm.runInContext(fs.readFileSync(process.argv[1]+'/frontend/js/'+name+'.js','utf8'),c);
assert.equal(c.jobStatusWord('parked'),'на паузе');
assert.equal(c.jobStatusWord('queued'),'в очереди');
assert.equal(c.isActive('parked'),true);assert.equal(c.isActive('passed'),false);
c.jobFiltersEnsure();assert.ok(nodes.filters.includes('value="parked">на паузе</option>'));
const jobs=[{id:'p',serial:'a',status:'parked',batch:'batch',scenario_name:'Scenario'},
 {id:'q',serial:'a',status:'queued',batch:'batch',scenario_name:'Scenario'}];
const group=c.runGroupHtml({batch:'batch',jobs});
assert.ok(/<\/button><a class="rg-report"/.test(group),'report link is a sibling of the group toggle');
assert.ok(group.includes('/api/batches/batch/report.html'),'report destination is preserved');
assert.equal((group.match(/class="rg-report"/g)||[]).length,1);
assert.ok(group.includes('1 на паузе') && group.includes('jobs.queued_count{&quot;n&quot;:1}'));
const paused=c.runGroupHtml({batch:'paused',jobs:[jobs[0],{...jobs[0],id:'p2'}]});
assert.ok(paused.includes('rg-parked') && !paused.includes('rg-running'));
assert.ok(!c.jobCardAction(jobs[0]).includes('deleteJob'),'parked accepted work cannot be deleted as completed');
let liveReads=0;
nodes.jobLive={innerHTML:'',querySelector:()=>({})};
c.thumbArm=c.window.thumbArm=()=>liveReads++;
c.syncJobLive(jobs[0]);
assert.equal(liveReads,0,'parked work must not start live phone polling');
assert.equal(nodes.jobLive.innerHTML,'');
vm.runInContext("S.jobs="+JSON.stringify(jobs)+";S.runBatch='batch';",c);
c.rerunFailedButton=()=>'';
c.renderBatchBar(jobs);
assert.ok(nodes.jobBatch.innerHTML.includes('<b>1</b> на паузе'));
assert.ok(nodes.jobBatch.innerHTML.includes('<b>1</b> в работе') && !nodes.jobBatch.innerHTML.includes('<b>2</b> в работе'));
'''
    result = subprocess.run([require_node(), '-e', script, str(root)], capture_output=True, text=True)
    assert result.returncode == 0, result.stdout + result.stderr
