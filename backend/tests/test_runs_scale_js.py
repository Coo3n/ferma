"""Large operator lists preserve selection scope and current hold identity."""
from pathlib import Path
import subprocess

from _node import require_node


def test_large_runs_and_phone_filtering():
    script = r"""
const assert=require('node:assert/strict'), fs=require('fs'), vm=require('vm');
const nodes={dvnList:{},dvnKinds:{}}, paths=[], repairs=[], errors=[];
const c={S:{jobs:[],devices:[],hidden:new Set(),deviations:[]},document:{querySelectorAll:()=>[]},
    $:id=>nodes[id], esc:s=>String(s??''), t:(s,p)=>s+(p?JSON.stringify(p):''),recIcon:()=>'',
    setHTML:(n,x)=>{n.innerHTML=x}, emptyBig:()=>'<empty>', declOfNum:()=>'',setText:()=>{},
    api:async p=>{paths.push(p);return [{id:'run1',status:p.includes('batch=')?'held':'passed'}]}, repairOpen:o=>repairs.push(o), toast:s=>errors.push(s)};
c.window=c;
vm.createContext(c);
for(const name of ['jobs','deviations','rundialog'])
    vm.runInContext(fs.readFileSync(process.argv[1]+'/'+name+'.js','utf8'),c);
vm.runInContext(`
const history=Array.from({length:1000},(_,i)=>({id:'j'+i,batch:'batch'+Math.floor(i/5),
    scenario_name:'Покупка',serial:'AC-'+i,device_name:'Экран '+i,status:i%5?'passed':'failed'}));
JOB_FILTER.status='failed';
if(filteredJobs(history).length!==1000 || filteredJobs(history,true).length!==200) throw Error('batch totals');
JOB_FILTER.query='покупка AC-990';
if(filteredJobs(history,true)[0].id!=='j990'||filteredJobs(history).length!==5) throw Error('cross-field query');
`,c);
c.S.devices=Array.from({length:200},(_,i)=>({name:'Телефон '+i,serial:'abc'+i,
    online:i!==191,group:i%2?'Цех':'Пост',tags:['мобильные']}));
c.S.hidden.add('abc195');
Object.assign(c.RD,{query:'цЕх abc19',picked:new Set(['abc102'])});
const found=Array.from(c.rdSuggestionCandidates());
assert.deepEqual(found,['abc19','abc193','abc197','abc199']);
c.rdRenderWho=()=>{}; c.rdRefresh=()=>{};
c.rdPickShown(true);assert.deepEqual([...c.RD.picked],['abc102',...found]);
c.rdPickShown(false);assert.deepEqual([...c.RD.picked],['abc102']);
for(const entry of [{failure_kind:'target_missing'},{error_info:{kind:'target_missing'}},
    {error_info:{kind:'other'},error:'Нужный элемент не появился за 10 секунд.'}]) {
    assert.equal(c.jobFailureInfo(entry).title,'job.target_missing');
    assert.match(c.jobWhereStopped({...entry,status:'failed',step_index:2}),/job.target_missing/);
}
const guarded={error_info:{kind:'operation_uncertain',title:'Проверьте результат'},error:'Нужный элемент не появился'};
assert.equal(c.jobFailureInfo(guarded).title,guarded.error_info.title);
const job={id:'j',serial:'phone',status:'held',held_at:11,step_index:1,repairable:true,
    scenario_key:'sc',held_reason:'Не найдена кнопка «Продолжить».'};
c.S.jobs=[job];c.situationTeach=()=>{};c.popNew=()=>{};
const html=c.decisionBar(job);
assert.match(html,/held-main" onclick="jobRepairHold\('j',11\)"/);
assert.equal((html.match(/situationTeach\(/g)||[]).length,1);
assert(html.indexOf('data-runs-menu')<html.indexOf('situationTeach('));
assert(html.includes(job.held_reason));
c.jobRepairHold('j',11);assert.equal(repairs.length,1);
job.held_at=12;c.jobRepairHold('j',11);
assert.equal(repairs.length,1,'an old repair action must never act on the next hold');
assert.equal(errors.length,1);
c.S.deviations=Array.from({length:200},(_,i)=>({id:'p'+i,kind:'fail',title:'Проблема '+i,
    devices:['экран '+i],scenario_name:i%2?'Каталог':'Покупка',seen:i>=100}));
c.toggleDeviationUnseen();
assert(nodes.dvnKinds.innerHTML.includes('Падения · 100'));
c.deviationSearch('Каталог 93');
assert(nodes.dvnList.innerHTML.includes('Проблема 93'));
assert(!nodes.dvnList.innerHTML.includes('Проблема 193'));
c.renderJobs=()=>{}; c.S.runBatch='abc';
(async()=>{
    await c.pollJobs();
    assert.equal(c.S.jobs.length,1);
    assert.equal(c.S.jobs[0].status,'passed','newer status must override earlier batch data');
    assert(paths[0].includes('batch=abc'));
    assert(paths[1].includes('include_held=true'));
    c.S.runBatch='';await c.pollJobs();
    assert(paths[2].includes('include_held=true'));
})().catch(err=>{console.error(err);process.exitCode=1});
"""
    js = Path(__file__).resolve().parents[2] / "frontend/js"
    result = subprocess.run([require_node(), "-e", script, str(js)], text=True,
                            capture_output=True, timeout=15)
    assert result.returncode == 0, result.stderr
