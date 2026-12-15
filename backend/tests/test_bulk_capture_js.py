"""Group snapshots freeze existing browser pixels, with no network fallback."""
import subprocess
from pathlib import Path

from _node import require_node

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = r"""
const assert=require('node:assert/strict'),vm=require('node:vm'),fs=require('node:fs');
const a={serial:'A',online:true,name:'First'}, b={serial:'B',online:true,name:'Second'};
const preview={
 complete:true,naturalWidth:320,naturalHeight:640,dataset:{serial:'A'},
 classList:{contains:x=>x==='ready'},currentSrc:'http://localhost/api/devices/A/thumb?t=1712739100000'
};
const img={...preview,style:{},dataset:{mirrorSerial:'A'}};
const nodes={mTitle:{},mBody:{},mActs:{}},saved=[],opened=[],draws=[],calls=[];
const link={},download={},figure={querySelector:q=>q==='button'?download:{append:c=>draws.push(c)}};
nodes.mBody.querySelectorAll=q=>q==='.shots figure'?[figure]:[link];
const c={URL,console,location:new URL('http://localhost/#fleet'),window:{},store:{get:(_key,v)=>v},
 S:{active:'A',view:'fleet',devices:[a,b],selected:new Set(['A','B'])},esc:String,t:x=>x,
 $:id=>nodes[id],document:{
   addEventListener(){},querySelectorAll:q=>{assert.equal(q,'#fleet img[data-serial]');return [preview]},
   createElement:tag=>{assert.equal(tag,'canvas');return {getContext:()=>({scale(){},fillRect(){},fillText(){},drawImage:(...v)=>draws.push(v)})}}
 },
 LocalCapture:{frame:src=>({src,width:320,height:640,setAttribute(){}}),savePng:async(...args)=>saved.push(args)},
 fetch:(...a)=>calls.push(a),post:(...a)=>calls.push(a),api:(...a)=>calls.push(a),
 openDevice:s=>opened.push(s),openModal(){},closeModal(){},modalSheet(){},toast(){},setTimeout:f=>f()
};
vm.createContext(c);vm.runInContext(fs.readFileSync(process.argv[1]+'/frontend/js/bulk.js','utf8'),c);
(async()=>{
 const source=c.bulkShotSource;
 assert.equal(source(a,preview,img).image,img,'visible active mirror takes precedence');
 assert.equal(source(b,preview,img),null,'reject a mismatched phone');
 c.S.active='B';
 assert.equal(source(a,preview,img).image,preview);
 assert.equal(source(a,{...preview,complete:false},null),null);
 assert.equal(source(a,{...preview,currentSrc:'http://localhost/api/devices/B/thumb?t=1'},null),null);
 assert.equal(source(a,{...preview,currentSrc:'https://example.test/api/devices/A/thumb?t=1'},null),null);
 assert.equal(source(a,{...preview,currentSrc:'http://localhost/api/devices/A/thumb'},null).label,'capture.preview_unknown');
 c.bulkShots();
 assert.equal(draws.length,1);assert.equal(draws[0].src,preview);
 assert.match(nodes.mBody.innerHTML,/320 × 640/);assert.match(nodes.mBody.innerHTML,/capture.preview_missing/);
 assert.doesNotMatch(nodes.mBody.innerHTML,/\/api\/|<img/);
 c.S.selected.clear();
 link.onclick();assert.deepEqual(opened,['B'],'link retains the original device');
 await download.onclick();assert.equal(saved[0][0],draws[0],'save the exact displayed frame');
 assert.equal(saved[0][1].prefix,'preview-First');
 const grid=c.bulkShotGrid(Array.from({length:400},(_,i)=>({name:String(i),canvas:draws[0],label:'12:00'})));
 assert.equal(draws.length,401);assert(grid.width<=4096&&grid.height<=4096);
 assert.deepEqual(calls,[]);
})().catch(err=>{console.error(err);process.exitCode=1});
"""


def test_bulk_cached_only():
    result = subprocess.run([require_node(), '-e', SCRIPT, str(ROOT)],
                            capture_output=True, text=True, timeout=15)
    assert result.returncode == 0, result.stderr
