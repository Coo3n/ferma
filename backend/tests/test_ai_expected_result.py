"""The wizard's final UI condition is a real, versioned recorder wait."""
import json
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

from _node import require_node
from farm import context
from farm.context import DeviceContext, StepFailed
from farm.recorder import codegen, steps
from farm import versions

JS = Path(__file__).resolve().parents[2] / "frontend/js/ai-wizard.js"
SCRIPT = r"""
const fs=require('fs'),vm=require('vm'),assert=require('assert');
let network=0;
const c={t:k=>k,esc:String,api:()=>{network++;throw Error('unexpected request')},document:{querySelector:()=>null}};
vm.createContext(c);vm.runInContext(fs.readFileSync(process.argv[1],'utf8')+`
 aiRender=()=>{};aiRefreshHead=()=>{};
 this.f={W,aiExpectedRead,aiExpectedInput,aiExpectedError,aiExpectedStatus,aiExpectedEditor,aiChange,aiSave,aiInput,aiSelectPhone,
   aiOutcomeCandidates,aiOutcomeApply};`,c);
const {W,...f}=c.f, clone=x=>JSON.parse(JSON.stringify(x));
const launch={kind:'launch_app',args:{package:'com.example.own'}};
(async()=>{
 Object.assign(W,{open:true,steps:[launch],saved:true,dirty:false,version:'v1',expectedForm:null});
 f.aiExpectedInput('text','Готово "✓"');
 assert(W.dirty);assert.equal(W.version,null);assert.equal(W.steps.length,2);
 assert.equal(f.aiExpectedRead(W.steps).package,'com.example.own');
 const first=clone(W.steps);
 W.dirty=false;W.version='v2';f.aiExpectedInput('text','Публикация сохранена');
 assert(W.dirty);assert.equal(W.version,null);assert.equal(W.steps.length,2,'editing duplicated the final wait');
 const saved=clone(W.steps);
 // Reopening the stored standard schema recognises the same condition.
 W.steps=clone(saved);W.expectedForm=null;f.aiExpectedInput('text','Публикация сохранена');
 assert.equal(W.steps.length,2);
 W.dirty=false;W.version='v3';W.serial='phoneA';
 const run={status:'passed',version:'v3',serial:'phoneA',is_current:true,partial_run:false,review_required:false,
   operator_actions:[],review_flags:[],timeline:[{i:1,status:'ok'}],
   expected_outcome:{scope:'screen',state:'confirmed'}};
 assert.equal(f.aiExpectedStatus(run).kind,'ok');
 assert.notEqual(f.aiExpectedStatus({...run,expected_outcome:undefined}).kind,'ok','timeline alone does not prove final screen');
 assert.notEqual(f.aiExpectedStatus({...run,expected_outcome:{scope:'screen',state:'not_confirmed'}}).kind,'ok');
 assert(f.aiExpectedStatus({...run,trial_finalizing:true,expected_outcome:{scope:'screen',state:'not_confirmed'}}).text.includes('Сохраняем'),
   'a terminal response during finalization must not look like a settled failure');
 assert.notEqual(f.aiExpectedStatus({...run,timeline:[]}).kind,'ok','early finish is not proof');
 assert.notEqual(f.aiExpectedStatus({...run,operator_actions:[{decision:'skip'}]}).kind,'ok');
 assert.notEqual(f.aiExpectedStatus({...run,timeline:[{i:1,status:'skipped'}]}).kind,'ok');
 assert.equal(f.aiExpectedStatus({...run,status:'failed',timeline:[{i:1,status:'failed'}]}).kind,'bad');
 f.aiSelectPhone('phoneB');assert.notEqual(f.aiExpectedStatus(run).kind,'ok','phone B inherited A evidence');
 f.aiSelectPhone('phoneA');
 f.aiExpectedInput('text','Другой результат');
 assert.notEqual(f.aiExpectedStatus(run).kind,'ok','edited condition reused old evidence');
 f.aiExpectedInput('package','');assert(f.aiExpectedError());
 assert.equal(await f.aiSave(false),false);assert.equal(network,0,'invalid condition was saved');
 f.aiExpectedInput('text','');assert.equal(W.steps.length,1,'clearing text must remove only its condition');
 W.steps=[launch];W.expectedForm=null;
 f.aiExpectedInput('text','Готово');
 let editor=f.aiExpectedEditor();
 assert(editor.includes('Что должно появиться в конце?'));
 assert(editor.includes('data-in="expectedAppChoice"'),'known app should be selected, not typed as a package');
 assert(!editor.includes('data-in="expectedApp"'),'one known app should not require technical input');
 f.aiChange({target:{dataset:{in:'expectedAppChoice'},value:'__custom__'}});
 assert(f.aiExpectedError(),'custom app needs an explicit package');
 assert(f.aiExpectedEditor().includes('data-in="expectedApp"'));
 f.aiExpectedInput('package','com.example.other');
 assert.equal(f.aiExpectedRead(W.steps).package,'com.example.other');
 f.aiChange({target:{dataset:{in:'expectedAppChoice'},value:'com.example.own'}});
 assert.equal(f.aiExpectedRead(W.steps).package,'com.example.own');
 assert(!f.aiExpectedEditor().includes('data-in="expectedApp"'));
 W.steps=[launch,{kind:'launch_app',args:{package:'com.example.second'}}];W.expectedForm=null;
 f.aiExpectedInput('text','Успех');
 editor=f.aiExpectedEditor();
 assert(editor.includes('com.example.own') && editor.includes('com.example.second'));
 const screen=[
   {text:'Готово',package:'com.example.own',textDynamic:false},
   {text:'Готово',package:'com.example.own',textDynamic:false},
   {text:'12:41',package:'com.example.own',textDynamic:true},
   {text:'Уведомления',package:'com.android.systemui',textDynamic:false},
 ];
 assert.deepEqual(clone(f.aiOutcomeCandidates(screen)),[{text:'Готово',package:'com.example.own'}]);
 assert.deepEqual(clone(f.aiOutcomeCandidates([...screen,{text:'Пароль',package:'com.example.own',password:true}])),[],
   'password input must suppress suggestions from the entire screen');
 assert.deepEqual(clone(f.aiOutcomeCandidates([...screen,{focused:true,hint:'Код подтверждения'}])),[],
   'secret input must suppress suggestions from the entire screen');
 W.steps=[launch];W.expectedForm=null;W.dirty=false;W.version='v4';
 f.aiOutcomeApply({text:'Готово',package:'com.example.own'});
 assert.equal(f.aiExpectedRead(W.steps).text,'Готово');
 assert.equal(W.version,null,'suggestion is a new unverified version');
 // An arbitrary user assertion is preserved, not silently adopted/replaced.
 const custom={kind:'wait',args:{timeout:45,on_fail:'fail'},any:['resourceId="com.example.own:id/receipt"']};
 W.steps=[launch,custom];W.expectedForm=null;f.aiExpectedInput('text','Публикация сохранена');
 assert.equal(W.steps.length,3);assert.deepEqual(clone(W.steps[1]),custom);
 // An unrelated edit must not erase an unfinished condition and unblock Save.
 W.steps=[{kind:'type',args:{value:'before'}}];W.expectedForm=null;
 f.aiExpectedInput('text','Receipt posted');assert(f.aiExpectedError());
 f.aiInput({target:{dataset:{in:'st0',actInput:'text',i:'0'},value:'after'}});
 assert.equal(W.expectedForm.text,'Receipt posted');assert(f.aiExpectedError());
 assert.equal(await f.aiSave(false),false);assert.equal(network,0);
 // The same rule applies to an existing condition whose app was cleared.
 W.steps=clone(saved);W.steps.unshift({kind:'type',args:{value:'before'}});W.expectedForm=null;
 f.aiExpectedInput('package','');f.aiInput({target:{dataset:{in:'st0',actInput:'text',i:'0'},value:'after'}});
 assert.equal(W.expectedForm.package,'');assert(f.aiExpectedError());
 process.stdout.write(JSON.stringify({first,saved}));
})().catch(e=>{console.error(e);process.exit(1)});
"""


