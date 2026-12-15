"""Client-side import stays at preview until confirmation, including across modal changes."""
import subprocess
from pathlib import Path

from _node import require_node


def test_transfer_review_and_confirmation():
    script = r"""
const assert = require('node:assert/strict'), vm = require('node:vm'), fs = require('node:fs');
let calls = [], preview, failure, picks=[], toasts=[], done;
const data = {name:'Demo',format:'android-farm-story',steps:[{kind:'sleep',seconds:1}],version:1};
const ctx = {$:()=>null,t:key=>key,encodeURIComponent,
  api:async(path,options)=>{calls.push([path,options.body]);return {story:data}},
  post:async(path,payload)=>{calls.push([path,payload.story]);return new Promise(resolve=>done=resolve)},
  loadScenarios:async()=>{}, S:{view:'scen',scenarios:[{key:'copy'}]},
  closeModal:()=>{},pickScenario:key=>picks.push(key),toast:t=>toasts.push(t)};
vm.createContext(ctx);
vm.runInContext(fs.readFileSync(process.argv[1],'utf8'),ctx);
const view={current:()=>true};
ctx.storyWait=()=>view;ctx.storyShareReview=(v,result)=>preview=result.story;
ctx.storyFailure=(v,e)=>failure=e.message;
(async()=>{
 const file = {name:'demo.json', size:200,text:async()=>JSON.stringify(data)};
 await ctx.storyReadFile({...file,size:262145});
 assert.equal(failure,'share.limit');
 await ctx.storyReadFile({...file,text:async()=>'{bad'});
 assert.equal(failure,'share.invalid');
 assert.equal(calls.length,0);
 await ctx.storyReadFile(file);
 assert.deepEqual(calls,[['/api/scenarios/share/preview',JSON.stringify(data)]]);
 assert.equal(preview,data);
 const button={};
 const pending=ctx.storyAccept(view,preview,button);
 await ctx.storyAccept(view,preview,button);
 assert.equal(calls.length,2,'double click must not import twice');
 assert.deepEqual(calls[1],['/api/scenarios/share/import',data]);
 done({key:'copy',name:'Demo'});await pending;
 assert.deepEqual(picks,['copy']);
 const another=ctx.storyAccept(view,data,{});
 view.current=()=>false;
 done({key:'copy',name:'Demo'});await another;
 assert.equal(picks.length,1,'background response must not steal focus');
 await ctx.storyReadFile(file);
 assert.equal(calls.length,3,'cancelled read must not upload');
})().catch(e=>{console.error(e);process.exitCode=1});
"""
    js = Path(__file__).resolve().parents[2] / "frontend/js/story-share.js"
    result = subprocess.run([require_node(), "-e", script, str(js)], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
