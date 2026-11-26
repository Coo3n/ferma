"""Deferred API replies must not replace or reopen a different modal."""
import subprocess
from pathlib import Path

import pytest

from _node import require_node

JS = Path(__file__).resolve().parents[2] / "frontend" / "js"

HARNESS = r"""
const fs=require('fs'), vm=require('vm'), assert=require('assert');
const nodes={}, requests=[], toasts=[];
// Minimal DOM boundary: replacing markup detaches the old child identity.
function node() {
  let html='', child=null;
  const classes=new Set();
  return {
    textContent:'', classList:{add:x=>classes.add(x),remove:x=>classes.delete(x),
      contains:x=>classes.has(x)},
    get innerHTML(){return html;},
    set innerHTML(value){
      html=value;
      if(child) child.isConnected=false;
      child=value ? {isConnected:true} : null;
    },
    get firstElementChild(){return child;},
  };
}
for(const id of ['modal','mBody','mTitle','mActs']) nodes[id]=node();
const ctx={
  $:id=>nodes[id], t:key=>key, esc:String, S:{devices:[],active:null},
  store:{get:(_,fallback)=>fallback}, toolsRegister:()=>{}, toolsBackButton:()=>'<button>back</button>',
  document:{addEventListener:()=>{}},
  api:(url,options={})=>new Promise((resolve,reject)=>requests.push({url,options,resolve,reject})),
  modalSheet:()=>{}, openModal:()=>nodes.modal.classList.add('on'),
  closeModal:()=>nodes.modal.classList.remove('on'),
  emptyBig:({title,text})=>`<div>${title}: ${text}</div>`,
  toast:(...args)=>toasts.push(args),
};
ctx.window=ctx;
vm.createContext(ctx);
for(const file of ['tool-agent.js','tool-notify.js','vlm.js','tool-backup.js'])
  vm.runInContext(fs.readFileSync(process.argv[1]+'/'+file,'utf8'),ctx);
function snapshot(){return [nodes.mTitle.textContent,nodes.mBody.innerHTML,
  nodes.mActs.innerHTML,nodes.modal.classList.contains('on')];}
function reply(request, fail, marker='latest') {
  if(fail) request.reject(new Error('offline'));
  else request.resolve({enabled:false,configured:false,packages:[marker],
    url:marker,model:'custom',key:'masked',locked:[],max_per_job:3,max_per_day:80});
}
"""


def run_js(script):
    result = subprocess.run(
        [require_node(), "-e", HARNESS + "\n(async()=>{\n" + script
         + "\n})().catch(e=>{console.error(e);process.exitCode=1;});", str(JS)],
        capture_output=True, text=True,
    )
    assert result.returncode == 0, result.stderr


@pytest.mark.parametrize("opener", ["agentOpen", "notifOpen", "vlmOpen"])
@pytest.mark.parametrize("leave", ["backupOpen", "closeModal"])
@pytest.mark.parametrize("fail", [False, True])
def test_late_open_reply_does_not_change_or_reopen_abandoned_dialog(opener, leave, fail):
    run_js(f"""
const pending=ctx.{opener}();
ctx.{leave}();
const before=snapshot();
reply(requests[0],{str(fail).lower()});
await pending;
assert.deepEqual(snapshot(),before,'late reply changed an abandoned dialog');
assert.equal(toasts.length,0,'stale failure must not notify over another dialog');
""")


@pytest.mark.parametrize("opener", ["agentOpen", "notifOpen", "vlmOpen"])
@pytest.mark.parametrize("fail", [False, True])
def test_reopening_same_tool_keeps_newer_response(opener, fail):
    run_js(f"""
const first=ctx.{opener}();
ctx.closeModal();
const second=ctx.{opener}();
reply(requests[1],false,'newest');await second;
const before=snapshot();
reply(requests[0],{str(fail).lower()},'obsolete');await first;
assert.deepEqual(snapshot(),before,'older request replaced the reopened tool');
assert.equal(toasts.length,0);
""")


@pytest.mark.parametrize("opener,expected", [
    ("agentOpen", "agent.vykl_title"),
    ("notifOpen", "notifPkgs"),
    ("vlmOpen", "vlmModel"),
])
def test_current_reply_renders_and_loading_can_be_closed(opener, expected):
    run_js(f"""
const pending=ctx.{opener}();
assert.equal(nodes.modal.classList.contains('on'),true,'loading must be closable immediately');
assert.ok(nodes.mBody.innerHTML.includes('agent.zagruzka'));
reply(requests[0],false);await pending;
assert.ok(nodes.mBody.innerHTML.includes('{expected}'));
assert.equal(nodes.modal.classList.contains('on'),true);
""")


@pytest.mark.parametrize("opener,expected", [
    ("agentOpen", "agent.ne_zagruzilos"),
    ("notifOpen", "notify.watch_error"),
    ("vlmOpen", "vlm.ne_zagruzilos"),
])
def test_current_failure_leaves_usable_dialog(opener, expected):
    run_js(f"""
const pending=ctx.{opener}();
reply(requests[0],true);await pending;
assert.ok(nodes.mBody.innerHTML.includes('{expected}'));
assert.ok(!nodes.mBody.innerHTML.includes('agent.zagruzka'),'loading must finish on failure');
if ('{opener}' === 'notifOpen') {{
  assert.ok(nodes.mBody.innerHTML.includes('offline'),'watch error detail must remain visible');
  assert.ok(nodes.mBody.innerHTML.includes('notify.retry'),'watch failure must offer retry');
  assert.ok(nodes.mBody.innerHTML.includes('onclick="notifOpen()"'),'retry must reload watch');
  assert.ok(!nodes.mBody.innerHTML.includes('id="notifPkgs"'),'failed watch must not expose unsafe empty selection');
  // Even a stale enabled scan button must not bypass the failed-read guard.
  nodes.notifScanBtn={{disabled:false}};
  await ctx.notifScan();
  assert.equal(requests.length,1,'scan after failed watch must not send any request');
  assert.equal(requests.filter(r=>r.options.method==='PUT').length,0,'failed watch must never overwrite settings');
  const retry=ctx.notifOpen();
  assert.equal(requests.length,2);
  assert.equal(requests[1].url,'/api/notifications/watch');
  assert.equal(requests[1].options.method || 'GET','GET');
  reply(requests[1],false,'com.saved.original');await retry;
  assert.ok(nodes.mBody.innerHTML.includes('id="notifPkgs"'),'successful retry restores editable selection');
  assert.ok(nodes.mBody.innerHTML.includes('com.saved.original'),'successful retry retains saved unknown package');
  assert.ok(!nodes.mBody.innerHTML.includes('notify.watch_error'));
  assert.equal(nodes.modal.classList.contains('on'),true);
}}
ctx.closeModal();assert.equal(nodes.modal.classList.contains('on'),false);
""")
