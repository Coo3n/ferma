"""Package list projects execution evidence; its only action opens existing details."""
from pathlib import Path
import subprocess
from _node import require_node

SOURCE = Path(__file__).resolve().parents[2] / 'frontend/js/task-package-list.js'


def run_js(body):
    script = r'''
const fs=require('fs'),vm=require('vm'),assert=require('assert');
const c={};vm.createContext(c);
if(fs.existsSync(process.argv[1]))vm.runInContext(fs.readFileSync(process.argv[1],'utf8'),c);
assert.equal(typeof c.tpPackageListProject,'function','package evidence projection is not implemented');
const summary=(clean,pending,active,attention,unknown=0)=>({version:1,total_rows:clean+pending+active+attention,clean_rows:clean,pending_rows:pending,active_rows:active,attention_rows:attention,unknown_rows:unknown});
const pkg=(patch={})=>({package_id:'0123456789abcdef0123456789abcdef',scenario:'demo',created_at:1796101200,total:3,cancelled:false,can_start:false,next_wave_count:0,snapshot_state:'available',snapshot_available:true,wave_block_reason:'',trial_status:'passed',execution_summary:summary(3,0,0,0),...patch});
''' + body
    result = subprocess.run([require_node(), '-e', script, str(SOURCE)], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    if 'INTEGRATION_DONE' in body:
        assert 'INTEGRATION_DONE' in result.stdout, 'Async navigation assertions did not finish'


def test_completed_requires_whole_package_clean_not_passed_trial():
    run_js(r'''
let p=c.tpPackageListProject(pkg());assert.equal(p.state,'completed');assert.equal(p.needsAction,false);assert.equal(p.context,'results');
p=c.tpPackageListProject(pkg({execution_summary:summary(1,1,1,0),next_wave_count:1,wave_block_reason:'Дождитесь завершения всех строк текущей волны.'}));
assert.equal(p.state,'running');assert.equal(p.needsAction,false);assert.equal(p.counts.clean,1);assert.equal(p.counts.active,1);
''')


def test_ready_wave_is_navigation_and_review_never_erases_attention():
    run_js(r'''
let p=c.tpPackageListProject(pkg({execution_summary:summary(1,2,0,0),can_start:true,next_wave_count:2}));
assert.equal(p.state,'ready');assert.equal(p.needsAction,true);assert.equal(p.context,'continuation');assert.equal(p.nextCount,2);
p=c.tpPackageListProject(pkg({execution_summary:summary(1,1,0,1,1),can_start:true,next_wave_count:1,continuation_basis:'operator_review'}));
assert.equal(p.state,'attention');assert.equal(p.context,'attention');assert.equal(p.counts.attention,1);assert.equal(p.counts.unknown,1);
''')


def test_failed_unknown_and_held_need_attention():
    run_js(r'''
for(const [trial,unknown] of [['failed',0],['unknown',1],['held',0]]){
 const p=c.tpPackageListProject(pkg({execution_summary:summary(1,1,0,1,unknown),trial_status:trial,next_wave_count:1}));
 assert.equal(p.state,'attention');assert.equal(p.needsAction,true);assert.equal(p.context,'attention');
}
''')


def test_cancelled_keeps_inflight_counts_and_never_promises_completion():
    run_js(r'''
let p=c.tpPackageListProject(pkg({cancelled:true,execution_summary:summary(1,0,1,1)}));
assert.equal(p.state,'cancelled');assert.equal(p.counts.active,1);assert.equal(p.needsAction,false);assert.equal(p.context,'results');
assert.ok(p.label.includes('Останов'));assert.ok(!p.label.includes('заверш'));
p=c.tpPackageListProject(pkg({cancelled:true,execution_summary:summary(1,1,0,1,1)}));assert.equal(p.label,'Остановка запрошена');
p=c.tpPackageListProject(pkg({cancelled:true,execution_summary:null}));assert.equal(p.state,'cancelled');assert.equal(p.counts,null);assert.notEqual(p.label,'Запуск остановлен');
''')


def test_blocked_pending_and_missing_snapshot_require_action():
    run_js(r'''
for(const patch of [{snapshot_available:false,snapshot_state:'unavailable'},{trial_review_required:true},{wave_block_reason:'Проверьте результаты'}]){
 const p=c.tpPackageListProject(pkg({...patch,execution_summary:summary(1,2,0,0),next_wave_count:2}));
 assert.equal(p.state,'blocked');assert.equal(p.needsAction,true);assert.equal(p.context,'attention');
}
''')


def test_missing_or_malformed_data_never_produces_success_or_ready():
    run_js(r'''
for(const value of [undefined,null,{},[],{...summary(3,0,0,0),version:2},{...summary(3,0,0,0),clean_rows:'3'},{...summary(3,0,0,0),active_rows:-1},{...summary(3,0,0,0),unknown_rows:1},{...summary(3,0,0,0),pending_rows:0.5},{...summary(3,0,0,0),total_rows:2}]){
 const p=c.tpPackageListProject(pkg({execution_summary:value}));assert.equal(p.state,'unknown');assert.equal(p.label,'Состояние не определено');assert.equal(p.needsAction,true);assert.equal(p.counts,null);
}
for(const patch of [{cancelled:'false'},{can_start:'true'},{can_start:true,next_wave_count:2},{total:4},{snapshot_state:'nonsense'},{snapshot_available:'true'},{next_wave_count:-1}]){
 assert.equal(c.tpPackageListProject(pkg(patch)).state,'unknown');
}
for(const value of [null,undefined,[],false])assert.equal(c.tpPackageListProject(value).state,'unknown');
assert.equal(c.tpPackageListProject(pkg({total:0,execution_summary:summary(0,0,0,0)})).state,'unknown');
assert.equal(c.tpPackageListProject(pkg({execution_summary:summary(1,2,0,0),can_start:true,next_wave_count:4})).state,'unknown');
''')


def test_markup_disambiguates_names_escapes_content_and_filters_actions():
    run_js(r'''
const rows=[pkg(),pkg({package_id:'b'.repeat(32),execution_summary:summary(1,2,0,0),can_start:true,next_wave_count:2}),pkg({package_id:'c'.repeat(32),execution_summary:summary(1,1,0,1)}),pkg({package_id:'d'.repeat(32),execution_summary:null})];
let html=c.tpPackageListMarkup(rows,'all',[{key:'demo',name:'Same <img onerror="x">'}]);
assert.equal((html.match(/data-package=/g)||[]).length,4);assert.equal((html.match(/<li\b/g)||[]).length,4);
assert.ok(html.includes('01234567'));assert.ok(html.includes('bbbbbbbb'));assert.ok(html.includes('<time datetime='));
assert.ok(html.includes('Same &lt;img'));assert.ok(!html.includes('<img'));
assert.ok(html.includes('aria-pressed="true"'));assert.ok(html.includes('Без замечаний'));assert.ok(html.includes('Осталось'));assert.ok(!html.includes('Опубликовано'));
assert.ok(html.includes('Посмотреть проблему'));assert.ok(html.includes('К следующему этапу'));assert.ok(html.includes('Посмотреть результат'));
assert.ok(!/tp(Start|Dispatch|Command)|\/start|\/accept/.test(html));
html=c.tpPackageListMarkup(rows,'action',[]);assert.equal((html.match(/data-package=/g)||[]).length,3);assert.ok(!html.includes('data-package="0123456789abcdef0123456789abcdef"'));
html=c.tpPackageListMarkup([pkg()],'action',[]);assert.ok(html.includes('Нет запусков, требующих действия'));assert.equal((html.match(/data-package=/g)||[]).length,0);
html=c.tpPackageListMarkup([pkg({created_at:'bad',package_id:'\" onclick="evil',scenario:'<script>'})],'all',[]);
assert.ok(html.includes('Дата неизвестна'));assert.ok(!html.includes('<script>'));assert.ok(!html.includes('onclick="evil'));assert.ok(html.includes('disabled'));
''')


def test_filter_updates_only_list_and_retains_keyboard_focus_without_launch():
    run_js(r'''
const host={},focus=[];c.TP={view:'list',packageList:[pkg(),pkg({package_id:'b'.repeat(32),execution_summary:null})],packageListFilter:'all'};
c.tpCurrent=s=>s===c.TP;c.S={scenarios:[]};c.$=id=>id==='tpPackageList'?host:{focus:()=>focus.push(id)};
c.tpPackageListFilter('action');assert.equal(c.TP.packageListFilter,'action');assert.equal((host.innerHTML.match(/data-package=/g)||[]).length,1);assert.deepEqual(focus,['tpPackageListFilter-action']);
const before=host.innerHTML;c.tpPackageListFilter('bogus');assert.equal(host.innerHTML,before);
c.TP.view='create';c.tpPackageListFilter('all');assert.equal(host.innerHTML,before);
''')


def test_list_and_detail_integration_preserves_recovery_drafts_and_request_ownership():
    run_js(r'''
const path=require('path'),base=path.dirname(process.argv[1]);
const storage=new Map(),reads=[],writes=[],pending=[],focus=[];
const element=()=>({innerHTML:'',focus:()=>{},querySelector:()=>null});
const nodes={mTitle:element(),mActs:element(),modal:{classList:{contains:()=>true}},tpPackageList:element(),
 tpFilter_attention:{focus:()=>focus.push('attention')},tpResultDetails:{querySelector:()=>({focus:()=>focus.push('details')})}};
nodes.mActs.querySelector=selector=>selector==='[data-tp-launch="start"]' && nodes.mActs.innerHTML.includes('data-tp-launch="start"')?{focus:()=>focus.push('continuation')}:null;
nodes.mBody={set innerHTML(value){this.value=value;nodes.tpRoot=element();},get innerHTML(){return this.value;}};
Object.assign(c,{window:{},S:{scenarios:[{key:'demo',name:'Demo',params:{}}],devices:[]},
 $:id=>id==='tpFilter-attention'?nodes.tpFilter_attention:nodes[id],esc:c.tpPackageListEscape,modalSheet(){},openModal(){},
 sessionStorage:{getItem:k=>storage.get(k)||null,setItem:(k,v)=>storage.set(k,v),removeItem:k=>storage.delete(k)},
 api:url=>{reads.push(url);return url==='/api/task-assets'?Promise.resolve([]):new Promise((resolve,reject)=>pending.push({url,resolve,reject}));},
 post:(url,payload)=>{writes.push({url,payload});throw Error('Navigation sent a POST');}
});
vm.runInContext(fs.readFileSync(base+'/task-package-draft.js','utf8'),c);
vm.runInContext(fs.readFileSync(base+'/task-package.js','utf8'),c);
const row=(id,status,clean=false)=>({row_id:id,line:Number(id)+1,serial:'PHONE-'+id,status,attempts:status==='pending'?[]:[{clean_trial:clean}]});
const detail=patch=>pkg({manifest_revision:'r',trial_row_id:'1',rollout_mode:'waves',next_wave_index:1,next_wave_row_ids:['2'],rows:[row('1','passed',true),row('2','pending')],total:2,...patch});
const reply=value=>pending.shift().resolve(value);
const tick=()=>new Promise(resolve=>setImmediate(resolve));
(async()=>{
 // A real in-memory draft must remain reachable beside the new accepted-package list.
 c.tpOpen('demo');await tick();c.window.TP.csv='serial\nPHONE-1';
 let request=c.tpList();reply([pkg(),pkg({package_id:'b'.repeat(32),execution_summary:null})]);await request;
 assert.equal(c.window.TP.view,'list');assert.ok(Array.isArray(c.window.TP.packageList),'tpList must retain its source items for filtering');assert.equal(c.window.TP.packageList.length,2);
 assert.ok(nodes.tpRoot.innerHTML.includes('id="tpPackageList"'));assert.ok(nodes.tpRoot.innerHTML.includes('Продолжить незавершённую подготовку'));
 assert.equal((nodes.tpRoot.innerHTML.match(/data-package=/g)||[]).length,2);
 c.tpPackageListFilter('action');assert.equal((nodes.tpPackageList.innerHTML.match(/data-package=/g)||[]).length,1);
 request=c.tpList();reply([]);await request;assert.equal(c.window.TP.view,'list');assert.ok(nodes.tpRoot.innerHTML.includes('Продолжить незавершённую подготовку'));
 // Explicit attention uses fresh detail rows; clean rows remain out of its result table.
 request=c.tpShow('a'.repeat(32),'attention');reply(detail({rows:[row('1','passed',true),row('2','failed')]}));await request;
 assert.equal(c.window.TP.resultFilter,'attention');assert.ok(nodes.tpRoot.innerHTML.includes('id="tpResult-2"'));assert.ok(!nodes.tpRoot.innerHTML.includes('id="tpResult-1"'));assert.equal(focus.at(-1),'attention');
 request=c.tpShow('a'.repeat(32),'attention');reply(detail({snapshot_available:false,snapshot_state:'unavailable'}));await request;
 assert.equal(c.window.TP.resultFilter,'all');assert.equal(c.window.TP.resultDetailsOpen,true);assert.ok(nodes.tpRoot.innerHTML.includes('id="tpResult-2"'));assert.equal(focus.at(-1),'details');
 request=c.tpShow('a'.repeat(32),'continuation');reply(detail({can_start:true,next_wave_count:1}));await request;
 assert.equal(c.window.TP.resultFilter,'all');assert.ok(nodes.mActs.innerHTML.includes('data-tp-launch="start"'));assert.equal(focus.at(-1),'continuation');
 // A package can stop being ready between list and detail: show fresh blockers, not a launch.
 request=c.tpShow('a'.repeat(32),'continuation');reply(detail({can_start:false,snapshot_available:false,snapshot_state:'unavailable'}));await request;
 assert.equal(c.window.TP.resultDetailsOpen,true);assert.ok(!nodes.mActs.innerHTML.includes('data-tp-launch="start"'));assert.equal(focus.at(-1),'details');
 // Closed/replaced owners cannot adopt a late list or detail, nor steal focus.
 request=c.tpList();const oldList=c.window.TP;c.tpOpen('demo',{fresh:true});await tick();const current=c.window.TP;const before=nodes.tpRoot.innerHTML;reply([pkg()]);await request;
 assert.equal(c.window.TP,current);assert.equal(oldList.packageList,undefined);assert.equal(nodes.tpRoot.innerHTML,before);
 request=c.tpShow('a'.repeat(32),'attention');const oldDetail=c.window.TP;c.tpOpen('demo',{fresh:true});const focusCount=focus.length;reply(detail({rows:[row('1','failed')]}));await request;
 assert.equal(oldDetail.package,null);assert.equal(focus.length,focusCount);assert.equal(c.window.TP.package,null);
 // Empty history stays an empty history; native preparation is primary, CSV stays optional.
 request=c.tpList();reply([]);await request;assert.equal(c.window.TP.view,'list');assert.equal(nodes.mTitle.textContent,'Запуски с разными данными');
 assert.ok(nodes.tpRoot.innerHTML.includes('Запусков пока нет'));assert.ok(!nodes.tpRoot.innerHTML.includes('tpCsvFile'));
 assert.ok(nodes.mActs.innerHTML.includes('openRunDialog('));assert.ok(nodes.mActs.innerHTML.includes('Импортировать CSV'));
 // Recovery takes precedence over both destinations; the exact command is not resubmitted.
 const command={action:'start',package_id:'a'.repeat(32),payload:{command_id:'unchanged',manifest_revision:'r'}};
 c.tpPendingSave(command);const readCount=reads.length;
 await c.tpList();assert.equal(c.window.TP.pending.payload.command_id,'unchanged');assert.ok(nodes.mActs.innerHTML.includes('tpResume()'));assert.equal(reads.length,readCount);
 await c.tpShow('a'.repeat(32),'continuation');assert.equal(reads.length,readCount);assert.equal(c.window.TP.pending.payload.command_id,'unchanged');
 assert.ok(nodes.mActs.innerHTML.includes('tpResume()'));assert.equal(writes.length,0);
 // No DOM timers run in this VM. Existing background readiness probes are covered separately;
 // this test exercises actual navigation, rendering and ownership without submitting commands.
 console.log('INTEGRATION_DONE');
})().catch(error=>{console.error(error);process.exitCode=1;});
''')


def test_cards_show_only_nonzero_counts_without_hiding_uncertainty():
    run_js(r'''
let html=c.tpPackageListMarkup([pkg()]);
assert.ok(html.includes('<dt>Без замечаний</dt><dd>3</dd>'));
assert.equal((html.match(/<dt>/g)||[]).length,1,'completed card contains irrelevant zero counters');
assert.ok(!html.includes('<dd>0</dd>'));
html=c.tpPackageListMarkup([pkg({execution_summary:summary(0,1,1,1,1),next_wave_count:1})]);
assert.ok(!html.includes('<dt>Без замечаний</dt>'));
for(const label of ['В работе','Требуют внимания','Осталось'])assert.ok(html.includes('<dt>'+label+'</dt><dd>1</dd>'));
assert.equal((html.match(/<dt>/g)||[]).length,3,'unknown must stay inside attention, not become a duplicate count');
assert.ok(html.includes('Посмотреть проблему'));
for(const execution_summary of [null,{...summary(3,0,0,0),version:2}]){
 html=c.tpPackageListMarkup([pkg({execution_summary})]);
 assert.ok(html.includes('Состояние не определено'));assert.ok(html.includes('Нет сводки выполнения'));assert.ok(!html.includes('<dl'));
 const card=html.match(/<li\b[\s\S]*?<\/li>/)[0];
 assert.equal((card.match(/<button\b/g)||[]).length,1,'one navigation action per card');
}
''')


def test_transfer_summary_removes_only_claimed_untouched_rows_from_remaining():
    run_js(r'''
const transfer={version:1,total_rows:2,pending_rows:2,attention_rows:0,successor_package_ids:['b'.repeat(32)]};
let value=pkg({execution_summary:summary(1,2,0,0),transfer_summary:transfer,snapshot_state:'completed',snapshot_available:false});
let p=c.tpPackageListProject(value);assert.equal(p.state,'transferred');assert.equal(p.needsAction,false);assert.equal(p.counts.pending,0);assert.equal(p.counts.transferred,2);
let html=c.tpPackageListMarkup([value]);assert.ok(html.includes('Передано'));assert.ok(!html.includes('Осталось'));assert.ok(!html.includes('Посмотреть проблему'));assert.ok(!html.includes('Продолжение недоступно'));
assert.ok(c.tpPackageListMarkup([value],'action').includes('Нет запусков, требующих действия'));
value=pkg({execution_summary:summary(0,2,0,1,1),transfer_summary:transfer});p=c.tpPackageListProject(value);assert.equal(p.state,'attention');assert.equal(p.counts.unknown,1);assert.equal(p.counts.attention,1);
value=pkg({execution_summary:summary(0,2,1,0),transfer_summary:transfer});p=c.tpPackageListProject(value);assert.equal(p.state,'running');assert.equal(p.counts.active,1);
value=pkg({cancelled:true,execution_summary:summary(1,0,0,2),transfer_summary:{...transfer,pending_rows:0,attention_rows:2}});p=c.tpPackageListProject(value);assert.equal(p.state,'cancelled');assert.equal(p.counts.attention,0);assert.equal(p.counts.transferred,2);
for(const broken of [{...transfer,total_rows:3},{...transfer,pending_rows:-1},{...transfer,successor_package_ids:['bad']},{...transfer,successor_package_ids:[]},{...transfer,version:2}]){
 p=c.tpPackageListProject(pkg({execution_summary:summary(1,2,0,0),transfer_summary:broken}));assert.equal(p.state,'unknown');assert.equal(p.needsAction,true);
}
// Corrupt transfer evidence cannot subtract an unknown outcome.
p=c.tpPackageListProject(pkg({execution_summary:summary(0,0,0,3,2),transfer_summary:{...transfer,pending_rows:0,attention_rows:2}}));assert.equal(p.state,'unknown');assert.equal(p.counts,null);
''')
