"""Late preview ownership and ambiguous-response command identity."""
from pathlib import Path
import subprocess
from _node import require_node


def test_task_package_ui_ownership_and_command_retry():
    source = Path(__file__).resolve().parents[2] / 'frontend/js/task-package.js'
    assert source.exists(), 'Task package UI not implemented'
    script = r'''
const fs=require('fs'),vm=require('vm'),assert=require('assert');
const nodes={}, pending=[], storage=new Map(); let serial=0, calls=[];
const c={console,window:{},sessionStorage:{getItem:k=>storage.get(k)||null,setItem:(k,v)=>storage.set(k,v),removeItem:k=>storage.delete(k)},crypto:{randomUUID:()=>String(++serial)},setTimeout:()=>0,clearTimeout(){},
 S:{scenarios:[{key:'demo',name:'Demo',params:{message:{type:'text'}}}],devices:[]},
 $:id=>nodes[id],esc:String,modalSheet(){},openModal(){},closeModal(){},
 post:(url,data)=>new Promise((resolve,reject)=>{calls.push({url,data});pending.push({resolve,reject});}),
 api:async()=>({package_id:'p',manifest_revision:'rev',rows:[],trial_status:'queued'}),
};
nodes.tpRoot={};nodes.mTitle={};nodes.mBody={};nodes.mActs={};nodes.modal={classList:{contains:()=>true}};
vm.createContext(c);vm.runInContext(fs.readFileSync(process.argv[1],'utf8'),c);
c.tpOpen('demo');
nodes.tpRoot={}; c.window.TP.root=nodes.tpRoot; c.window.TP.csv='serial,message\nA,one';
const first=c.tpPreview(); c.tpOpen('demo'); nodes.tpRoot={};c.window.TP.root=nodes.tpRoot;
pending.shift().resolve({preview_id:'stale',preview_revision:'r',valid:true,headers:[],rows:[]});
(async()=>{await first;assert.equal(c.window.TP.preview,null,'late preview adopted by new dialog');
c.window.TP.preview={preview_id:'a',preview_revision:'rev',valid:true,rows:[{row_id:'1'}]};c.window.TP.trial='1';
const attempt=c.tpCommand('accept');const duplicate=c.tpCommand('accept');
assert.equal(calls.filter(x=>x.url==='/api/task-packages').length,1,'double submit');
pending.shift().reject(Error('lost response'));await attempt;await duplicate;
c.tpChange('csv','serial,message\nA,changed');assert.notEqual(c.window.TP.csv,'serial,message\nA,changed','uncertain command allows new inputs');
c.tpOpen('demo');nodes.tpRoot={};c.window.TP.root=nodes.tpRoot;
assert.ok(c.window.TP.pending,'reopening lost command recovery');
const retry=c.tpResume();
const requests=calls.filter(x=>x.url==='/api/task-packages');
assert.equal(requests.length,2);assert.equal(requests[0].data.command_id,requests[1].data.command_id,'ambiguous retry changed identity');
pending.shift().resolve({package_id:'p'});await retry;
assert.equal(c.window.TP.package.package_id,'p');console.log('DONE');
})().catch(e=>{console.error(e);process.exitCode=1});
'''
    result = subprocess.run([require_node(), '-e', script, str(source)], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    assert 'DONE' in result.stdout
