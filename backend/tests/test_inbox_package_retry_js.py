"""Inbox must preserve the package retry barrier instead of creating standalone runs."""
from pathlib import Path
import subprocess

from _node import require_node


def test_inbox_package_failures_open_their_package_and_keep_standalone_retry():
    source = Path(__file__).resolve().parents[2] / 'frontend/js/inbox.js'
    script = r'''
const fs=require('fs'),vm=require('vm'),assert=require('assert');
const calls=[],nodes={mBody:{contains:()=>false},mActs:{}};
const c={window:{},S:{jobs:[]},document:{activeElement:null},$:id=>nodes[id],
 t:key=>key,esc:String,jobFailureInfo:()=>({title:'Failure'}),runMoreHtml:html=>html,
 closeModal:()=>calls.push(['close']),tpShow:id=>calls.push(['package',id]),
 openRunDialog:options=>calls.push(['run',JSON.parse(JSON.stringify(options))])};
vm.createContext(c);vm.runInContext(fs.readFileSync(process.argv[1],'utf8'),c);
const job={id:'failed',status:'failed',finished_at:Date.now()/1000,serial:'A',
 scenario_key:'sample',params:{text:'posted-content',count:1,yes:false}};
c.S.jobs=[job];
// Existing standalone jobs still carry their parameters into the readiness dialog.
c.inboxRerun('failed');
assert.deepStrictEqual(calls.splice(0),[['close'],['run',{
 scenario:'sample',serials:['A'],params:{text:'posted-content',count:1,yes:false}}]]);
c.inboxRender();assert(nodes.mBody.innerHTML.includes('inbox.zapustit_snova'));
const staleAction=nodes.mBody.innerHTML.match(/onclick="(inboxRerun\('[^']+'\))"/)[1];
// A stale retry button must recheck current ownership before opening any launch dialog.
job.task_package_id='package-123';
vm.runInContext(staleAction,c);
assert.deepStrictEqual(calls.splice(0),[['close'],['package','package-123']],
 'a package attempt must never escape its package retry eligibility barrier');
assert.equal(c.inboxCount(),1,'opening package results does not dismiss the failure');
// Polling must refresh the action label when package ownership becomes available.
c.inboxRender();
assert(!nodes.mBody.innerHTML.includes('inbox.zapustit_snova'));
assert(nodes.mBody.innerHTML.includes('Результаты строк'));
const action=nodes.mBody.innerHTML.match(/onclick="(inboxRerun\('[^']+'\))"/)[1];
vm.runInContext(action,c);
assert.deepStrictEqual(calls.splice(0),[['close'],['package','package-123']]);
c.inboxRerun('missing');assert.deepStrictEqual(calls,[]);
'''
    result = subprocess.run([require_node(), '-e', script, str(source)], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
