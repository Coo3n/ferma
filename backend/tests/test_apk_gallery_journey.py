"""Offline regressions for APK availability and late library/gallery responses."""
import subprocess
from pathlib import Path

import pytest
from _node import require_node
from farm import apklib, config
from farm.context import DeviceContext, StepFailed
from farm.control import facts

ROOT = Path(__file__).resolve().parents[2]


@pytest.mark.parametrize("when", ["before", "queued"])
def test_missing_apk_has_recovery_without_contacting_device(tmp_path, monkeypatch, when):
    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    package = "org.example.app"
    path = apklib.path_of(package)
    path.parent.mkdir()
    path.write_bytes(b"stub")
    apklib._save({package: {"name": "Example"}})
    calls = []
    monkeypatch.setattr(apklib.control, "install", lambda *a: calls.append(a) or "Success")
    if when == "before":
        path.unlink()
    else:
        class Slot:
            def acquire(self, **kw):
                path.unlink()
                return True

            def release(self):
                pass

        monkeypatch.setattr(apklib, "SLOTS", Slot())
    with pytest.raises(apklib.InstallFailed, match="загрузите APK"):
        apklib.install("OFFLINE_TEST_ONLY", package)
    assert calls == []


def test_missing_apk_recovery_reaches_scenario_failure(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    apklib._save({"org.example.app": {"name": "Example", "version_name": "1"}})
    monkeypatch.setattr(facts, "app_version", lambda *a: None)
    monkeypatch.setattr(apklib.control, "install", lambda *a: pytest.fail("must not contact device"))
    context = DeviceContext("OFFLINE_TEST_ONLY", logger=lambda message: None)
    with pytest.raises(StepFailed, match="загрузите APK заново в Сценарии → Приложения"):
        context.ensure_app("org.example.app")


def run_js(file, body):
    script = r"""
const fs=require('fs'),vm=require('vm'),assert=require('assert');
const ctx={console,document:{querySelectorAll:()=>[],activeElement:null},
  $:()=>null,toast:()=>{},loadScenarios:async()=>{},t:k=>k};
vm.createContext(ctx);
vm.runInContext(fs.readFileSync(process.argv[1],'utf8'),ctx);
function deferred(){let resolve,reject;const promise=new Promise((a,b)=>{resolve=a;reject=b});return {promise,resolve,reject};}
(async()=>{
""" + body + "\n})().catch(e=>{console.error(e);process.exit(1)});"
    result = subprocess.run([require_node(), "-e", script, str(ROOT / "frontend/js" / file)], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr


@pytest.mark.parametrize("file,state,load", [
    ("apklib.js", "APK_LIB", "apkList(true)"),
    ("gallery.js", "GALLERY", "galleryLoad()"),
])
@pytest.mark.parametrize("older", ["success", "error"])
def test_latest_library_response_wins(file, state, load, older):
    run_js(file, f"""
const first=deferred(),second=deferred();let count=0;
const messages=[];ctx.toast=message=>messages.push(message);
ctx.api=()=>++count===1?first.promise:second.promise;
const a=vm.runInContext('{load}',ctx),b=vm.runInContext('{load}',ctx);
second.resolve([{{key:'new'}}]);await b;
if ('{older}'==='error') first.reject(Error('obsolete error'));else first.resolve([{{key:'old'}}]);await a;
assert.equal(vm.runInContext('{state}.list[0].key',ctx),'new','late old response cannot replace fresh state');
assert.equal(vm.runInContext('{state}.error',ctx),'','late failure cannot mark fresh data as failed');
assert.deepEqual(messages,[]);
""")


def test_initial_apk_reader_receives_result_while_newer_refresh_is_pending():
    run_js("apklib.js", r"""
const first=deferred(),second=deferred();let count=0;
ctx.api=()=>++count===1?first.promise:second.promise;
const a=vm.runInContext('apkList()',ctx),b=vm.runInContext('apkList(true)',ctx);
first.resolve([{package:'org.example.app'}]);
const result=await a;
assert.deepEqual(result.map(app=>app.package),['org.example.app'],'initial app picker can map its successful response');
assert.equal(vm.runInContext('APK_LIB.list',ctx),null,'older request does not publish cache while newer request is pending');
second.resolve([{package:'org.example.new'}]);await b;
assert.equal(vm.runInContext('APK_LIB.list[0].package',ctx),'org.example.new');
""")


def test_gallery_add_invalidates_pending_catalog_before_refresh():
    run_js("gallery.js", r"""
const pending=new Map();
ctx.crypto=require('crypto');
ctx.sessionStorage={getItem:k=>pending.get(k)||null,setItem:(k,v)=>pending.set(k,v),removeItem:k=>pending.delete(k)};
const old=deferred(),scenarios=deferred();
ctx.api=async(path,options)=>options?.method==='POST'?{key:'copy'}:old.promise;
ctx.loadScenarios=()=>scenarios.promise;
vm.runInContext("GALLERY.list=[{key:'story'}];galleryRender=()=>{}",ctx);
const loading=vm.runInContext('galleryLoad()',ctx);
const adding=vm.runInContext("galleryAdd('story')",ctx);
await new Promise(r=>setImmediate(r));
old.resolve([{key:'story',added:false}]);await loading;
assert.equal(vm.runInContext('GALLERY.list[0].added',ctx),true,'old catalog must not re-enable Add after successful POST');
scenarios.reject(Error('offline'));await adding;
assert.equal(vm.runInContext('GALLERY.list[0].added_key',ctx),'copy');
""")
