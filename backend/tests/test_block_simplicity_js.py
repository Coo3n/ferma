"""Operator interactions with nested conditions and loops."""
from test_mode_regressions_js import run_js


FILES = ["recorder.js", "blocks.js"]


def test_manual_insertion_then_else_break_and_explicit_return_to_end():
    run_js(FILES, r"""
const repeat={id:1,kind:'until',args:{tries:3},any:['text="Каталог"']};
const tail={id:2,kind:'screenshot',args:{}};
REC.steps=[repeat,tail]; REC.nextId=3; REC.on=true; REC.fold=new Set([1]);
let open=0;
recLibOpen=()=>open++; recRender=()=>recBlocksFix(); recSave=()=>{};
recStepUid=()=>String(REC.nextId);
recBlockEnter(1);
assert.equal(open,1); assert.equal(REC.fold.has(1),false);
assert.equal(blockCursorOwner(),repeat);
const check=recPush({kind:'if_seen',args:{timeout:5},any:['text="Цена"']});
assert.equal(blockCursorOwner(),check);
const found=recPush({kind:'screenshot',args:{}});
assert.equal(found.parent,check.id);
recIfSeenElse(check.id);
const other=blockPairOther(check);
assert.equal(other.parent,repeat.id); assert.equal(blockCursorOwner(),other);
assert.equal(recAddCtx().inLoop,true);
const leave=recPush({kind:'break',args:{}});
assert.equal(leave.parent,other.id); assert.equal(blockCursorOwner(),other);
recBlockExit();
assert.equal(recAddCtx().inLoop,false); assert.equal(REC.on,true);
const last=recPush({kind:'screenshot',args:{}});
assert.equal(last.parent,null);
assert.deepEqual(REC.steps,[repeat,check,found,other,leave,tail,last]);
assert.equal(blockPayloadArgs(repeat).span,4);
assert.equal(blockPayloadArgs(check).span,1); assert.equal(blockPayloadArgs(other).span,1);
""")


def test_empty_row_respects_fold_and_selection_does_not_wrap_or_steal_recording():
    run_js(FILES, r"""
const head={id:1,kind:'loop',args:{times:3}};
const nested={id:2,parent:1,kind:'if_seen',args:{},any:[]};
REC.steps=[head,nested]; REC.insertAfter=1; REC.sel=new Set([1]); REC.fold=new Set([1]);
assert.equal(blockEmptyRow(nested),'');
recBlockEnter(2);
assert.equal(REC.insertAfter,1); assert.equal(REC.fold.has(1),true);
assert.equal(REC.sel.size,1);
REC.sel.clear(); REC.fold.clear();
assert.ok(blockEmptyRow(nested).includes('recBlockEnter(2)'));
""")


def test_typed_target_survives_changes_and_is_committed_only_once():
    run_js(FILES, r"""
const head={id:1,kind:'until',args:{tries:5},any:[]};
REC.steps=[head]; recRender=()=>{};recSave=()=>{};
$('untilKind1').value='textContains'; $('untilVal1').value='Термос "HITT"';
blockTargetDraft(1);
recBlockSet(1,'tries',3);
assert.equal(head.any.length,0);
assert.ok(blockFeatsEditor(head,null).includes('Термос "HITT"'));
recUntilAdd(1); recUntilAdd(1);
assert.equal(head.any.length,1);
assert.equal(blockTarget(head),'«Термос "HITT"»');
recUntilDrop(1,0);
assert.ok(!blockFeatsEditor(head,null).includes('Термос "HITT"'));
""")


def test_converting_wb_click_to_condition_does_not_use_shared_card_id_as_alternative():
    run_js(FILES, r"""
const click={id:5,kind:'click',selector:{args:'resourceId="wb:id/card"'},
    alts:[{call:'click',matches:1,args:'text="Термос HITT"'}]};
assert.deepEqual(blockClickFeatures(click),['text="Термос HITT"']);
const reverse={...click,selector:click.alts[0],or:[click.selector.args]};
assert.deepEqual(blockClickFeatures(reverse),['text="Термос HITT"']);
""")


def test_cursor_tracks_current_block_outside_scrolled_or_collapsed_rows():
    run_js(FILES, r"""
const head={id:1,kind:'loop',args:{times:3}};
const nested={id:2,parent:1,kind:'if_seen',args:{},any:[]};
const child={id:3,parent:2,kind:'screenshot',args:{}};
const footer={}, add={parentElement:footer, before(node){footer.panel=node}};
document.createElement=()=>({firstElementChild:{},remove(){delete footer.panel}});
window.$=id=>id==='btnRecAdd'?add:id==='blockCursor'?footer.panel:null;
window.t=(key,args)=>args?.n || key;
REC.steps=[head,nested,child]; REC.insertAfter=3; REC.fold=new Set([1]);
blockCursorSync();
assert.equal(footer.panel.firstElementChild.textContent,2);
assert.ok(footer.panel.innerHTML.includes('recBlockExit()'));
const panel=footer.panel;
REC.insertAfter=1;
blockCursorSync();
assert.equal(footer.panel,panel);
assert.equal(footer.panel.firstElementChild.textContent,1);
recRender=blockCursorSync;
recBlockExit();
assert.equal(footer.panel,undefined);
""")
