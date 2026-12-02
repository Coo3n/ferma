"""Native touch scroll must not become a selection gesture; cancellation is atomic."""
from test_mode_regressions_js import run_js


def test_touch_scroll_never_arms_selection_or_drag_even_over_selected_row():
    run_js(['recorder.js'], r"""
let marquees=0,drags=0;recMarquee=()=>marquees++;recDragArm=()=>drags++;
const target={closest:selector=>selector==='.rs.sel[data-id]'?{}:null};
recListMarquee({button:0,pointerType:'touch',target});
assert.equal(marquees,0);assert.equal(drags,0,'touch scrolling selected row must remain native');
target.closest=()=>null;recListMarquee({button:0,pointerType:'touch',target});assert.equal(marquees,0);
recListMarquee({button:0,pointerType:'mouse',target});assert.equal(marquees,1,'mouse marquee remains available');
""")


def test_pointer_cancel_cleans_rectangle_and_listeners_without_committing_selection():
    run_js(['recorder.js'], r"""
const handlers=new Map(),classes=new Set();let removed=0,renders=0,highlight=false;
window.addEventListener=(name,fn)=>handlers.set(name,fn);window.removeEventListener=name=>handlers.delete(name);
document.createElement=()=>({className:'',style:{},remove(){removed++}});
document.body={appendChild(){},classList:{add:k=>classes.add(k),remove:k=>classes.delete(k)}};
recRender=()=>renders++;REC.sel=new Set([9]);
const row={dataset:{id:'2'},getBoundingClientRect:()=>({left:0,top:0,right:100,bottom:100}),classList:{toggle:(k,on)=>highlight=on}};
recMarquee({clientX:0,clientY:0,pointerId:4},{},()=>[row]);
handlers.get('pointermove')({clientX:20,clientY:20,pointerId:4});
assert.equal(classes.has('marqueeing'),true);assert.equal(highlight,true);
assert.equal(typeof handlers.get('pointercancel'),'function');
handlers.get('pointercancel')({pointerId:5});assert.equal(classes.has('marqueeing'),true,'other pointer cannot cancel owner');
handlers.get('pointercancel')({pointerId:4});
assert.equal(removed,1);assert.equal(highlight,false);assert.equal(classes.has('marqueeing'),false);
assert.equal(handlers.size,0);assert.deepEqual([...REC.sel],[9]);assert.equal(renders,0);
""")
