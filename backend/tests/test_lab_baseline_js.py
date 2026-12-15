"""Baseline is operator-owned, strictly local and has no access to the API."""
from pathlib import Path
import subprocess

from _node import require_node


def test_baseline_comparison_and_ownership():
    js=Path(__file__).resolve().parents[2]/'frontend/js/lab-baseline.js'
    script=r"""
const vm=require('vm'),fs=require('fs'),assert=require('assert/strict');
const store=new Map(),storage={getItem:k=>store.get(k)??null,setItem:(k,v)=>store.set(k,v),removeItem:k=>store.delete(k)};
const ctx={window:{},localStorage:storage,document:{createElement:()=>({focus(){}})}};
vm.runInNewContext(fs.readFileSync(process.argv[1],'utf8'),ctx);
const api=ctx.window.labBaseline;
const d={serial:'one',online:true,lab_only:true,ram_free:60,rom_used:45,battery:60,temperature:31,login:'SECRET'};
const r={status:'measured',report:{adb_shell_root:false,su_present:true,os:{release:'14',security_patch:'2025-11-02'},private:'SECRET'}};
let changes=0,controls=[],status={};
const actions={replaceChildren(){controls=[]},append(el){controls.push(el)},get firstElementChild(){return controls[0]}};
const detail={isConnected:true,querySelector:s=>s==='[role=status]'?status:s==='summary'?{focus(){}}:actions};
const box={replaceChildren(){this.innerHTML=''},querySelector:()=>detail};
function draw(device=d,reading=r){api.mount(box,device,reading,()=>changes++)}
const click=label=>controls.find(c=>c.textContent===label).onclick();
draw({...d,lab_only:false});assert.equal(box.innerHTML,'');
draw(d,null);assert.equal(controls.length,0);
draw();click('Сохранить эталон');assert.equal(changes,1);
assert(![...store.values()][0].includes('SECRET'));
assert(api.compare(d,null).hasBaseline);
assert(!api.compare({...d,serial:'other'},r).hasBaseline);
assert(!api.compare({...d,lab_only:false},r).hasBaseline);
const warmer={...d,battery:50,temperature:36,ram_free:45,rom_used:50};
assert.equal(api.compare(warmer,null).changes.length,4);
assert.equal(api.compare({...warmer,online:false},r).changes.length,0);
assert.equal(api.compare({...d,battery:51,temperature:35.9,ram_free:46,rom_used:49},r).changes.length,0);
const changed={status:'partial',report:{...r.report,su_present:false,adb_shell_root:true,os:{release:'15'}}};
assert.equal(api.compare(d,changed).changes.length,3);
assert.equal(api.compare(d,{...changed,status:'error'}).changes.length,0);
draw(d,changed);click('Заменить эталон');click('Отмена');assert.equal(changes,1);
click('Заменить эталон');click('Подтвердить замену');assert.equal(changes,2);
assert.equal(api.compare(d,changed).changes.length,0);
click('Удалить');click('Удалить эталон');assert.equal(changes,3);assert.equal(store.size,0);
draw();click('Сохранить эталон');const key=[...store.keys()][0];
store.set(key,'invalid');click('Удалить');click('Удалить эталон');
assert.equal(store.get(key),'invalid');assert.match(status.textContent,/другой вкладке/);
draw();assert.equal(controls.length,0);assert.equal(api.compare(d,r).hasBaseline,false);
storage.getItem=()=>{throw Error()};draw();assert.equal(controls.length,0);
"""
    subprocess.run([require_node(),'-e',script,str(js)],check=True,timeout=10)
