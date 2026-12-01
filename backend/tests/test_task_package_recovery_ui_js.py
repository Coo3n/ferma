"""Saved versions remain explicit launches; uncertain attempts are never offered as retries."""
from pathlib import Path
import subprocess
from _node import require_node


def test_saved_package_continuation_and_unavailable_states():
    source = Path(__file__).resolve().parents[2] / 'frontend/js/task-package.js'
    script = r'''
const fs=require('fs'),vm=require('vm'),assert=require('assert');
const nodes={tpRoot:{},mTitle:{},mBody:{},mActs:{},modal:{classList:{contains:()=>true}}};
const requests=[],storage=new Map();let seq=0,focused=false;
const pkg={package_id:'a'.repeat(32),manifest_revision:'rev',scenario:'demo',rollout_mode:'waves',wave_size:5,
 snapshot_state:'restorable',snapshot_available:true,can_start:true,can_retry:false,trial_status:'clean',
 next_wave_index:1,next_wave_count:1,next_wave_row_ids:['2'],trial_row_id:'1',rows:[
 {row_id:'1',line:2,serial:'TRIAL',status:'passed',attempts:[{clean_trial:true}]},
 {row_id:'2',line:3,serial:'NEXT',status:'pending',attempts:[]}]};
const c={window:{},console,S:{scenarios:[{key:'demo',name:'Demo',params:{}}],devices:[]},$:id=>nodes[id],
 esc:s=>String(s).replaceAll('&','&amp;').replaceAll('<','&lt;').replaceAll('"','&quot;'),modalSheet(){},openModal(){},
 crypto:{randomUUID:()=>String(++seq)},sessionStorage:{getItem:k=>storage.get(k)||null,setItem:(k,v)=>storage.set(k,v),removeItem:k=>storage.delete(k)},
 post:async(url,data)=>{requests.push({url,data});return url==='/api/devices/readiness'?{devices:{NEXT:{status:'measured',checked_at:new Date().toISOString(),report:{}}}}:{package_id:pkg.package_id}},
 api:async()=>pkg};
vm.createContext(c);vm.runInContext(fs.readFileSync(process.argv[1],'utf8'),c);c.tpOpen('demo');const state=c.window.TP;state.package=pkg;
(async()=>{
 c.tpRender();assert.ok(nodes.tpRoot.innerHTML.includes('Принятая версия сохранена'));
 assert.equal((nodes.tpRoot.innerHTML.match(/class="tp-note tp-snapshot/g)||[]).length,1,'duplicate recovery statuses');
 assert.ok(nodes.tpRoot.innerHTML.includes('Продолжение — после проверки телефонов, отдельной кнопкой'));
 assert.equal(requests.length,0,'render dispatched');
 assert.ok(nodes.mActs.innerHTML.includes('Проверить телефоны перед запуском'));
 assert.equal((nodes.mActs.innerHTML.match(/tpPrepareCommand\('start'\)/g)||[]).length,1,'duplicate launch');
 await c.tpRefresh();assert.equal(requests.length,0,'refresh dispatched');
 await c.tpPrepareCommand('start');assert.equal(requests.length,1);
 assert.equal(requests[0].url,'/api/devices/readiness');assert.deepEqual(Array.from(requests[0].data.serials),['NEXT']);
 assert.ok(nodes.mActs.innerHTML.includes('Запустить следующую волну · 1'));
 await c.tpPrepareCommand('start');assert.equal(requests.length,2);
 assert.equal(requests[1].url,`/api/task-packages/${pkg.package_id}/start`);assert.equal(requests[1].data.wave_index,1);

 pkg.can_start=false;pkg.rows[0].status='unknown';pkg.trial_status='needs_review';state.readiness=null;c.tpRender();
 assert.ok(nodes.tpRoot.innerHTML.includes('Волна остановлена: нужна проверка'));
 assert.ok(nodes.tpRoot.innerHTML.includes('Проверьте результат вручную. Эта строка не будет запущена повторно.'));
 assert.ok(!nodes.mActs.innerHTML.includes('tpPrepareCommand'));
 assert.ok(!nodes.tpRoot.innerHTML.includes('Продолжение — после проверки'),'blocked wave promises continuation');
 nodes['tpResult-1']={scrollIntoView(){},focus(){focused=true}};c.tpInspectRow('1');assert.ok(focused,'row focus lost');
 const count=requests.length;await c.tpPrepareCommand('start');await c.tpPrepareCommand('retry-failed');assert.equal(requests.length,count);
 pkg.rows[0].status='failed';pkg.rows[0].error='Подготовка не началась';c.tpRender();
 assert.ok(!nodes.tpRoot.innerHTML.includes('Проверьте результат вручную. Эта строка не будет запущена повторно.'));
 assert.ok(nodes.tpRoot.innerHTML.includes('Волна остановлена: есть ошибка'));

 pkg.snapshot_state='unavailable';pkg.snapshot_available=false;pkg.snapshot_error='Сохранённая версия повреждена: <script>bad</script>';c.tpRender();
 assert.ok(nodes.tpRoot.innerHTML.includes('Продолжение недоступно'));
 assert.ok(nodes.tpRoot.innerHTML.includes('&lt;script>bad&lt;/script>'));assert.ok(!nodes.tpRoot.innerHTML.includes('<script>'));
 delete pkg.snapshot_error;c.tpRender();assert.ok(nodes.tpRoot.innerHTML.includes('Исполняемая версия не сохранилась'));
 pkg.snapshot_state='completed';c.tpRender();assert.ok(!nodes.tpRoot.innerHTML.includes('Продолжение недоступно'),'terminal history called broken');
 pkg.snapshot_state='available';pkg.snapshot_available=true;c.tpRender();assert.ok(!nodes.tpRoot.innerHTML.includes('tp-snapshot'),'ordinary run gained recovery noise');
 console.log('DONE');
})().catch(e=>{console.error(e);process.exitCode=1});
'''
    result = subprocess.run([require_node(), '-e', script, str(source)], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    assert 'DONE' in result.stdout


def test_package_job_link_checks_on_click_before_leaving_durable_history():
    source = Path(__file__).resolve().parents[2] / 'frontend/js/task-package.js'
    script = r'''
const fs=require('fs'),vm=require('vm'),assert=require('assert');
const nodes={tpRoot:{},mTitle:{},mBody:{},mActs:{},modal:{classList:{contains:()=>true}}};
const requests=[],navigation=[],storage=new Map();let response='missing',resolveJob;
const pkg={package_id:'a'.repeat(32),manifest_revision:'rev',scenario:'demo',trial_status:'clean',snapshot_state:'completed',rows:[
 {row_id:'1',line:2,serial:'TRIAL',status:'passed',job_id:'old-job',attempts:[{clean_trial:true,outcome_evidence:'execution_completed'}]},
 {row_id:'2',line:3,serial:'NEXT',status:'failed',job_id:'live-job',error:'Ошибка шага',attempts:[]}]};
const c={window:{},console,S:{scenarios:[{key:'demo',name:'Demo',params:{}}],devices:[]},$:id=>nodes[id],esc:String,
 modalSheet(){},openModal(){},closeModal(){navigation.push('close')},showRuns(){navigation.push('runs')},pickJob(id){navigation.push(id)},
 crypto:{randomUUID:()=>''},sessionStorage:{getItem:k=>storage.get(k)||null,setItem:(k,v)=>storage.set(k,v),removeItem:k=>storage.delete(k)},
 api:async url=>{if(!url.startsWith('/api/jobs/'))return pkg;requests.push(url);
 if(response==='missing')throw Object.assign(Error('задача не найдена'),{status:404});
 if(response==='network')throw Error('Соединение прервано');
 if(response==='pending')return new Promise(resolve=>{resolveJob=resolve});
 return {id:url.split('/').at(-1)};}};
vm.createContext(c);vm.runInContext(fs.readFileSync(process.argv[1],'utf8'),c);c.tpOpen('demo');let state=c.window.TP;state.package=pkg;
function clickJob(id){const match=nodes.tpRoot.innerHTML.match(new RegExp('data-job="'+id+'" onclick="([^"]+)"'));assert.ok(match,'job link absent');return vm.runInContext('(async function(){'+match[1]+'}).call({dataset:{job:'+JSON.stringify(id)+'}})',c);}
(async()=>{
 c.tpRender();assert.equal(requests.length,0,'render loads each job');
 await clickJob('old-job');assert.deepEqual(navigation,[],'missing job leaves saved package');
 assert.deepEqual(requests,['/api/jobs/old-job']);
 assert.ok(nodes.tpRoot.innerHTML.includes('Журнал запуска недоступен. Сохранённый результат — в этой строке.'));
 assert.ok(nodes.tpRoot.innerHTML.includes('Сценарий завершён'),'saved outcome erased');
 assert.ok(!nodes.tpRoot.innerHTML.includes('data-job="old-job"'),'dead link kept');
 assert.ok(nodes.tpRoot.innerHTML.includes('data-job="live-job"'),'other job link lost');
 await c.tpRefresh();assert.equal(requests.length,1,'refresh probes jobs');
 response='network';await clickJob('live-job');assert.deepEqual(navigation,[]);assert.ok(nodes.tpRoot.innerHTML.includes('Соединение прервано'));
 assert.ok(nodes.tpRoot.innerHTML.includes('data-job="live-job"'),'transient error permanently removes link');
 response='ok';await clickJob('live-job');assert.deepEqual(navigation,['close','runs','live-job']);

 navigation.length=0;response='pending';const late=clickJob('live-job');assert.equal(requests.length,4);
 const duplicate=clickJob('live-job');await duplicate;assert.equal(requests.length,4,'double click duplicates check');
 c.tpOpen('demo');state=c.window.TP;state.package=pkg;c.tpRender();
 resolveJob({id:'live-job'});await late;assert.deepEqual(navigation,[],'late request hijacks new dialog');
 console.log('DONE');
})().catch(e=>{console.error(e);process.exitCode=1});
'''
    result = subprocess.run([require_node(), '-e', script, str(source)], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    assert 'DONE' in result.stdout
