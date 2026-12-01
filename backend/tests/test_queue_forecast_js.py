"""No device calls: disclosure ownership, stale replies, escaped evidence."""
from pathlib import Path
import subprocess
from _node import require_node


def test_queue_ui_stale_responses_and_escaping():
    root = Path(__file__).resolve().parents[2]
    script = r'''
const fs=require('fs'),vm=require('vm'),assert=require('assert');
const nodes={queueForecast:{open:true},queueForecastBody:{innerHTML:''},queueForecastStatus:{textContent:''},queueForecastRefresh:{disabled:false}};
const pending=[];
const c={Date,Number,Math,S:{view:'jobs'},$:id=>nodes[id],window:{},
 esc:x=>String(x??'').replace(/[&<>"']/g,ch=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[ch])),
 setHTML:(node,html)=>node.innerHTML=html,
 api:url=>new Promise((resolve,reject)=>pending.push({url,resolve,reject}))};
vm.createContext(c);vm.runInContext(fs.readFileSync(process.argv[1]+'/frontend/js/queue-forecast.js','utf8'),c);
const data={basis:'retained_clean_runs',checked_at:100,waiting:2,active:1,blocked_devices:1,eta:null,devices:[
 {name:'<img src=x onerror=alert(1)>',serial:'x',state:'held',blocked:true,waiting:2,active:1,reason:'Ждёт решения',eta:null,
 jobs:[{scenario_name:'<script>',status:'held',sample_count:2,eta:null,observed_duration:{low_seconds:10,high_seconds:30},reason:'Ждёт решения'}]}]};
(async()=>{
 const html=c.queueForecastHtml(data);assert.ok(!html.includes('<img'));assert.ok(html.includes('&lt;img'));assert.ok(html.includes('Пока нет оценки'));assert.ok(html.includes('2'));
 const visibleHtml=html.replace(/<details>[\s\S]*?<\/details>/g,'');
 assert.equal((visibleHtml.match(/Ждёт решения/g)||[]).length,1,'held state appears once per phone');
 assert.ok(!visibleHtml.includes('ждёт решения'),'matching scenario state is not repeated');
 assert.equal((visibleHtml.match(/Пока нет оценки/g)||[]).length,1,'unknown ETA appears once for the queue');
 assert.ok(!html.includes('queue-phone-estimate'),'unknown per-phone ETA is omitted');
 assert.ok(html.includes('Выборка: 2.') && html.includes('10 с–30 с'),'evidence stays available');
 const busy={...data.devices[0],state:'busy',reason:'',eta:{seconds:60,low_seconds:45,high_seconds:90},
   jobs:[{scenario_name:'active',status:'running',sample_count:3},{scenario_name:'next',status:'queued',sample_count:3}]};
 const busyHtml=c.queueForecastHtml({...data,devices:[busy]});
 const busyVisible=busyHtml.replace(/<details>[\s\S]*?<\/details>/g,'');
 assert.ok(busyVisible.includes('До завершения: около 1 мин'),'known ETA remains visible');
 assert.ok(busyVisible.includes('ожидает'),'queued job remains distinct from running job');
 assert.ok(!busyVisible.includes('выполняется'),'running state is conveyed by the busy phone');
 const distinct=c.queueForecastHtml({...data,devices:[{...data.devices[0],reason:'Нет согласованных данных о текущем запуске'}]});
 assert.ok(distinct.includes('class="queue-phone-reason">Нет согласованных данных'),'specific blocker stays visible');
 const heldOnly=c.queueForecastHtml({...data,waiting:0,active:0});
 assert.ok(heldOnly.includes('Пока нет оценки'),'held runs are still part of the queue');
 assert.ok(!heldOnly.includes('Запусков в очереди нет'),'held-only queue must not be called empty');
 const idle=n=>({name:'idle-'+n,serial:'idle-'+n,state:'idle',blocked:false,jobs:[],waiting:0,active:0});
 const unknown={...idle('unknown'),name:'unknown-phone',state:'unknown',blocked:true};
 const mixed=c.queueForecastHtml({...data,devices:[idle(1),idle(2),idle(3),unknown,...data.devices]});
 assert.equal((mixed.match(/class="queue-phone"/g)||[]).length,2,'idle phones must not consume rows');
 assert.ok(mixed.indexOf('&lt;img')<mixed.indexOf('unknown-phone'),'runs precede idle blockers');
 assert.ok(mixed.indexOf('unknown-phone')<mixed.indexOf('idle-1'),'unknown remains visible before free phones');
 assert.ok(mixed.includes('<summary>Свободны · 3</summary>'));
 assert.ok(mixed.includes('<details class="queue-forecast-method"><summary>Как рассчитано</summary>'));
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
 await fifth;assert.ok(replacement.innerHTML.includes('Не удалось'));assert.ok(!replacement.innerHTML.includes('Очередь пуста'));
})().catch(e=>{console.error(e);process.exit(1)});
'''
    result = subprocess.run([require_node(), '-e', script, str(root)], capture_output=True, text=True)
    assert result.returncode == 0, result.stdout + result.stderr
