"""Path editing on the mock screen does not contact the device."""
from test_mode_regressions_js import run_js


def test_bends_insert_on_nearest_segment_then_remove():
    run_js(["steptools.js"], r"""
const size={width:180,height:360};
const args={x1:.5,y1:.9,x2:.5,y2:.1};
for(const p of [[.25,.5],[.4,.75],[.4,.25]]) assert.equal(recToggleBend(args,p,size),'');
assert.deepEqual(args.path,[[.4,.75],[.25,.5],[.4,.25]]);
for(const p of [[.27,.51],[.4,.75],[.4,.25]]) assert.equal(recToggleBend(args,p,size),'');
assert.deepEqual(args,{x1:.5,y1:.9,x2:.5,y2:.1});
assert.equal(recToggleBend(args,[.5,.1],size),'gesture.short');
args.path=Array.from({length:16},(_,i)=>[.1,i/16]);
assert.equal(recToggleBend(args,[.8,.4],size),'gesture.full');
assert.equal(args.path.length,16);
assert.equal(recToggleBend(args,[.1,.5],size),'');
assert.equal(args.path.length,15);
const loop={x1:.4,y1:.8,x2:.4,y2:.8,path:[[.7,.1]]};
assert.equal(recToggleBend(loop,[.7,.1],size),'gesture.loop');
assert.equal(loop.path.length,1);
""",setup_code="const REC={};")


def test_touch_edits_draft_only_and_drag_replaces_path():
    run_js(["steptools.js"], r"""
const step={id:1,kind:'swipe',args:{x1:.5,y1:.9,x2:.5,y2:.1,duration:.4}};
const original=JSON.stringify(step);
let saves=0;
recFind=()=>step;recIcon=()=>'';modalSheet=()=>{};recRender=()=>{};recSave=()=>saves++;
act=()=>assert.fail('preview must not control the phone');
recDrawSwipe(1);
const pad=node('gesturePad'),apply=node('gestureApply');
pad.setPointerCapture=()=>{};
pad.getBoundingClientRect=()=>({left:10,top:15,width:180,height:360});
const at=(x,y)=>({clientX:10+x*180,clientY:15+y*360,pointerId:1,isPrimary:true,button:0,preventDefault(){}});
const click=(x,y)=>{pad.onpointerdown(at(x,y));pad.onpointerup(at(x,y));};
click(.25,.5);
assert.ok(pad.innerHTML.includes('g-bend'));
assert.equal(JSON.stringify(step),original);
node('gestureUndo').onclick();
assert.ok(!pad.innerHTML.includes('g-bend'));
click(.25,.5);
node('gestureLine').onclick();
assert.ok(!pad.innerHTML.includes('g-bend'));
pad.onpointerdown(at(.4,.1));pad.onpointercancel(at(.4,.1));
assert.ok(!pad.innerHTML.includes('g-bend'));
click(.25,.5);apply.onclick();
assert.deepEqual(step.args.path,[[.25,.5]]);
assert.equal(saves,1);
recDrawSwipe(1);
click(.25,.5);
assert.equal(JSON.stringify(step.args.path),'[[0.25,0.5]]');
simplifySwipePath=()=>[[.7,.35]];
pad.onpointerdown(at(.6,.9));pad.onpointermove(at(.7,.35));pad.onpointerup(at(.55,.1));
apply.onclick();
assert.deepEqual(step.args,{x1:.6,y1:.9,x2:.55,y2:.1,duration:.4,path:[[.7,.35]]});
assert.equal(saves,2);
""",setup_code="const REC={};")
