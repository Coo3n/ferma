"""Review is explicit, contextual and recoverable without dispatching a row."""
from pathlib import Path
import subprocess
from _node import require_node


def test_manual_review_requires_evidence_and_recovers_exact_command():
    source = Path(__file__).resolve().parents[2] / 'frontend/js/task-package.js'
    script = r'''
const fs=require('fs'),vm=require('vm'),assert=require('assert');
const nodes={tpRoot:{},mTitle:{},mBody:{},mActs:{},modal:{classList:{contains:()=>true}},tpReviewEvidence:{focus(){}}};
const requests=[],storage=new Map();let seq=0,fail=true;
const pkg={package_id:'a'.repeat(32),manifest_revision:'rev',scenario:'demo',rollout_mode:'waves',wave_size:5,
 snapshot_state:'restorable',snapshot_available:true,can_start:false,can_retry:false,trial_status:'unknown',
 next_wave_index:1,next_wave_count:1,next_wave_row_ids:['2'],trial_row_id:'1',rows:[
 {row_id:'1',line:2,serial:'TRIAL',status:'unknown',can_reconcile:true,job_id:'attempt1',attempts:[{job_id:'attempt1',clean_trial:false}]},
 {row_id:'2',line:3,serial:'NEXT',status:'pending',attempts:[]}]};
const c={window:{},console,S:{scenarios:[{key:'demo',name:'Demo',params:{}}],devices:[]},$:id=>nodes[id],
 esc:s=>String(s).replaceAll('&','&amp;').replaceAll('<','&lt;').replaceAll('"','&quot;'),modalSheet(){},openModal(){},
 crypto:{randomUUID:()=>String(++seq)},sessionStorage:{getItem:k=>storage.get(k)||null,setItem:(k,v)=>storage.set(k,v),removeItem:k=>storage.delete(k)},
 post:async(url,data)=>{requests.push({url,data:JSON.parse(JSON.stringify(data))});if(fail)throw Error('Соединение прервано');
 pkg.rows[0].resolution={kind:'operator_confirmed_complete',evidence:data.evidence};pkg.rows[0].can_reconcile=false;
 pkg.can_start=true;pkg.continuation_basis='operator_review';return {package_id:pkg.package_id};},api:async()=>pkg};
vm.createContext(c);vm.runInContext(fs.readFileSync(process.argv[1],'utf8'),c);c.tpOpen('demo');let state=c.window.TP;state.package=pkg;
(async()=>{
 c.tpRender();assert.match(nodes.tpRoot.innerHTML,/tpReviewOpen/);assert.ok(!nodes.mActs.innerHTML.includes('tpReviewOpen'));
 c.tpReviewOpen('2');assert.equal(state.review,undefined,'pending row offered review');
 c.tpReviewOpen('1');assert.equal(requests.length,0);assert.match(nodes.tpRoot.innerHTML,/tpReviewEvidence/);
 await c.tpReconcile();assert.equal(requests.length,0,'empty review sent');
 c.tpReviewChange('evidence','Проверил запись <script>123</script> в аккаунте');
 await c.tpReconcile();assert.equal(requests.length,0,'unconfirmed review sent');
 c.tpReviewChange('confirmed',true);c.tpRender();assert.ok(!nodes.tpRoot.innerHTML.includes('<script>'));
 await c.tpReconcile();assert.equal(requests.length,1);assert.equal(requests[0].url,`/api/task-packages/${pkg.package_id}/reconcile`);
 assert.equal(requests[0].data.job_id,'attempt1');assert.equal(requests[0].data.confirmed_complete,true);
 assert.ok(state.pending,'uncertain response discarded');
 // Reopening retains the same command, including the operator evidence.
 c.tpOpen('demo');state=c.window.TP;assert.equal(state.pending.action,'reconcile');fail=false;await c.tpResume();
 assert.equal(requests.length,2);assert.deepEqual(requests[0],requests[1]);
 assert.equal(state.pending,null);assert.equal(pkg.rows[0].status,'unknown');assert.equal(pkg.rows[0].attempts[0].clean_trial,false);
 assert.match(nodes.tpRoot.innerHTML,/Результат проверен человеком/);assert.match(nodes.tpRoot.innerHTML,/После ручной проверки/);
 assert.ok(!nodes.tpRoot.innerHTML.includes('onclick="tpReviewOpen'));
 assert.ok(!requests.some(r=>r.url.endsWith('/start')),'review dispatched the next wave');
 console.log('DONE');
})().catch(e=>{console.error(e);process.exitCode=1});
'''
    result = subprocess.run([require_node(), '-e', script, str(source)], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    assert 'DONE' in result.stdout
