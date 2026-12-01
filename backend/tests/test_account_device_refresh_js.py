"""Late device inventory must update actions without replacing an edited form."""
import subprocess
from pathlib import Path

from _node import require_node


def test_late_device_load_shows_phone_action_without_replacing_draft():
    script = r"""
const fs=require('fs'),vm=require('vm'),assert=require('assert');
const node=()=>({dataset:{},hidden:false,setAttribute(){},removeAttribute(){}});
const nodes={accDetail:node()}, state={devices:[]}; let replacements=0, html='';
Object.defineProperty(nodes.accDetail,'innerHTML',{
  get:()=>html,
  set:value=>{
    html=value; replacements++;
    // Materialize the action if the actual rendered markup contains it.
    const tag=value.match(/<button\b[^>]*id="accOpenPhone"[^>]*>/);
    nodes.accOpenPhone=tag ? {...node(),hidden:/\bhidden\b/.test(tag[0])} : null;
  }
});
const ctx={S:state,t:k=>k,esc:s=>String(s??''),PLATFORM_NAMES:{vk:'VK'},
 window:{addEventListener(){}},document:{addEventListener(){},querySelectorAll(){return [];}},
 setInterval(){},$:id=>id==='accOpenPhone' ? nodes[id] : (nodes[id] ||= node()),
 setText:(el,text)=>el.textContent=text};
vm.createContext(ctx);
vm.runInContext(fs.readFileSync(process.argv[1],'utf8')+';this.A=ACC;',ctx);
ctx.A.items=[{id:'a',platform:'vk',login:'alice',serial:'A'}];ctx.A.active='a';
ctx.renderAccDetail();
assert.ok(!nodes.accOpenPhone || nodes.accOpenPhone.hidden);
ctx.A.drafts.set('a',{login:'unsaved'});
nodes['accEdit-login']={value:'unsaved',selectionStart:4};
const input=nodes['accEdit-login'];ctx.document.activeElement=input;
const initialReplacements=replacements;
state.devices=[{serial:'A',name:'Phone A'}];ctx.renderAccDetail();
assert.ok(nodes.accOpenPhone && !nodes.accOpenPhone.hidden,'late inventory must reveal open-phone action');
assert.equal(nodes.accBoundName.textContent,'Phone A');
assert.equal(replacements,initialReplacements,'inventory refresh must not replace form');
assert.equal(ctx.document.activeElement,input);assert.equal(input.selectionStart,4);
assert.equal(input.value,'unsaved');assert.equal(ctx.A.drafts.get('a').login,'unsaved');
state.devices=[];ctx.renderAccDetail();
assert.equal(nodes.accOpenPhone.hidden,true,'removed device must hide obsolete action');
assert.equal(replacements,initialReplacements);
"""
    source = Path(__file__).resolve().parents[2] / 'frontend/js/accounts.js'
    result = subprocess.run([require_node(), '-e', script, str(source)],
                            capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
