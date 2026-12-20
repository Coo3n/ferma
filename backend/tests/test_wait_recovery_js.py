"""Expired waits open the failed step, not a coordinate picker or repair history."""
from pathlib import Path
import subprocess
from _node import require_node

def test_expired_wait_review():
    frontend = Path(__file__).resolve().parents[2] / "frontend"
    script = r"""
const assert=require('assert'), fs=require('fs'), vm=require('vm');
const root=process.argv[1], ru=JSON.parse(fs.readFileSync(root+'/strings/ru.json'));
const c={document:{},S:{devices:[]},esc:String,t:(key,data)=>ru[key]?.replace('{n}',data?.n),
         deviationRepairButton:()=>'',jobStatusWord:()=> 'сбой'};
c.window=c;vm.createContext(c);vm.runInContext(fs.readFileSync(root+'/js/jobs.js','utf8'),c);
const failed={i:7,status:'failed',uid:'wait',label:'Ждать, пока появится: Лента',shot:'99_failure.jpg',tap:[.3,.5]};
const job={id:'a',scenario_key:'qa',status:'failed',step_index:7,serial:'phone',
 error:'StepFailed: не дождался: «PRIVATE» не появится за 3 с',error_info:{kind:'other',title:'PRIVATE'},
 artifacts:['99_failure.jpg','failure_hierarchy.xml','failure_size.json'],timeline:[failed]};
assert.equal(c.jobFailureInfo(job).title,'Элемент не появился за 3 с');
assert(!c.jobAttentionRows([job]).includes('PRIVATE'));
assert(c.jobRepairHtml(job).includes('editScenarioFromJob'));
assert(!c.jobStepEvidenceHtml(job,failed,failed.label).includes('jtap'));
assert.equal(c.jobFailureInfo({...job,error:job.error.replace('появится','исчезнет')}).wait_kind,'wait_gone');
const guarded={kind:'operation_uncertain',title:'Проверить операцию'};
assert.strictEqual(c.jobFailureInfo({...job,error_info:guarded}),guarded);
assert.equal(c.jobRepairHtml({...job,error_info:guarded}),'');
const fresh={kind:'timeout',title:'Экран не появился',timeout:true,wait_kind:'wait'};
assert.strictEqual(c.jobFailureInfo({...job,error_info:fresh}),fresh);
"""
    subprocess.run([require_node(), '-e', script, str(frontend)], check=True)
