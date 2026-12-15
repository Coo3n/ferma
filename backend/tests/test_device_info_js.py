"""Device info replies must retain their own dialog and disclosure state."""
import subprocess
from pathlib import Path

from _node import require_node


def test_device_info_response_ownership_and_disclosure():
    source = Path(__file__).resolve().parents[2] / 'frontend/js/device-modal.js'
    script = r"""
const fs=require('fs'),vm=require('vm'),assert=require('assert');
const nodes={},requests=[],toasts=[];
function node(){
 let html='',child=null;const classes=new Set(),sheet={className:'sheet'};
 return {textContent:'',classList:{add:x=>classes.add(x),remove:x=>classes.delete(x),contains:x=>classes.has(x)},
  querySelector:()=>sheet,get innerHTML(){return html;},get firstElementChild(){return child;},
  set innerHTML(value){html=value;
   const details=/<details\b/.test(value)?{open:/<details\b[^>]*\bopen\b/.test(value)}:null;
   child=value?{dataset:{serial:(value.match(/data-serial="([^"]*)"/)||[])[1]},
    querySelector:selector=>selector.includes('details')?details:{hidden:true,textContent:''}}:null;}};
}
for(const id of ['modal','mBody','mTitle','mActs'])nodes[id]=node();
const known={serial:'a',name:'Same name',online:true,model:'Pixel',android:'13',warnings:[]};
const c={t:k=>k,$:id=>nodes[id],S:{devices:[known],jobs:[],hidden:new Set()},esc:x=>String(x??''),
 modalReturn:null,modalSized:false,modalSheet(){},openModal(){nodes.modal.classList.add('on');},
 api:url=>new Promise((resolve,reject)=>requests.push({url,resolve,reject})),toast:(...args)=>toasts.push(args)};
vm.createContext(c);vm.runInContext(fs.readFileSync(process.argv[1],'utf8'),c);
const snapshot=()=>[nodes.mTitle.textContent,nodes.mBody.innerHTML,nodes.mActs.innerHTML,nodes.modal.classList.contains('on')];
(async()=>{
 const first=c.deviceInfo('a');
 nodes.mBody.innerHTML='<div>Different dialog with the same title</div>';
 const other=snapshot();requests[0].resolve({...known,current_app:'app.obsolete'});await first;
 assert.deepEqual(snapshot(),other,'equal titles do not make two dialogs the same owner');
 const missing=c.deviceInfo('missing');
 assert(nodes.modal.classList.contains('on'),'unknown device loading is immediately closable');
 c.closeModal();const closed=snapshot();requests[1].resolve({...known,serial:'missing'});await missing;
 assert.deepEqual(snapshot(),closed,'unknown-device response cannot reopen a closed modal');
 const old=c.deviceInfo('a'),latest=c.deviceInfo('a');
 const actions=nodes.mActs.firstElementChild;actions.querySelector('details').open=true;
 const disclosure=nodes.mBody.firstElementChild.querySelector('details');
 assert(disclosure,'technical facts have a disclosure');disclosure.open=true;
 requests[3].resolve({...known,current_app:'app.current'});await latest;
 assert(nodes.mBody.firstElementChild.querySelector('details').open,'current response preserves expanded details');
 assert.strictEqual(nodes.mActs.firstElementChild,actions,'a slow response must preserve the open menu and keyboard target');
 const current=snapshot();requests[2].reject(Error('old failure'));await old;
 assert.deepEqual(snapshot(),current,'older request cannot change reopened device dialog');
 assert.equal(toasts.length,0,'stale errors do not notify over the current dialog');
 console.log('DONE');
})().catch(e=>{console.error(e);process.exitCode=1});
"""
    result = subprocess.run([require_node(), '-e', script, str(source)], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    assert 'DONE' in result.stdout, 'Test did not finish (unresolved promise)'
