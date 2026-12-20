from pathlib import Path
import subprocess
import time

from _node import require_node
from farm.api import lab_watch


def test_summary_uses_latest_sample_only_and_expires(monkeypatch):
    state = {"settings": {"minutes": 5}, "history": [
        {"at": int(time.time()), "devices": {
            "a": {"status": "measured", "issues": ["su_present"],
                  "report": {"su_present": True, "extra": "details"}},
            "b": {"status": "measured"}, "c": {"status": "offline"}}},
        {"at": 1, "devices": {"b": {"status": "error"}}}]}
    monkeypatch.setattr(lab_watch.watch, "snapshot", lambda: state)
    summary = lab_watch.watch_summary()
    assert set(summary["devices"]) == {"a", "c"}
    assert summary["devices"]["a"]["report"] == {"su_present": True, "adb_shell_root": None}
    assert 0 < summary["valid_for"] <= 390
    state["settings"]["minutes"] = 0
    assert not lab_watch.watch_summary()["devices"]
    state["settings"]["minutes"] = 5
    state["history"][0]["at"] -= 400
    assert not lab_watch.watch_summary()["devices"]


def test_alerts_scoped_searchable_and_race_safe():
    js = Path(__file__).resolve().parents[2] / "frontend/js"
    script = r"""
const assert=require('node:assert/strict'), vm=require('vm'), fs=require('fs');
let calls=0,selected,resolve;
const data={valid_for:80,devices:{a:{issues:['temperature']},b:{status:'offline'},c:{issues:['back_online']}}};
const ctx={S:{devices:[]},esc:s=>s.replaceAll('<','&lt;'),t:s=>s,closeModal(){},phoneCenterOpen(...a){selected=JSON.parse(JSON.stringify(a))},
           syncAlertBadge(){},api:async()=>{calls++;return data}};
ctx.window=ctx;
for(const name of ['lab-watch','lab-alerts'])
    vm.runInNewContext(fs.readFileSync(process.argv[1]+'/'+name+'.js','utf8'),ctx);
(async()=>{
    const w=ctx.labAlerts;
    await w.refresh();assert.equal(calls,0);
    ctx.S.devices=[{serial:'a',name:'<Test>',lab_only:true},{serial:'b'},{serial:'c',lab_only:true}];
    await w.refresh();await w.refresh();assert.equal(calls,1);
    assert.equal(w.count(),1);
    assert.match(w.html(['test']),/&lt;Test>/);
    assert.equal(w.html(['missing']),'');
    ctx.S.devices[1].lab_only=true;
    assert.equal(w.count(),2);
    w.open('');assert.deepEqual(selected,['lab',[],true]);
    w.open('a');assert.deepEqual(selected,['lab',['a'],false]);
    ctx.S.devices[1].lab_state_error=true;
    assert.equal(w.count(),1);
    ctx.api=()=>new Promise(r=>resolve=r);
    const old=w.refresh(true);
    ctx.api=async()=>({valid_for:60,devices:{}});
    await w.refresh(true);
    resolve(data);await old;
    assert.equal(w.count(),0);
    ctx.api=async()=>({...data,valid_for:0});
    await w.refresh(true);assert.equal(w.count(),0);
})().catch(err=>{console.error(err);process.exitCode=1});
"""
    subprocess.run([require_node(), "-e", script, str(js)], check=True, timeout=10)


def test_farm_routes_and_assets():
    import re
    from fastapi import FastAPI
    from farm.api import router

    app = FastAPI()
    app.include_router(router)
    paths = app.openapi()["paths"]
    assert {"/api/lab-watch/summary", "/api/ai/video-steps", "/api/lab-watch"} <= paths.keys()
    assert not {"/api/ai/story-text", "/api/ai/editorial-day", "/api/ai/cut/speech"} & paths.keys()
    front = Path(__file__).resolve().parents[2] / "frontend"
    assets = re.findall(r'(?:src|href)="((?:js|css)/[^"?]+)', (front / "index.html").read_text())
    assert "js/lab-alerts.js" in assets
    assert all((front / path).is_file() for path in assets)
