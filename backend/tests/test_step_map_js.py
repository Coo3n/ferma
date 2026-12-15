from pathlib import Path
import subprocess

from _node import require_node


def test_step_map():
    script = r"""
const assert=require('node:assert/strict'), vm=require('vm'), fs=require('fs');
const ctx={};
vm.runInNewContext(fs.readFileSync(process.argv[1],'utf8'),ctx);
function job(id,serial,status,created_at,extra={}){
    return {id,status:status==='failed'?'failed':'passed',serial,scenario_key:'q',created_at,execution_revision:'rev1',
        timeline:[{i:0,status:'ok'},{i:1,status,uid:'b',label:'go'}], ...extra};
}
const groups=ctx.stepMapGroups([job('b','p1','ok',2),job('a','p1','failed',1),
    job('c','p2','failed',4),job('d','p3','skipped',4),
    job('v','p1','ok',5,{execution_revision:'rev2'}),
    job('z','p4','ok',7,{status:'cancelled'}),job('w','p4','ok',7,{execution_bundle_revision:'different'}),
    job('x','p4','ok',7,{scenario_key:'r'}),job('u','p4','ok',7,{execution_revision:''}),
    job('e','p5','ok',7,{timeline:[{i:0,status:'failed',open:22}]}),
    job('n',null,'ok',4)]);
assert.equal(groups.length,5);
const {rows,columns,problem,differences}=ctx.stepMapCompare(groups[0]);
assert.equal(rows.length,4);
assert.equal(rows[0].id,'c');
assert.equal(columns.length,2);
assert.equal(columns[0].recorded,3);
assert.equal(differences.length,1);
assert.equal(problem.index,2);
assert.equal(problem.failed,1);
assert.equal(problem.recorded,3);
assert(problem.seen.has('skipped'));
assert.equal(rows.find(r=>r.id==='e').cells.size,0);
// Missing observations alone don't amount to a different step outcome.
const data=ctx.stepMapCompare(ctx.stepMapGroups([job('a','1','ok',1),
    job('b','2','ok',1,{timeline:[{i:0,status:'ok'},{i:1,status:'blind',uid:'c',label:'go'}]})])[0]);
assert.equal(data.columns.length,3); assert.equal(data.differences.length,0);
const multi=Array.from({length:200},(_,i)=>job(i,String(i),'ok',1,{timeline:[{i:1,status:'ok',degraded:!!i}]}));
const large=ctx.stepMapCompare(ctx.stepMapGroups(multi)[0]);
assert.equal(large.rows.length,200);assert.equal(large.problem.seen.has('fallback'),true);
"""
    js = Path(__file__).resolve().parents[2] / "frontend/js/step-metrics.js"
    subprocess.run([require_node(), "-e", script, str(js)], check=True, timeout=15)
