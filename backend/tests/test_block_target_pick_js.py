"""Branch selection, phone ownership and restoring loop values."""
from test_mode_regressions_js import run_js


def check(body):
    run_js(["recorder.js", "blocks.js"], r"""
const head={id:1,kind:'if_seen',args:{},any:['text="Before"']};
REC.steps=[head];
let release, calls=0, saves=0;
document.body={classList:{toggle(){}}};recRender=()=>{};recSave=()=>saves++;
recFeatText=x=>x;
const tap={type:'tap',x:.4,y:.4};
const dump={nodes:[{text:'HITT',resourceId:'shop:id/title',bounds:[0,0,1,1],target:0}]};
api=()=>{calls++;return new Promise(r=>release=r)};
""" + body)


def test_branch_double_tap_is_intercepted_and_common_id_cannot_match_other_products():
    check(r"""
recBlockPickToggle(1);
assert.ok(await recBlockPickTap({type:'long_tap'}));
assert.ok(await recBlockPickTap({type:'swipe'}));
const pending=recBlockPickTap(tap);
assert.ok(await recBlockPickTap(tap));
assert.equal(calls,1);
release(dump);
assert.ok(await pending);
assert.deepEqual(head.any,['text="HITT"']);
assert.equal(REC.blockPick,null);assert.equal(saves,1);
""")


def test_newer_pick_owns_response_and_never_uses_old_dump():
    check(r"""
REC.dump=dump;
recBlockPickToggle(1);
const old=recBlockPickTap(tap), late=release;
recBlockPickToggle(1);recBlockPickToggle(1);
const fresh=recBlockPickTap(tap);
late(dump);await old;
assert.equal(REC.blockPick,1);
release(null);await fresh;
api=async()=>{throw Error('offline')};
recBlockPickToggle(1);await recBlockPickTap(tap);
assert.deepEqual(head.any,['text="Before"']);assert.equal(saves,0);
""")


def test_phone_replaced_or_manual_edit_while_inspecting():
    check(r"""
recBlockPickToggle(1);
const old=recBlockPickTap(tap);S.active='phone-b';release(dump);await old;
assert.deepEqual(head.any,['text="Before"']);
recBlockPickToggle(1);const next=recBlockPickTap(tap);
head.any=['text="edited"'];release(dump);await next;
assert.deepEqual(head.any,['text="edited"']);assert.equal(saves,0);
""")


def test_weak_branch_targets_and_underlying_windows_are_ignored():
    check(r"""
const hit={target:1,modalRoot:4,text:'13:34',textDynamic:true,resourceId:'app:id/a',idObfuscated:true};
assert.deepEqual(blockNodeFeatures([hit,{text:'Background'}],hit),[]);
const button={resourceId:'app:id/title'};
assert.deepEqual(blockNodeFeatures([button,{...button}],button),[]);
assert.deepEqual(blockNodeFeatures([button],button),['resourceId="app:id/title"']);
assert.deepEqual(blockNodeFeatures([],{text:'secret',password:true}),[]);
""")


def test_repeat_units_keep_the_number_and_pause_is_not_lost():
    check(r"""
head.kind='loop';head.args={times:4};
recBlockSet(1,'unit','minutes');assert.deepEqual(head.args,{minutes:4});
recBlockSet(1,'unit','times');assert.deepEqual(head.args,{times:4});
recBlockSet(1,'amount','10001');assert.equal(head.args.times,4);
recBlockSet(1,'pause_max','3');
assert.deepEqual(blockPayloadArgs(head),{span:0,times:4,pause_min:0,pause_max:3});
recBlockSet(1,'pause_min','5');assert.equal(head.args.pause_max,5);
recBlockSet(1,'pause_max','1');assert.equal(head.args.pause_min,1);
""")
