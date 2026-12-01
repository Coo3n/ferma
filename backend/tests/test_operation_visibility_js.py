"""Receipt UI consumes per-job evidence and cannot imply success from steps."""
from pathlib import Path
import subprocess
from _node import require_node


def test_platform_evidence_separate_from_steps_and_escaped():
    source = Path(__file__).resolve().parents[2] / 'frontend/js/jobs.js'
    script = r'''
const assert=require('assert'),vm=require('vm'),fs=require('fs');
(async()=>{
const ctx={window:{},document:{},esc:v=>String(v??'').replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/"/g,'&quot;')};
vm.createContext(ctx);vm.runInContext(fs.readFileSync(process.argv[1],'utf8'),ctx);
const arts={style:{},innerHTML:''};
ctx.$=()=>arts;ctx.t=key=>key;ctx.setHTML=(node,html)=>node.innerHTML=html;
ctx.S={job:'run'};const analysisRequests=[];
ctx.api=async path=>{analysisRequests.push(path);return {basis:'saved_snapshot',state:'absent',checks:[]}};
const info={kind:'operation_uncertain',title:'Результат не подтверждён',hint:'Сверьте результат'};
assert.equal(ctx.jobFailureInfo({error_info:info}).title,info.title);
ctx.window.deviationRepairButton=()=>{throw Error('must not repair platform receipt')};
assert.equal(ctx.jobRepairHtml({status:'failed',scenario_key:'demo',error_info:info}), '');
assert.equal(ctx.teachLink({id:'run',status:'failed',artifacts:['obstacle.json'],error_info:info}), '');
await ctx.jobReplaySync({id:'run',status:'failed',finished_at:1,artifacts:[],error_info:info});
assert.equal(analysisRequests.length,0,'platform uncertainty must not trigger screen analysis');
await ctx.jobReplaySync({id:'run',status:'failed',finished_at:1,artifacts:[],error_info:{kind:'not_found'}});
assert.deepEqual(analysisRequests,['/api/jobs/run/failure-analysis'],'screen failure is automatically analyzed once');
assert(arts.innerHTML.includes('jobs.replay_absent'),'screen analysis result stays visible');
await ctx.jobReplaySync({id:'run',status:'failed',finished_at:1,artifacts:[],error_info:{kind:'not_found'}});
assert.equal(analysisRequests.length,1,'routine refresh must not repeat analysis');
assert.equal(ctx.jobOperationsHtml({status:'passed'}),'');
let html=ctx.jobOperationsHtml({status:'passed',operations:[
 {operation_id:'<img onerror=evil>',state:'uncertain',external_id:'untrusted'},
 {operation_id:'done',state:'confirmed',external_id:'<script>receipt'},
 {operation_id:'blocked',state:'unavailable'}]});
assert(html.includes('Результат неизвестен'));
assert(html.includes('Подтверждено квитанцией'));
assert(html.includes('Подтверждение не получено'));
assert(html.includes('&lt;script>receipt') && !html.includes('<script>'));
assert(!html.includes('<img') && !html.includes('untrusted'));
assert(!html.includes('<button') && !html.includes('href='));
assert(html.includes('<details') && html.includes('<summary'));
assert(!ctx.jobOperationsHtml({operations:[{operation_id:'x'.repeat(300),state:'unknown'}]}).includes('x'.repeat(257)));
console.log('operation UI checked');
})().catch(e=>{console.error(e);process.exit(1)});
'''
    result = subprocess.run([require_node(), '-e', script, str(source)], capture_output=True, text=True)
    assert result.returncode == 0, result.stdout + result.stderr
    assert result.stdout.strip() == 'operation UI checked'
