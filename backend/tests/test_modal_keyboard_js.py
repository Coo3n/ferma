"""Keyboard regression checks exercise production handlers with a minimal DOM boundary."""
import subprocess
from pathlib import Path
import pytest
from _node import require_node

JS = Path(__file__).resolve().parents[2] / 'frontend/js'
HARNESS = r"""
const fs=require('fs'),vm=require('vm'),assert=require('assert');
const core=fs.readFileSync(process.argv[1]+'/core.js','utf8');
const app=fs.readFileSync(process.argv[1]+'/app.js','utf8');
const nodes={},handlers={},classes=new Set();
const document={activeElement:null,addEventListener:(type,fn)=>handlers[type]=fn};
const ctx={document,window:{},$:id=>nodes[id],S:{view:'device'},modalSized:false,
 modalReturn:null,modalActionsObserver:null,modalDismissDuplicates:()=>{},showView:name=>ctx.S.view=name};
const element=(tag,tabIndex=0,visible=true)=>({tagName:tag.toUpperCase(),tabIndex,disabled:false,
 offsetParent:visible?{}:null,isConnected:true,closest:()=>null,
 focus(){document.activeElement=this;}});
const cross=element('button'),summary=element('summary'),inactive=element('button',-1),hidden=element('button',0,false),disabled=element('button');disabled.disabled=true;
const controls=[cross,summary,inactive,hidden,disabled];
nodes.modal={classList:{contains:x=>classes.has(x),add:x=>classes.add(x),remove:x=>classes.delete(x)},
 querySelector:()=>({className:''}),querySelectorAll:selector=>controls.filter(el=>selector.split(',').some(part=>part.trim()===el.tagName.toLowerCase()))};
nodes.mBody={contains:el=>el===summary};nodes.mActs={};
vm.createContext(ctx);
vm.runInContext(core.slice(core.indexOf('function modalFocusables()'),core.indexOf("\ndocument.addEventListener('keydown'",core.indexOf('function modalFocusables()'))),ctx);
vm.runInContext(core.slice(core.indexOf('function openModal()'),core.indexOf('\nwindow.$',core.indexOf('function openModal()'))),ctx);
const modalSource=fs.readFileSync(process.argv[1]+'/device-modal.js','utf8');
vm.runInContext(modalSource.slice(modalSource.indexOf('function closeModal()'),modalSource.indexOf('\nfunction formatTime')),ctx);
const start=app.indexOf("document.addEventListener('keydown'");
vm.runInContext(app.slice(start,app.indexOf('\n});',start)+4),ctx);
"""

@pytest.mark.parametrize('case', ['tabbable', 'escape', 'return_focus'])
def test_modal_keyboard_boundaries(case):
    checks = {
        'tabbable': r"""
assert.deepEqual(Array.from(ctx.modalFocusables()),[cross,summary], 'include disclosures; exclude negative tabindex, hidden and disabled controls');
""",
        'escape': r"""
const trigger=element('summary');const menu={open:true,querySelector:()=>trigger};
const target=element('button');target.closest=selector=>selector==='#recMore[open]'&&menu.open?menu:null;
let prevented=0;const ev={key:'Escape',target,preventDefault:()=>prevented++,stopPropagation:()=>{},stopImmediatePropagation:()=>{}};
handlers.keydown(ev);assert.equal(menu.open,false,'Escape closes recording menu');assert.equal(ctx.S.view,'device');assert.equal(document.activeElement,trigger);assert.equal(prevented,1);
handlers.keydown({...ev,target:trigger});assert.equal(ctx.S.view,'fleet','next Escape retains existing device navigation');
ctx.S.view='device';menu.open=true;target.tagName='SELECT';handlers.keydown(ev);assert(!menu.open,'Escape also closes a menu from its select');assert.equal(ctx.S.view,'device');
menu.open=true;classes.add('on');handlers.keydown(ev);assert(menu.open,'modal retains Escape ownership');
""",
        'return_focus': r"""
const trigger=element('summary');const menu={open:false,querySelector:()=>trigger};
const action=element('button',0,false);action.closest=selector=>selector==='details:not([open])'?menu:null;
document.activeElement=action;ctx.openModal();assert.equal(ctx.modalReturn,trigger,'closed menu returns to visible summary');document.activeElement=summary;ctx.openModal();assert.equal(ctx.modalReturn,trigger,'replacing an open dialog retains the original return target');ctx.closeModal();assert.equal(document.activeElement,trigger);
const normal=element('button');document.activeElement=normal;ctx.openModal();ctx.closeModal();assert.equal(document.activeElement,normal,'ordinary opener preserved');
menu.open=true;action.closest=()=>null;document.activeElement=action;ctx.openModal();assert.equal(ctx.modalReturn,action,'open disclosure keeps its action as return target');
""",
    }
    result = subprocess.run([require_node(), '-e', HARNESS + checks[case], str(JS)], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
