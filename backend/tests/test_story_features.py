import json
import subprocess
from pathlib import Path

import pytest
from fastapi import HTTPException
from _node import require_node
from farm.api import ai
from farm.vlm import client, settings


def test_ai_board(monkeypatch):
    cfg = settings.Settings(url="https://model.invalid/v1", model="demo", key="private")
    monkeypatch.setattr(settings, "get", lambda: cfg)
    request = dict(url=cfg.url, model=cfg.model, text="Мой день", kind="video", mode="board")
    rows = [dict(shot="Общий план", line="Начало", seconds=5)] * 3
    monkeypatch.setattr(client, "chat", lambda messages, cfg: json.dumps(rows))
    assert ai.story_text(request) == {"rows": rows}
    for bad in ["hello", "null", "[]", json.dumps([dict(rows[0], seconds=-1)] * 3)]:
        monkeypatch.setattr(client, "chat", lambda messages, cfg: bad)
        with pytest.raises(HTTPException) as error:
            ai.story_text(request)
        assert error.value.status_code == 502


def test_storyboard_fork_recovery():
    script = r"""
const assert=require('node:assert/strict'),fs=require('fs'),vm=require('vm');
let uid=0;
const ctx={window:{},recStepUid:()=>String(++uid),REC:{nextId:1}};
for(const name of ['storyboard','repair','fork-builder']){
    vm.runInNewContext(fs.readFileSync(process.argv[1]+'/'+name+'.js','utf8'),ctx);
}
for (const kind of ['video','album','post']){
    const rows=ctx.boardGenerate(kind,'Лето');
    assert.equal(rows[0].line,'Лето');
    assert.equal(ctx.boardRead({topic:'Лето',rows}).rows.length,5);
}
const steps=ctx.forkBuild('text','Я "тут"',[['pause','back'],['stop']]);
assert.equal(steps[0].args.pair_id,steps[3].args.pair_id);
assert.equal(steps[1].parent,steps[0].id);
assert.equal(steps[4].parent,steps[3].id);
assert.equal(steps[3].args.otherwise,true);
assert.equal(ctx.forkBuild('text','X',[['done','pause'],['stop']]).length,0);
const old={selector:'resourceId="app:id/old"',texts:['Далее']};
const node={text:'Далее',selectors:[{args:'resourceId="app:id/new"',call:'click',matches:1}]};
const suggest=list=>ctx.repairProposal(old,list,list);
assert.equal(suggest([node]),node);
assert.equal(suggest([node,{...node}]),null);
node.selectors[0].dynamic=true;
assert.equal(suggest([node]),null);
node.selectors[0].dynamic=false;
node.selectors[0].args='resourceId="other:id/next"';
assert.equal(suggest([node]),null);
"""
    js = Path(__file__).resolve().parents[2] / "frontend/js"
    subprocess.run([require_node(), "-e", script, str(js)], check=True, timeout=15)
