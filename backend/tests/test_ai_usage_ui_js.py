"""Actual usage must preserve unknown totals and reject stale dialog replies."""
import subprocess
from pathlib import Path
from _node import require_node

JS = Path(__file__).resolve().parents[2] / "frontend/js/ai-providers.js"

def test_usage_truth_and_dialog_ownership():
    script = r"""
const fs=require('fs'),vm=require('vm'),assert=require('assert');
let panel={isConnected:true}, open=true;const requests=[];
const ctx={t:k=>k,console,W:{},aiSetClick(){},aiSetAlive:()=>open,$:id=>id==='aiSet'?panel:null,
 api:()=>new Promise((resolve,reject)=>requests.push({resolve,reject})),
 esc:s=>String(s??'').replaceAll('&','&amp;').replaceAll('<','&lt;').replaceAll('"','&quot;')};
ctx.window=ctx;vm.createContext(ctx);vm.runInContext(fs.readFileSync(process.argv[1],'utf8'),ctx);
const read=s=>vm.runInContext(s,ctx);
(async()=>{
 read('AP.usage={complete:true,today:{calls:0,tokens:{total:0}},recent:[]}');
 assert.equal(ctx.apUsageHTML(),'','unused accounting must not add an empty section');
 read('AP.usage={complete:true,day:"2026-11-30",today:{calls:2,tokens:{total:null},reported_tokens:{total:123},retry_count:1,errors:1},recent:[{purpose:"draft",model:"<img>",tokens:{total:null},status:"error"}]}');
 let html=ctx.apUsageHTML();assert(html.includes('Неизвестно'));assert(html.includes('не менее 123'));assert(html.includes('&lt;img>'));assert(!html.includes('<img>'));assert(html.includes('Отдельно от лимита'));assert(html.includes('Повторных попыток: 1'));
 read('AP.usage.complete=false;AP.usage.today.tokens.total=0');
 html=ctx.apUsageHTML();assert(html.includes('Учёт неполный'));assert(html.includes('class="ap-usage-unknown">Неизвестно</dd>'));
 const old=ctx.apUsageLoad();ctx.apUsageLoad();assert.equal(requests.length,1,'coalesce duplicate refresh');
 panel.isConnected=false;panel={isConnected:true};ctx.apDialogReset();
 const fresh=ctx.apUsageLoad();requests[1].resolve({actual:{complete:true,today:{calls:3},recent:[]}});await fresh;
 requests[0].resolve({actual:{complete:true,today:{calls:99},recent:[]}});await old;
 assert.equal(read('AP.usage.today.calls'),3,'old dialog cannot overwrite new usage');
 const failed=ctx.apUsageLoad();requests[2].reject(Error('private error text'));await failed;
 html=ctx.apUsageHTML();assert(html.includes('ai.usage_load_error'));assert(!html.includes('private error text'));assert(!read('AP.usageBusy'));
})().catch(e=>{console.error(e);process.exit(1)});
"""
    result = subprocess.run([require_node(), "-e", script, str(JS)], capture_output=True, text=True)
    assert result.returncode == 0, result.stdout + result.stderr
