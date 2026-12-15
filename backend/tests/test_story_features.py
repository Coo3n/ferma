import subprocess
from pathlib import Path

from _node import require_node


def test_fork_recovery():
    script = r"""
const assert=require('node:assert/strict'),fs=require('fs'),vm=require('vm');
let uid=0;
const ctx={window:{},recStepUid:()=>String(++uid),REC:{nextId:1}};
for(const name of ['repair','fork-builder']){
    vm.runInNewContext(fs.readFileSync(process.argv[1]+'/'+name+'.js','utf8'),ctx);
}
const steps=ctx.forkBuild('text','Я "тут"',[['pause','back'],['stop']]);
assert.equal(steps[0].args.pair_id,steps[3].args.pair_id);
assert.equal(steps[1].parent,steps[0].id);
assert.equal(steps[4].parent,steps[3].id);
assert.equal(steps[3].args.otherwise,true);
assert.equal(ctx.forkBuild('text','X',[['done','pause'],['stop']]).length,0);
const old={selector:'resourceId="app:id/old"',texts:['Далее']};
const node={text:'Далее',selectors:[{args:'resourceId="app:id/new"',call:'click',matches:1}]};
const suggest=list=>ctx.repairProposal(old,list,list);
assert.equal(suggest([node]),node);
assert.equal(suggest([node,{...node}]),null);
node.selectors[0].dynamic=true;
assert.equal(suggest([node]),null);
node.selectors[0].dynamic=false;
node.selectors[0].args='resourceId="other:id/next"';
assert.equal(suggest([node]),null);
"""
    js = Path(__file__).resolve().parents[2] / "frontend/js"
    subprocess.run([require_node(), "-e", script, str(js)], check=True, timeout=15)
