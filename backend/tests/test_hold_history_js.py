"""Historical hold events must not look or filter like current decisions."""
import subprocess
from pathlib import Path

JS = Path(__file__).resolve().parents[2] / 'frontend/js'


def test_hold_history_badges_counts_filters_and_grouping():
    script = r"""
const assert=require('assert'),vm=require('vm'),fs=require('fs');
const nodes={dvnKinds:{},dvnList:{}};
const ctx={S:{jobs:[],deviations:[]},esc:x=>String(x??''),t:x=>x,
 $:id=>nodes[id],setHTML:(node,html)=>{node.innerHTML=html},
 document:{querySelectorAll:()=>[]},emptyBig:()=>'<empty>',recIcon:()=>'',window:{}};
vm.createContext(ctx);
for(const name of ['jobs','deviations'])vm.runInContext(fs.readFileSync(process.argv[1]+'/'+name+'.js','utf8'),ctx);
const event={id:'old',kind:'hold',job_id:'j',held_at:1,title:'old episode',seen:false};
const badge=item=>ctx.deviationCard(item).match(/class="dvn-kind"[^>]*>.*?<\/div>/)[0];
for(const status of ['running','done','failed','cancelled']){
 ctx.S.jobs=[{id:'j',status}];
 assert(!badge(event).includes('Ждёт решения'),`historical ${status} is not waiting`);
 assert(badge(event).includes('Остановка в истории'));
 assert(!ctx.holdActions(event),'history has no decision controls');
}
ctx.S.jobs=[];
assert(!badge(event).includes('Ждёт решения'),'missing job is not confirmed waiting');
assert(badge(event).includes('текущий статус неизвестен'),'missing job must not imply completion');
ctx.S.jobs=[{id:'j',status:'held',held_at:2}];
const active={...event,id:'active',held_at:2,title:'current episode'};
assert(badge(active).includes('Ждёт решения'));
assert(!badge(event).includes('Ждёт решения'),'another hold episode is history');
assert(ctx.deviationCard(event).includes('dvn--hold_history'),'history uses a neutral visual state');
ctx.S.deviations=[event,active,{...event,id:'missing',job_id:'absent',title:'missing job'},
 {id:'failure',kind:'fail',title:'actual failure'}];
ctx.renderDeviations();
assert(nodes.dvnKinds.innerHTML.includes('value="hold">Ждут решения · 1'));
assert(nodes.dvnKinds.innerHTML.includes('value="hold_history">История остановок · 2'));
ctx.setDeviationFilter('hold');
assert(!nodes.dvnList.innerHTML.includes('old episode'));
assert(!nodes.dvnList.innerHTML.includes('missing job'));
assert(!nodes.dvnList.innerHTML.includes('actual failure'));
assert(nodes.dvnList.innerHTML.includes('held-choice'),'current decision remains actionable');
ctx.S.jobs[0].status='running';
ctx.renderDeviations();
assert(nodes.dvnKinds.innerHTML.includes('value="hold" selected>Ждут решения · 0'));
assert.equal(nodes.dvnList.innerHTML,'<empty>','selected waiting filter becomes empty after resolution');
ctx.setDeviationFilter('hold_history');
assert(nodes.dvnList.innerHTML.includes('old episode'));
assert(nodes.dvnList.innerHTML.includes('current episode'));
assert(nodes.dvnList.innerHTML.includes('missing job'));
assert(!nodes.dvnList.innerHTML.includes('actual failure'));
ctx.S.jobs[0].status='held';
const sameTitle={...active,title:event.title};
assert.equal(ctx.groupDeviations([event,sameTitle]).length,2,'history must not hide a current decision in its group');
assert.equal(ctx.groupDeviations([event,{...event,id:'other-old'}]).length,1,'similar historical events still group');
"""
    result = subprocess.run(['node', '-e', script, str(JS)], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