@pytest.fixture(scope="module")
def wizard_recipe():
    result = subprocess.run([require_node(), "-e", SCRIPT, str(JS)], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout)


def test_expected_condition_changes_saved_version(wizard_recipe):
    first = steps.normalize_steps(wizard_recipe["first"])
    saved = steps.normalize_steps(wizard_recipe["saved"])
    assert versions.version_of(first) != versions.version_of(saved)
    assert saved[-1]["args"] == {"timeout": 20, "on_fail": "fail"}
    assert saved[-1]["any"] == ['text="Публикация сохранена", packageName="com.example.own"']


@pytest.mark.parametrize("visible", [True, False], ids=["result-present", "result-absent"])
def test_expected_condition_runs_as_strict_wait(wizard_recipe, monkeypatch, visible):
    final = steps.normalize_step(wizard_recipe["saved"][-1])
    source = codegen.render({"name": "Тест", "watch_popups": False, "human": False}, {}, [final])
    # A deterministic clock avoids waiting twenty real seconds or touching a phone.
    ticks = iter(range(0, 1000, 5))
    monkeypatch.setattr(context, "time", SimpleNamespace(time=lambda: next(ticks)))
    seen = []

    class Screen(DeviceContext):
        def __init__(self): pass
        def log(self, message): pass
        def check_cancel(self): pass
        def exists(self, timeout=0, **selector):
            seen.append(selector)
            assert selector == {"text": "Публикация сохранена", "packageName": "com.example.own"}
            return visible
        def fail(self, message, miss=""): raise StepFailed(message)

    namespace = {}
    exec(compile(source, "<expected-result>", "exec"), namespace)
    if visible:
        namespace["run"](Screen())
    else:
        with pytest.raises(StepFailed, match="Публикация сохранена"):
            namespace["run"](Screen())
    assert seen
