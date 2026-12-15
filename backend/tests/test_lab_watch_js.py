from pathlib import Path
import subprocess

from _node import require_node


def test_background_evidence_is_scoped_dated_and_never_replaces_a_live_failure():
    js=Path(__file__).resolve().parents[2]/'frontend/js/lab-watch.js'
    script=r"""
const vm=require('vm'),fs=require('fs'),assert=require('assert/strict');
const ctx={window:{}};
vm.runInNewContext(fs.readFileSync(process.argv[1],'utf8'),ctx);
const w=ctx.window.labWatch;
const d={serial:'one',lab_only:true};
const state={settings:{minutes:15},history:[{at:123456,devices:{
    one:{status:'measured',issues:['temperature'],report:{adb_shell_root:true,su_present:true}}
}}]};
const prior=w.observation(d,state);
assert(prior.stamp);assert(prior.report.adb_shell_root);
assert(w.describe(prior.recorded).includes('температуры'));
const manual=w.observation(d,state,{status:'measured',report:{adb_shell_root:false}});
assert.equal(manual.stamp,'');assert.equal(manual.report.adb_shell_root,false);
assert.equal(w.observation(d,state,{status:'error'}).report,null);
assert.equal(w.observation({...d,lab_only:false},state).report,null);
assert.equal(w.observation({...d,serial:'other'},state).report,null);
state.settings.minutes=0;assert.equal(w.observation(d,state).report,null);
"""
    subprocess.run([require_node(),'-e',script,str(js)],check=True,timeout=10)



def test_history_distinguishes_confirmed_drift_from_recovery_and_busy():
    js=Path(__file__).resolve().parents[2]/'frontend/js/lab-watch.js'
    script=r"""
const vm=require('vm'),fs=require('fs'),assert=require('assert/strict');
const ctx={window:{},t:(k,v)=>k+' '+(v?.event||v?.n||''),esc:String};
vm.runInNewContext(fs.readFileSync(process.argv[1],'utf8'),ctx);
const w=ctx.window.labWatch;
assert.equal(w.attention({status:'busy'}),false);
assert.equal(w.attention({status:'measured',issues:['back_online']}),false);
assert.equal(w.attention({status:'offline'}),true);
assert.equal(w.attention({status:'measured',confirmed:['su_present']}),true);
const alert={status:'measured',confirmed:['adb_shell_root'],report:{adb_shell_root:true}};
assert(w.describe(alert).includes('watch.confirmed watch.adb_root'));
const panel={querySelector:()=>null};
const data={settings:{minutes:15},history:[{at:123456,devices:{one:alert}}]};
w.history(panel,{serial:'one',lab_only:true},data);
assert(panel.innerHTML.includes('watch.root_hint'));
assert(!panel.innerHTML.includes('watch.oom_total'));
data.history[0].devices.one={issues:['oom'],oom_delta:7};
w.history(panel,{serial:'one',lab_only:true},data);
assert(panel.innerHTML.includes('watch.oom 7'));
assert(panel.innerHTML.includes('watch.oom_hint'));
const show=(status,reason,outcome,issues=[])=>{
    const row={status,issues,retry:{reason,outcome}};
    data.history[0].devices.one=row;
    w.history(panel,{serial:'one',lab_only:true},data);
    assert.equal(panel.innerHTML.match(/<li>/g).length,1);
    return panel.innerHTML;
};
const recovered=show('measured','reconnected','recovered');
assert(recovered.includes('watch.retry_ok Изменилось подключение'));
assert(recovered.includes('watch.retry_summary'));
assert(!w.attention(data.history[0].devices.one));
const hot=show('measured','error','recovered',['temperature']);
assert(hot.includes('watch.retry_ok Ошибка чтения') && hot.includes('lab-watch-alert'));
assert(!hot.includes('watch.retry_summary'));
const failed=show('error','partial','failed');
assert(failed.includes('watch.retry_failed Неполный замер') && failed.includes('watch.network_hint'));
const skipped=show('busy','error','skipped');
assert(skipped.includes('watch.retry_skipped Ошибка чтения') && skipped.includes('Телефон занят'));
assert(!skipped.includes('lab-watch-alert'));
"""
    subprocess.run([require_node(),'-e',script,str(js)],check=True,timeout=10)
