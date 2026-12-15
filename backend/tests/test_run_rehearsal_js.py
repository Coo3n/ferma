from pathlib import Path
import subprocess

from _node import require_node


def test_saved_matrix_open_and_late_reply():
    js=Path(__file__).resolve().parents[2]/'frontend/js/run-rehearsal.js'
    script=r"""
const vm=require('vm'),fs=require('fs'),assert=require('node:assert/strict');
const calls=[],nodes={mTitle:{},mBody:{},mActs:{querySelectorAll:()=>[],querySelector:()=>({})},
    rhPanel:{isConnected:true},modal:{classList:{contains:()=>true}}};
const c={window:{},$:k=>nodes[k],modalSheet(){},openModal(){},esc:String,
    api:url=>new Promise(resolve=>calls.push({url,resolve}))};
vm.runInNewContext(fs.readFileSync(process.argv[1],'utf8'),c);
const api=c.window.runRehearsal;
const payload={job_id:'abc123',basis:'saved_failure_matrix',offset:0,total:2,page_size:10,
    sources:[{id:'abc123',state:'xml',index:0},{id:'abcdef',state:'xml',index:1}],
    rows:[{index:0,kind:'click',supported:true,results:[{count:0,fallback:false},{count:2,fallback:true}]},
          {index:1,kind:'other',supported:false,results:[null,null]}]};
(async()=>{
assert(!api.button({id:'abc123',status:'running',finished_at:10}));
assert(api.button({id:'abc123',status:'failed',finished_at:10}).includes("runRehearsal.open('abc123')"));
api.open('../abc123');assert.equal(calls.length,0);
const first=api.open('abc123');
assert.equal(calls[0].url,'/api/jobs/abc123/rehearsal');
calls[0].resolve(payload);await first;
assert.match(nodes.rhPanel.innerHTML,/2 совп.*запасная/);
assert.match(nodes.rhPanel.innerHTML,/Вне проверки/);
assert.match(nodes.rhPanel.innerHTML,/Шаг 1 · цели нет в дереве/);
assert.match(nodes.rhPanel.innerHTML,/Других снимков этого шага нет/);
assert(!nodes.rhPanel.innerHTML.includes('результат поиска отличается'));
async function check(p){
    const loading=api.open('abc123');
    calls.at(-1).resolve(p);await loading;
    return nodes.rhPanel.innerHTML;
}
const pair={...payload,sources:[payload.sources[0],{...payload.sources[1],index:0}]};
assert.match(await check(pair),/результат поиска отличается · 1 из 1/);
const gone={...pair,rows:[{...pair.rows[0],kind:'wait_gone'},pair.rows[1]]};
assert.match(await check(gone),/нормальным результатом/);
const single={...pair,rows:[{...pair.rows[0],results:[{count:1,fallback:false},{count:1,fallback:false}]},pair.rows[1]]};
assert.match(await check(single),/найдена одна цель/);
assert.match(await check(single),/поиск совпал на всех снимках/);
const missing={...pair,sources:[{id:'abc123',state:'private'}],rows:pair.rows.map(r=>({...r,results:[null]}))};
assert.match(await check(missing),/Нет дерева для сравнения/);
assert(!nodes.rhPanel.innerHTML.includes('Сначала сверьте окно'));
const other={...pair,sources:[{...pair.sources[0],index:1},pair.sources[1]]};
assert.match(await check(other),/Шаг 2 · поиск не проверяется/);
assert(!nodes.rhPanel.innerHTML.includes('Шаг 1 · цели нет'));
const view=nodes.rhPanel.innerHTML;
const late=api.open('abc123');nodes.rhPanel.isConnected=false;
calls.at(-1).resolve(null);await late;
assert.equal(nodes.rhPanel.innerHTML,view);
})().catch(err=>{console.error(err);process.exitCode=1});
"""
    subprocess.run([require_node(),'-e',script,str(js)],check=True,timeout=10)
