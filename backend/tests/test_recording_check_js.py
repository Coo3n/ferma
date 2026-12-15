"""Reopening a recording readiness sheet must discard the previous snapshot."""
from pathlib import Path
import subprocess

from _node import require_node


def test_recording_check_lifecycle():
    root = Path(__file__).resolve().parents[2] / "frontend"
    source = r"""
const assert=require('node:assert/strict'),vm=require('node:vm'),fs=require('node:fs');
const view={textContent:'',innerHTML:''}, host={open:true,querySelector:()=>view};
const pending=[],calls=[];
const phone={serial:'demo#1',name:'<test>',online:true};
const ctx={S:{devices:[phone]},window:{},t:k=>k,esc:s=>s.replaceAll('<','&lt;'),
    api:(path,opts)=>new Promise(resolve=>{calls.push([path,opts.cache]);pending.push(resolve)})};
vm.runInNewContext(fs.readFileSync(process.argv[1]+'/js/prepare-session.js','utf8'),ctx);
(async()=>{
    let active=true;
    ctx.prepRecordingMount(host,phone.serial,()=>active,()=>false);
    assert.equal(calls.length,0);
    const first=host.ontoggle();
    assert.deepEqual(calls[0],['/api/devices/demo%231/recording-check','no-store']);
    host.open=false;await host.ontoggle();host.open=true;
    const second=host.ontoggle();
    pending[1]({recorder:true,show_touches:false,shell_root:false,free_gb:12.4});
    await second;
    assert.match(view.innerHTML,/capture_tip/);
    assert.match(view.innerHTML,/capture_normal/);
    assert.doesNotMatch(view.innerHTML,/<test>|capture_demo/);
    const snapshot=view.innerHTML;
    pending[0]({recorder:false,shell_root:true});
    await first;
    assert.equal(view.innerHTML,snapshot);
    const late=host.ontoggle();
    active=false;pending[2]({free_gb:0.1});await late;
    assert.equal(view.innerHTML,snapshot);
    active=true;phone.busy_job='test';await host.ontoggle();
    assert.equal(calls.length,3);
    assert.match(view.textContent,/занят/);
    const summary=ctx.prepRecordingHtml({free_gb:0.2,shell_root:true,recorder:false},'demo');
    assert.match(summary,/capture_other/);
    assert.match(summary,/capture_low/);
    assert.match(summary,/capture_root/);
    assert.match(summary,/capture_unknown/);
})().catch(err=>{console.error(err);process.exitCode=1;});
"""
    subprocess.run([require_node(), "-e", source, str(root)], check=True, timeout=15)
