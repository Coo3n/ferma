"""Desktop quick navigation searches only safe local labels and never issues commands."""
from pathlib import Path
import subprocess

from _node import require_node


JS = Path(__file__).resolve().parents[2] / "frontend/js/desk-search.js"


def test_quick_navigation_keeps_records_private_and_validates_stale_targets():
    script = r"""
const assert=require('node:assert'),vm=require('node:vm'),fs=require('node:fs');
const listeners={}, nodes={}, calls=[];
let dialog=false,ai=false;
function node(id) {
  return nodes[id] ??= {
    attributes:{}, value:'',children:[], classList:{contains:()=>ai},
    setAttribute(k,v){this.attributes[k]=v},removeAttribute(k){delete this.attributes[k]},
    set innerHTML(html){this.html=html;this.children=Array.from(html.matchAll(/id="(deskRow\d+)"/g),m=>node(m[1]))},
    id, querySelector(){return null},scrollIntoView(){},replaceChildren(){}
  };
}
const ctx={
  window:null, REC:{}, S:{hidden:new Set(['secretHidden']), devices:[
    {name:'Каталог · 03',serial:'secretSerial',online:true},
    {name:'Только скрытый',serial:'secretHidden',online:true},
    {name:'Офлайн',serial:'offline',online:false},
    {name:'Выключен',serial:'disabled',online:true,enabled:false}],
    scenarios:[{key:'secretKey',name:'Новый ролик',description:'secretDraft',params:'secretParam'}],
    accounts:[{name:'secretAccount'}]},
  document:{querySelector(){return dialog},querySelectorAll(){return []},addEventListener(k,f){listeners[k]=f}},
  $:node,t:k=>k,esc:String,modalSheet(){},openModal(){dialog=true},closeModal(){dialog=false},
  showView:id=>calls.push(['show',id]),pickScenario:id=>calls.push(['scenario',id]),openDevice:id=>calls.push(['device',id])
};
ctx.window=ctx;vm.createContext(ctx);vm.runInContext(fs.readFileSync(process.argv[1],'utf8'),ctx);
assert.equal(ctx.deskSearchRows('secret').length,0);
for(const term of ['скрытый','офлайн','выключен']) assert.equal(ctx.deskSearchRows(term).length,0);
assert.equal(ctx.deskSearchRows('03 каталог')[0].id,'secretSerial');
assert.equal(ctx.deskSearchRows('ролик новый')[0].id,'secretKey');
const control={key:'л',code:'KeyK',ctrlKey:true,target:{},preventDefault(){this.used=true}};
listeners.keydown({...control,target:{closest:()=>true}});assert(!dialog);
listeners.keydown({...control,target:{isContentEditable:true}});assert(!dialog);
listeners.keydown(control);assert(control.used && dialog);
const q=node('deskQuery'),results=node('deskResults');
const search=value=>{q.value=value;q.oninput()};
const key=key=>q.onkeydown({key,preventDefault(){},stopPropagation(){}});
search('каталог');assert(!results.html.includes('secret'));
ctx.S.devices[0].online=false;key('Enter');assert(dialog && !calls.length);assert.equal(node('deskNotice').textContent,'desk.gone');
ctx.S.devices[0].online=true;
search('каталог');ctx.REC.builder=true;key('Enter');assert(dialog && !calls.length);
ctx.REC.builder=false;key('Enter');assert.deepEqual(calls,[['device','secretSerial']]);
q.value='';ctx.deskSearchOpen();search('ролик');
ctx.REC.on=true;key('Enter');assert(dialog && calls.length===1);
ctx.REC.on=false;ai=true;key('Enter');assert(dialog && calls.length===1);
ai=false;key('Enter');assert.deepEqual(calls.slice(1),[['show','scen'],['scenario','secretKey']]);
q.value='';ctx.deskSearchOpen();key('ArrowDown');key('Enter');assert.deepEqual(calls.at(-1),['show','accounts']);
"""
    result = subprocess.run([require_node(), "-e", script, str(JS)], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
