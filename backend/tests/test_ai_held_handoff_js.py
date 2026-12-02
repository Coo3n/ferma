"""A held AI trial opens only its exact job; navigation never executes work."""
from pathlib import Path
import subprocess

import pytest
from _node import require_node


SOURCE = Path(__file__).resolve().parents[2] / "frontend/js/ai-wizard.js"
HARNESS = r'''
const fs=require('fs'),vm=require('vm'),assert=require('assert');
const navigation=[],requests=[];
const ctx={console,window:{},S:{devices:[]},esc:String,t:x=>x,
 localStorage:{getItem:()=>null},showRuns:()=>navigation.push(['runs']),pickJob:id=>navigation.push(['job',id]),
 api:(...args)=>{requests.push(args);throw Error('navigation must not call execution API')}};
vm.createContext(ctx);vm.runInContext(fs.readFileSync(process.argv[1],'utf8')+';this.f={W,aiRunPanel,aiClick,aiTrialRecoveryPanel};',ctx);
const {W,aiRunPanel:panel,aiClick:click,aiTrialRecoveryPanel:recovery}=ctx.f;
Object.assign(W,{open:true,stage:2,dirty:false,key:'scenario',steps:[],
 run:{run_id:'trialA',job_id:'jobA',status:'held',is_current:true,timeline:[]}});
function button(html){
 const tag=(html.match(/<button[^>]*data-act="trial-job"[^>]*>/)||[])[0];
 assert(tag,'exact-job handoff button is absent');
 const dataset={};for(const match of tag.matchAll(/data-([a-z]+)="([^"]*)"/g))dataset[match[1]]=match[2];
 return {dataset,disabled:false};
}
function press(b){click({target:{closest:()=>b}});assert.equal(requests.length,0);}
'''


def run_js(script):
    result = subprocess.run([require_node(), "-e", HARNESS + script, str(SOURCE)],
                            capture_output=True, text=True, timeout=10)
    assert result.returncode == 0, result.stdout + result.stderr


def test_held_trial_opens_exact_job_without_execution_or_losing_wizard_context():
    run_js(r'''
const b=button(panel());assert.equal(b.dataset.id,'jobA');assert.equal(b.dataset.run,'trialA');
W.recoveredJob='jobA';W.recoveryMsg='Проверка отправлена.';
assert.equal(((panel()+recovery()).match(/data-act="trial-job"/g)||[]).length,1,'held handoff duplicated recovery navigation');
press(b);assert.deepEqual(navigation,[['runs'],['job','jobA']]);
assert.equal(W.open,true);assert.equal(W.run.run_id,'trialA');
''')


@pytest.mark.parametrize("change", [
    "delete W.run.job_id", "W.run.job_id=''", "W.run.job_id=17", "delete W.run.run_id",
    "W.run.status='queued'", "W.run.status='running'", "W.run.status='failed'",
    "W.run.status='passed'", "W.run.is_current=false", "delete W.run.is_current",
    "W.dirty=true", "W.open=false",
])
def test_button_is_absent_without_current_held_job(change):
    run_js(change + ";assert(!panel().includes('data-act=\"trial-job\"'));assert.equal(requests.length,0);")


@pytest.mark.parametrize("change", [
    "W.run={...W.run,run_id:'trialB',job_id:'jobB'}", "W.run.run_id='trialB'",
    "W.run.job_id='jobB'", "W.run.status='passed'", "W.run.is_current=false",
    "W.dirty=true", "W.open=false",
])
def test_stale_held_button_cannot_navigate_to_another_trial(change):
    run_js("const b=button(panel());" + change + ";press(b);assert.deepEqual(navigation,[]);")


def test_existing_recovery_link_stays_read_only_and_rejects_stale_receipt():
    run_js(r'''
W.run=null;W.recoveredJob='recovered-job';W.recoveryMsg='Проверка восстановлена.';
const b=button(recovery());press(b);assert.deepEqual(navigation,[['runs'],['job','recovered-job']]);
navigation.length=0;W.recoveredJob='new-job';press(b);assert.deepEqual(navigation,[]);
W.recoveredJob=null;press(b);assert.deepEqual(navigation,[]);
W.recoveredJob='recovered-job';W.open=false;press(b);assert.deepEqual(navigation,[]);
''')


def test_recovery_link_remains_on_steps_stage_where_held_panel_is_absent():
    run_js(r'''
W.stage=1;W.recoveredJob='jobA';W.recoveryMsg='Проверка отправлена.';
press(button(recovery()));assert.deepEqual(navigation,[['runs'],['job','jobA']]);
''')
