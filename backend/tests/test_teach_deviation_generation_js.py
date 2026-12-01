import subprocess
from pathlib import Path
from _node import require_node

JS = Path(__file__).resolve().parents[2] / 'frontend/js'


def test_teaching_historical_deviation_cannot_resume_new_wait_on_same_obstacle():
    script = r"""
const assert=require('assert'),vm=require('vm'),fs=require('fs');
const noop=()=>{};
const ctx={console,t:x=>x,S:{jobs:[{id:'j',status:'held',held_at:2,held_obstacle:'same.json',serial:'s'}],
 deviations:[],active:'s'},localStorage:{getItem:()=>null,setItem:noop,removeItem:noop},
 document:{querySelector:()=>null,querySelectorAll:()=>[],addEventListener:noop,
 getElementById:()=>null,readyState:'complete'},setTimeout,clearTimeout,toast:noop};
ctx.window=ctx;vm.createContext(ctx);
for(const name of ['recorder','deviations'])vm.runInContext(fs.readFileSync(process.argv[1]+'/'+name+'.js','utf8'),ctx);
ctx.api=async()=>({serial:'s',candidates:[{selector:{text:'close'}}]});
ctx.deviationSeen=noop;
for(const name of ['recStash','recOpen','recStart','recRender','recBanner','recSync'])ctx[name]=noop;
(async()=>{
 for(const row of [
  {id:'old',kind:'hold',held_at:1},
  {id:'old-no-token',kind:'hold'},
  {id:'historical',kind:'escape',held_at:2},
  {id:'current',kind:'hold',held_at:2},
  {id:'direct-no-token',direct:true}
 ]){
  ctx.S.deviations=[{...row,job_id:'j',obstacle_file:'same.json'}];
  if(row.direct) await ctx.teachDetour('j','same.json');
  else ctx.teachDeviation(row.id);
  await new Promise(setImmediate);
  const teaching=vm.runInContext('REC.teach',ctx);
  assert(teaching,'actual teaching flow must open');
  if(row.id==='current'){
   assert.equal(teaching.resume,'j');assert.equal(teaching.resumeAt,2);
  }else{
   assert.equal(teaching.resume,undefined,row.id+' must not bind to new wait');
   assert.equal(teaching.resumeAt,undefined);
  }
 }
})().catch(e=>{console.error(e);process.exitCode=1});
"""
    result = subprocess.run([require_node(), '-e', script, str(JS)], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
