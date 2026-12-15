"""Shot selection stays in the browser, including across draft reloads and reordering."""
import subprocess
from pathlib import Path

from _node import require_node


def test_shoot_mode_js():
    source = r"""
const assert=require("node:assert/strict"), fs=require("fs"), vm=require("vm");
const draft={kind:"video",profile:"",text:"",files:[],board:{topic:"Дом",rows:[]}};
const mem=new Map();
const nodes={boardRows:{children:[null,null]},boardShoot:{querySelector(){return null},scrollIntoView(){}},boardTotal:{}};
const ctx={STAGES:{draft},$:id=>nodes[id],recIcon:id=>id,esc:v=>v,confirm:()=>true,
    localStorage:{getItem:k=>mem.get(k),setItem:(k,v)=>mem.set(k,v)}};
for(const name of ["story-drafts","storyboard"])
    vm.runInNewContext(fs.readFileSync(process.argv[1]+"/"+name+".js","utf8"),ctx);
ctx.storySave=ctx.storyStore;
draft.board.rows=ctx.boardGenerate("video","Дом").slice(0,2);
assert.equal(ctx.boardNextShot(draft.board.rows),0);
ctx.boardTake(0);
ctx.boardTakeNote(0,0,"IMG_4.mov");
ctx.boardTake(0);
ctx.boardTakeNote(0,1,"IMG_5.mov");
ctx.boardBest(0,1);
assert.equal(ctx.boardNextShot(draft.board.rows),1);
assert.equal(ctx.storyRead("video").board.rows[0].best,2);
ctx.boardChange(0,1);
const loaded=ctx.storyRead("video").board;
assert.equal(loaded.rows[1].takes[1],"IMG_5.mov");
assert.equal(loaded.rows[1].best,2);
const list=ctx.boardCutList(loaded);
assert.match(list,/Кадр 2 · 3 с · Дубль 2\nIMG_5.mov/);
assert.match(list,/Дубль не выбран/);
assert.ok(!list.includes("IMG_4.mov"));
ctx.boardUndoTake(1);
assert.equal(draft.board.rows[1].best,0);
ctx.boardBest(1,0);
ctx.boardTake(0);ctx.boardBest(0,0);
assert.equal(ctx.boardNextShot(draft.board.rows),-1);
ctx.boardBest(1,0);
assert.equal(ctx.boardNextShot(draft.board.rows),1);
ctx.STAGES.pending=true;
ctx.boardTake(0);ctx.boardUndoTake(0);
assert.equal(draft.board.rows[0].takes.length,1);
assert.equal(draft.board.rows[0].best,1);
const old=ctx.boardRead({topic:"",rows:[{shot:"Привет",line:"Мир",seconds:3}]});
assert.equal(old.rows[0].shot,"Привет");
assert.equal(ctx.boardNextShot(old.rows),0);
assert.equal(ctx.boardTakes({takes:["one"],best:2}).best,0);
assert.equal(ctx.boardTakes({takes:["x".repeat(300)]}).takes[0].length,180);
ctx.boardShootRender({...draft,kind:"post"});
assert.equal(nodes.boardShoot.hidden,true);
"""
    js = Path(__file__).resolve().parents[2] / "frontend/js"
    subprocess.run([require_node(), "-e", source, str(js)], check=True, timeout=15)
