"""Independent review: production JS in Node; API writes only to pytest tmp_path."""
import json
import subprocess
from pathlib import Path

from _node import require_node
from farm import config, scenarios
from farm.api import recorder

JS = Path(__file__).resolve().parents[2] / "frontend" / "js"


def run_js(body):
    setup = r"""
const fs=require('fs'),vm=require('vm'),assert=require('assert');
const ctx={console, document:{addEventListener(){},querySelector(){return null}},
  t:(k,p)=>k+JSON.stringify(p||{}),esc:String,toast(){},
  phrCount:()=>1,declOfNum:()=>'',S:{devices:[],hidden:new Set()}};
ctx.window=ctx;vm.createContext(ctx);
for(const name of ['recorder.js','blocks.js','ai-wizard.js'])
  vm.runInContext(fs.readFileSync(process.argv[1]+'/'+name,'utf8'),ctx);
ctx.assert=assert;
vm.runInContext(`W.open=true;aiRender=()=>{};aiRefreshHead=()=>{};aiLive=()=>{};
  aiSnapshot=async()=>{W.version='fixture-version';return {version:W.version}};aiRefreshRuns=async()=>{};aiPollStart=()=>{};aiPollStop=()=>{};`,ctx);
"""
    script = setup + "vm.runInContext(" + json.dumps(
        "(async()=>{" + body + "})().catch(e=>{console.error(e);throw e})"
    ) + ",ctx);"
    result = subprocess.run([require_node(), "-e", script, str(JS)], capture_output=True, text=True)
    assert result.returncode == 0, result.stdout + result.stderr
    return result.stdout


def test_ai_edit_save_recipe_backend_roundtrip(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "SCENARIOS_DIR", tmp_path)
    scenarios._cache.clear()
    payload = json.loads(run_js(r"""
const recipe={meta:{name:'Original',description:'Keep description',human:false,watch_popups:false,command:true},
 params:{message:{default:'hello',label:'Message'}},
 steps:[{kind:'loop',args:{times:2,span:2}},
 {kind:'chance',args:{percent:50,span:1}},
 {kind:'type',args:{value:'old',clear:true},param:'message'}]};
api=async(path,opts)=>opts ? (console.log(opts.body),{}) : recipe;
await aiLoad('review_contract');
aiInput({target:{dataset:{in:'st2',actInput:'text',i:'2'},value:'edited'}});
assert.equal(recipe.steps[2].args.value,'old','load must clone step args');
assert.equal(await aiSave(false),true);
"""))
    recorder.save_scenario(payload)
    loaded = recorder.recipe("review_contract")
    assert loaded["meta"] == payload["meta"]
    assert loaded["params"] == payload["params"]
    assert loaded["steps"][2]["args"] == {"value": "edited", "clear": True}
    assert loaded["steps"][2]["param"] == "message"
    assert [s["args"].get("span") for s in loaded["steps"]] == [2, 1, None]


def test_shared_labels_do_not_mutate_recipe():
    run_js(r"""
const steps=[{kind:'type',args:{value:'hello',clear:true}},
 {kind:'type',args:{text:'legacy'}},{kind:'launch_app',args:{package:'com.example.app'}},
 {kind:'sleep',args:{seconds:1,seconds_max:2}},
 {kind:'if_seen',args:{span:1,negate:true},any:['text="Continue"']},
 {kind:'chance',args:{percent:25,span:1}}];
const before=JSON.stringify(steps);
for(const s of steps) assert.equal(typeof aiStepLabel(s),'string');
assert.equal(JSON.stringify(steps),before);
assert.equal(aiStepLabel(steps[0]),recLabel(steps[0]));
assert.ok(aiStepLabel(steps[1]).includes('legacy'));
""")


def test_stage_navigation_keeps_pending_save_and_offline_run_blocked():
    run_js(r"""
W.steps=[{kind:'sleep',args:{seconds:1}}];W.key='review';W.saved=true;W.dirty=true;
let release,calls=0;api=()=>{calls++;return new Promise(r=>release=r)};
const saving=aiSave(false);
aiClick({target:{closest:()=>({dataset:{act:'stage',i:'2'}})}});
assert.equal(W.stage,2);assert.equal(W.busy.save,true);
assert.equal(await aiSave(false),false);assert.equal(calls,1);
release({});await saving;
W.serial='offline';S.devices=[{serial:'offline',online:false}];
let offlineCalls=0;aiCall=async()=>{offlineCalls++;throw Error('must not call API for offline phone')};
await aiRun(false);assert.equal(offlineCalls,0);assert.equal(W.runMsg,t('ai.phone_offline'));
S.devices=[{serial:'offline',online:true,busy_job:'other'}];
W.run={status:'queued'};W.busy.run=true;
assert.ok(aiStage2()[0].includes('ai.phone_queued'));
assert.match(aiStage2()[0],/data-act="run"[^>]*disabled/);
""")


def test_cancel_close_retains_unsaved_steps():
    run_js(r"""
W.open=true;W.steps=[{kind:'sleep',args:{seconds:1}}];W.dirty=true;
let prompts=0;confirm=()=>{prompts++;return false};
aiClose();assert.equal(prompts,1);assert.equal(W.open,true);assert.equal(W.dirty,true);
""")


def test_dirty_recipe_load_can_be_cancelled():
    run_js(r"""
W.open=true;W.key='unsaved';W.steps=[{kind:'type',args:{value:'user edit'}}];W.dirty=true;
let prompts=0;confirm=()=>{prompts++;return false};
api=async()=>({meta:{name:'Other'},steps:[{kind:'sleep',args:{seconds:1}}]});
await aiLoad('other');
assert.equal(W.key,'unsaved','loading another recipe discarded dirty edits without confirmation');
assert.equal(prompts,1);assert.equal(W.steps[0].args.value,'user edit');
""")
