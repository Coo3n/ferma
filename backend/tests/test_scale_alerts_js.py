import subprocess
from pathlib import Path

from _node import require_node


def test_alerts_and_missing_targets():
    script = r"""
const assert = require('assert').strict, vm=require('vm'), fs=require('fs');
const storage = new Map();
const ctx = {
    document:{title:'Farm',hidden:false,addEventListener(){},querySelector:()=>null},
    localStorage:{getItem:k=>storage.get(k),setItem:(k,v)=>storage.set(k,v)},
    t:(key,v)=>v ? key+v.n : key, esc:String, S:{jobs:[]}
};
ctx.window=ctx;
vm.createContext(ctx);
for(const name of ['notify','repair','inbox']) vm.runInContext(fs.readFileSync('js/'+name+'.js','utf8'),ctx);
let signals=0, banners=0, closed=0, polls=0;
ctx.notifyBeep=()=>signals++;
ctx.pollJobs=()=>polls++;
ctx.Notification=class {constructor(){banners++} close(){closed++}};
ctx.Notification.permission='granted';
ctx.notifyHeld(2,[['a',1],['b',1]]);
ctx.notifyHeld(2,[['b',1],['a',1]]);
assert.equal(signals,1);
ctx.notifyHeld(2,[['b',1],['c',1]]);
assert.equal(signals,2);
ctx.notifyHeld(1,[['b',1]]);
assert.equal(signals,2);
ctx.notifyHeld(1,[['b',2]]);
assert.equal(signals,3);
assert.equal(polls,3);
ctx.document.hidden=true;
ctx.notifyHeld(1,[['b',3]]);
assert.equal(banners,1);
ctx.alertDesktop(false);
assert.equal(closed,1);
ctx.notifyHeld(1,[['b',4]]);
assert.equal(banners,1);
ctx.notifyHeld(0,[]);
assert.equal(ctx.document.title,'Farm');
ctx.alertSound(false);
assert.equal(ctx.alertSoundOn(),false);
ctx.alertSound(true);
assert.equal(ctx.alertSoundOn(),true);
const nodes=['Далее ещё','Далее','Далее'].map((text,i)=>({text,selectors:[{call:'click',oversized:i===2}]}));
nodes[1].resourceId='screen/id:next';
assert.equal(ctx.repairCandidates(nodes,'ДАЛЕЕ').map(x=>x.i).join(','),'1,0');
assert.equal(ctx.repairCandidates(nodes,'далее next')[0].i,1);
assert.equal(ctx.repairCandidates(nodes,'нет').length,0);
const tree=[...nodes,{text:'Подпись внутри',target:1},{text:'Подпись внутри',target:1}];
const nested=ctx.repairCandidates(nodes,'подпись',tree);
assert.equal(nested.length,1);
assert.equal(nested[0].i,1);
assert.equal(nested[0].label,'Подпись внутри');
ctx.S.jobs=Array.from({length:64},(_,i)=>({id:i,status:'held',held_at:64-i,device_name:'D'+i,scenario_name:'Тест'}));
const html=ctx.inboxHtml();
assert.equal(html.match(/inbox-stop/g).length,20);
assert.ok(html.indexOf('D63')<html.indexOf('D62'));
vm.runInContext("INBOX.query='тест d13'",ctx);
assert.equal(ctx.inboxHtml().match(/inbox-stop/g).length,1);
vm.runInContext("INBOX.query='абвгд'",ctx);
assert.ok(ctx.inboxHtml().includes('alerts.not_found'));
ctx.S.jobsRefreshFailed=true;
assert.ok(ctx.inboxHtml().includes('alerts.stale'));
assert.ok(!ctx.inboxHtml().includes('alerts.not_found'));
assert.equal(ctx.inboxReason({repairable:true,held_kind:'situation'}),'held.unexpected');
"""
    subprocess.run([require_node(), "-e", script], cwd=Path(__file__).resolve().parents[2] / "frontend",
                   timeout=30, check=True)
