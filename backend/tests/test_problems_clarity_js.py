"""The incident feed merges active work and saved events without duplicate actions."""
from pathlib import Path
import subprocess

from _node import require_node


def test_problem_priority_and_filters():
    js = Path(__file__).resolve().parents[2] / 'frontend/js'
    script = r"""
const assert = require('node:assert/strict'), vm = require('vm'), fs = require('fs');
const nodes = {dvnList:{}, dvnKinds:{}};
const held = {id:'paused',status:'held',held_at:10,step_index:1,step_total:3,
    held_reason:'Не найдено «Фото»',step_label:'Нажать «Фото»',device_name:'Камера'};
const failed = {id:'failed',status:'failed',device_name:'Студия'};
const old = {kind:'hold',id:'history',job_id:'paused',held_at:5,title:'Было раньше',seen:true};
const ctx = {window:{},document:{querySelectorAll:()=>[]},$:id=>nodes[id],
    setHTML:(node,html)=>{node.innerHTML=html},t:(key,args)=>key+JSON.stringify(args||{}),
    esc:s=>String(s??'').replaceAll('<','&lt;'),recIcon:()=>'', emptyBig:()=>'<empty>',
    inboxItems:()=>({held:[held],failed:[failed]}),inboxReason:()=> 'Безопасная подсказка',
    S:{jobs:[held,failed],deviations:[old],deviationsLoaded:true}};
vm.createContext(ctx);
for(const file of ['jobs','deviations'])vm.runInContext(fs.readFileSync(process.argv[1]+'/'+file+'.js','utf8'),ctx);
ctx.renderDeviations();
const html=()=>nodes.dvnList.innerHTML;
assert.match(html(),/single_wait.*?Не найдено «Фото».*?failed_group.*?Студия.*?Было раньше/s);
assert.equal(html().split('«Фото»').length,2);
assert.match(html(),/step_progress/);
assert.equal(ctx.pendingIssues([{...old,held_at:10},{kind:'fail',job_id:'failed'}]).length,0);
ctx.deviationSearch('Камера');
assert(html().includes('issue-run waiting single')&&!html().includes('Было раньше'));
ctx.deviationSearch('несуществующий');
assert.equal(html(),'<empty>');
held.held_reason='Exception: raw diagnostics';
ctx.resetDeviationFilters();
assert(!html().includes('Exception:')&&html().includes('Безопасная подсказка'));
const box=nodes.jobArts={style:{}};
ctx.renderArtifacts({id:'job',status:'passed',artifacts:['result.txt']});
assert(box.innerHTML.includes('result.txt')&&!box.innerHTML.includes('<details'));
ctx.renderArtifacts({id:'job',status:'passed',artifacts:['a','b']});
assert(box.innerHTML.includes('<details')&&box.innerHTML.includes('artifacts_count'));
"""
    subprocess.run([require_node(), '-e', script, str(js)], check=True)
