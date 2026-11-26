"""A completed phone gesture must never be appended to a different draft."""
import subprocess
from pathlib import Path
import pytest
from _node import require_node

JS = Path(__file__).resolve().parents[2] / 'frontend/js/screen.js'


@pytest.mark.parametrize('case', ['recording-started-later', 'new-draft', 'phone-changed', 'normal'])
def test_action_recording_context(case):
    script = r"""
const fs=require('fs'),vm=require('vm'),assert=require('assert');
const source=fs.readFileSync(process.argv[1],'utf8');
const code=source.slice(source.indexOf('async function act(payload)'),source.indexOf('let actChain ='));
let complete;const recorded=[];
const REC={on:process.argv[2]!=='recording-started-later',steps:[],edit:null};
const ctx={S:{active:'a'},REC,window:{REC},toast(){},syncRoute:()=>null,
 actSend:(serial,payload)=>new Promise(r=>{assert.equal(serial,'a');complete=r}),
 recNote:p=>recorded.push(p)};
vm.createContext(ctx);vm.runInContext(code,ctx);
(async()=>{
 const payload={type:'key',name:'home'},pending=ctx.act(payload);
 if(process.argv[2]==='recording-started-later')REC.on=true;
 if(process.argv[2]==='new-draft')REC.steps=[];
 if(process.argv[2]==='phone-changed')ctx.S.active='b';
 complete({ok:true});assert.deepEqual(await pending,{ok:true});
 assert.equal(recorded.length,process.argv[2]==='normal'?1:0,'action leaked into another recording context');
})().catch(e=>{console.error(e);process.exitCode=1});
"""
    result = subprocess.run([require_node(), '-e', script, str(JS), case], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
