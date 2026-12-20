"""Transfers are atomic and retain block topology and recipe metadata."""
from test_story_editor_js import run

SETUP = r"""
const a={id:'a',title:'Поиск'}, b={id:'b',title:'Карточка'};
const key=(id,stage,parent)=>({id,uid:'uid'+id,kind:'key',args:{name:'back'},stage,parent});
const order=()=>REC.steps.map(s=>s.id);
const phases=()=>stageUnits().map(g=>g.meta?.id);
"""


def test_drag_and_arrow_adopt_destination_without_phantom_stages():
    run(SETUP + r"""
REC.steps=[key(1,a),key(2,a),key(3,b),key(4,b)];
assert(recMovePack([recFind(1)],4,true));
assert.deepEqual(order(),[2,3,1,4]);
assert.deepEqual(phases(),['a','b']);
assert.equal(recPayload({}).steps[2].stage.title,'Карточка');
recMove(3,-1);
assert.deepEqual(order(),[3,2,1,4]);
assert.deepEqual(phases(),['a','b']);
assert.equal(recFind(3).stage.title,'Поиск');
assert.equal(recMovePack([recFind(1)],77,true),false);
assert.deepEqual(order(),[3,2,1,4]);
REC.steps.push(key(5));
assert(recMovePack([recFind(3)],5,true));
assert.equal(recFind(3).stage,undefined);
""")


def test_selecting_header_moves_both_branches_to_start_or_end_outside_loop():
    run(SETUP + r"""
REC.steps=[key(1,a),{id:2,kind:'if_seen',args:{pair_id:'pair'},stage:a,any:['text="Yes"']},
  key(3,a,2),{id:4,kind:'if_seen',args:{pair_id:'pair',otherwise:true},stage:a},
  key(5,a,4), {id:6,kind:'loop',args:{times:3},stage:b},key(7,b,6)];
assert.equal(stageSelection([3]).length,0);
const both=stageSelection([4]);
assert.deepEqual(both.map(s=>s.id),[2,3,4,5]);
assert(stageTransfer(both,stageUnits()[1],false));recBlocksFix();
assert.deepEqual(order(),[1,6,7,2,3,4,5]);
assert.equal(recFind(2).parent,null);
assert.equal(recFind(5).parent,4);
assert.equal(blockPairOther(recFind(2)).id,4);
assert.equal(recPayload({}).steps[1].args.span,1);
assert(both.every(s=>s.stage.id==='b'));
assert(stageTransfer(both,stageUnits()[0],true));recBlocksFix();
assert.deepEqual(order(),[2,3,4,5,1,6,7]);
assert.deepEqual(phases(),['a','b']);
""")


def test_targeting_nested_row_adopts_its_root_and_preserves_old_stage_on_failure():
    run(SETUP + r"""
REC.steps=[key(1,a),{id:2,kind:'loop',args:{times:2},stage:b},key(3,undefined,2)];
assert(recMovePack([recFind(1)],3,true));
assert.equal(recFind(1).parent,2);
assert.equal(recFind(1).stage.id,'b');
REC.steps=[key(1,a),{id:2,kind:'if_seen',args:{pair_id:'pair'},stage:b,any:['text="Yes"']},
  key(3,b,2),{id:4,kind:'if_seen',args:{pair_id:'pair',otherwise:true},stage:b},key(5,b,4)];
assert(!recMovePack([recFind(1)],4,true));
assert.deepEqual(order(),[1,2,3,4,5]);
assert.equal(recFind(1).stage.id,'a');
""")


def test_stage_picker_accepts_scattered_steps_and_rejects_stale_input():
    run(SETUP + r"""
REC.steps=[key(1,a),key(2,a),key(3,a),key(4,b),key(5,b)];
const el={};
$=id=>el[id]??={focus(){},select(){}};
esc=String; openModal=()=>{}; stageFinish=()=>calls.push('finish');
toast=msg=>calls.push(msg);
REC.sel=new Set([3,1]);
$('stageTarget').value='1';
$('stagePosition').value='start';
stageGroup();
assert($('stageTitleBox').hidden);
assert.equal($('stageApply').textContent,'Перенести');
assert(!$('mBody').innerHTML.includes('value="new"'));
REC.steps.push(key(6,b));
$('stageApply').onclick();
assert.deepEqual([...calls],['stage.changed']);
assert.deepEqual(order(),[1,2,3,4,5,6]);
stageGroup();$('stageApply').onclick();
assert.deepEqual([...calls],['stage.changed','finish']);
assert.deepEqual(order(),[2,1,3,4,5,6]);
assert.deepEqual(phases(),['a','b']);
""")
