"""Capture tools create local, reviewable steps only."""
from pathlib import Path
import subprocess

from _node import require_node


def run_js(source):
    js = Path(__file__).resolve().parents[2] / "frontend/js/capture-tools.js"
    setup = "const assert=require('node:assert/strict');"
    subprocess.run([require_node(), "-e", setup + js.read_text() + source], check=True, timeout=15)


def test_gestures_keep_normalized_coordinates():
    run_js("""
const a={x:.5,y:.25},b={x:.46,y:.8};
assert.deepEqual(captureGesture(a,{x:.505,y:.25},.03),{kind:'tap',args:a});
assert.deepEqual(captureGesture(a,a,.8),{kind:'long_tap',args:{...a,duration:.8}});
assert.deepEqual(captureGesture(a,b,.356),{kind:'swipe',args:{x1:.5,y1:.25,x2:.46,y2:.8,duration:.36}});
assert.equal(captureGesture(a,b,100).args.duration,5);
""")


def test_matching_rejects_flat_photos_and_keeps_ambiguity():
    run_js("""
const a={aspect:2,rgb:[5,5,5,200,190,195,5,5,5]};
const b={aspect:2,rgb:[6,6,6,199,192,192,5,5,5]};
const flat={aspect:2,rgb:[255,0,0,255,0,0,255,0,0]};
assert.deepEqual(captureRank(flat,[flat]),[]);
assert.deepEqual(captureRank(a,[b,flat,a,a,{...a,aspect:.25}]).map(m=>m.i),[2,3,0]);
assert.equal(captureSimilarity(a,a),100);
assert.equal(captureSimilarity(a,{aspect:0,rgb:a.rgb}),0);
""")


def test_capture_does_not_interfere_with_live_recording_or_trial():
    run_js("""
const REC={};
assert(captureAvailable());
for (const key of ['on','teach','runOpen','runStarting','situationRuleEdit','situationSession','insertAfter']){
    REC[key]=true;
    assert.equal(captureAvailable(),false);
    delete REC[key];
}
REC.run={active:true};
assert.equal(captureAvailable(),false);
""")



def test_pick_target_on_snapshot_preserves_overlaps_and_misses():
    run_js("""
const nodes=[{bounds:[.1,.2,.9,.8]},{bounds:[.2,.3,.4,.4]},{bounds:[.1,.85,.9,.95]}];
assert.deepEqual(captureAt(nodes,.33,.32).map(r=>r.i),[1,0]);
assert.deepEqual(captureAt(nodes,.6,.87).map(r=>r.i),[2]);
assert.deepEqual(captureAt(nodes,.02,.02),[]);
assert.equal(captureThumbnail({hidden:true},nodes[0].bounds),null);
const args=[];
global.document={createElement:()=>({setAttribute(){},getContext:()=>({drawImage:(...a)=>args.push(a)})})};
const image={naturalWidth:400,naturalHeight:800};
const thumb=captureThumbnail(image,[.25,.25,.75,.75]);
assert.deepEqual(args[0].slice(0,5),[image,100,200,200,400]);
assert.equal(thumb.width,112);
assert.equal(thumb.height,80);
""")
