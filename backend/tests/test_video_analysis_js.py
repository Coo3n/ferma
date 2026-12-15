"""Step review and frame sampling contracts, independent of browser codecs."""
import subprocess
from pathlib import Path
from _node import require_node


def run_js(script):
    js = Path(__file__).resolve().parents[2] / "frontend/js/video-analysis.js"
    setup = "const assert=require('node:assert/strict');const t=key=>key;"
    subprocess.run([require_node(), "-e", setup + js.read_text() + script], check=True, timeout=15)


def test_touch_candidate_is_a_local_change():
    run_js("""
const prev=new Uint8ClampedArray(100*160*4), cur=prev.slice();
for(let x=45;x<55;x++)for(let y=75;y<85;y++)cur.fill(240,4*(y*100+x),4*(y*100+x)+4);
assert.deepEqual(videoTouch(prev,cur,100,160),{x:.5,y:.5});
assert.equal(videoTouch(cur,cur,100,160),null);
assert.equal(videoTouch(cur,prev,100,160),null);
assert.equal(videoTouch(prev,cur.fill(250),100,160),null);
""")


def test_frames_are_sorted_and_never_send_a_second_image_or_video():
    run_js("""
const all=Array.from({length:44},(_,t)=>({t,image:'frame'+t}));
const events=[1,15,34,41].map(index=>({index}));
for(const e of events) Object.assign(all[e.index],{x:.5,y:.3,before:'prev'+e.index});
const samples=videoSamples(all,events);
assert.equal(samples.length,12);
assert.ok(samples.every((s,i)=>!i||s.t>samples[i-1].t));
const local=videoInputs(samples,true), remote=videoInputs(samples,false);
assert.deepEqual(local.map(f=>f.t),[1,15,34,41]);
assert.equal(local[2].image,'prev34');
assert.equal(remote.find(f=>f.t===34).image,'frame34');
assert.ok([...remote,...local].every(f=>!('before' in f)));
assert.deepEqual(videoSamples(all.slice(0,1),[]),all.slice(0,1));
""")


def test_review_does_not_skip_an_uncertain_transition():
    run_js("""
const REC={nextId:1}; let ids=0;
function recStepUid(){return 'uid'+(++ids)}
const marks=['A','A','B','A'].map(title=>({step:{kind:'tap',args:{x:.5,y:.7}},title}));
marks[1].uncertain=true;
assert.deepEqual(videoMaterialize(marks),[]);
assert.equal(REC.nextId,1);
marks[1].uncertain=false;
const steps=videoMaterialize(marks);
assert.equal(steps.length,4);
assert.equal(steps[0].stage.id,steps[1].stage.id);
assert.notEqual(steps[0].stage.id,steps[3].stage.id);
assert.equal(new Set(steps.map(s=>s.uid)).size,4);
const key='12345678'.repeat(48);
assert.equal(videoWindowSimilarity(key,key),100);
assert.equal(videoWindowSimilarity(key,''),0);
assert.ok(videoWindowSimilarity(key,'f'.repeat(384))<20);
""")
