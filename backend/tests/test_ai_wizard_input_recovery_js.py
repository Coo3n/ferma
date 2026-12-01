"""Reload recovers only editable wizard input, never execution or AI state."""
import subprocess
from pathlib import Path

from _node import require_node

JS = Path(__file__).resolve().parents[2] / "frontend" / "js" / "ai-wizard.js"
SCRIPT = r"""
const fs=require('fs'),vm=require('vm'),assert=require('assert');
const source=fs.readFileSync(process.argv[1],'utf8');
const data=new Map();
const storage={getItem:k=>data.get(k)||null,setItem:(k,v)=>data.set(k,v),removeItem:k=>data.delete(k)};
function fresh(sessionStorage=storage, net=()=>{throw Error('unexpected request')}){
  const listeners=[];
  const node={hidden:false,classList:{add(){},remove(){}},addEventListener(){}};
  const ctx={console,sessionStorage,$:()=>node,document:{addEventListener(){},querySelector:()=>null},
    t:k=>k,confirm:()=>true,clearTimeout(){},setTimeout(){throw Error('unexpected timer')},
    api:net,net,fetch(){throw Error('unexpected network')},window:{addEventListener:(type,fn)=>listeners.push({type,fn})}};
  vm.createContext(ctx);
  vm.runInContext(source+`; aiRender=()=>{}; aiLive=()=>{}; aiLoadBlocks=()=>{}; aiCall=(method,path)=>net(path);
    this.f={W,aiOpen,aiClose,aiInput,aiSelectPhone,aiDraftApply,aiChange,aiLoad};`,ctx);
  ctx.f.unload=()=>{const event={prevented:false,preventDefault(){this.prevented=true}};
    for(const entry of listeners)if(entry.type==='beforeunload')entry.fn(event);return event};
  ctx.f.listeners=listeners;
  return ctx.f;
}
const input=(f,value)=>f.aiInput({target:{dataset:{in:'task'},value}});
let f=fresh();f.aiOpen({task:'Открыть настройки',serial:'phoneA'});
f.aiClose();f=fresh();f.aiOpen({task:'Не затирать восстановленное'});
assert.equal(f.W.task,'Открыть настройки','reload lost seeded task');
assert.equal(f.W.serial,'phoneA');
input(f,'Новый текст');f.aiSelectPhone('phoneB');
f.W.run={status:'passed'};f.W.version='proof';f.W.set={key:'secret'};
f=fresh();f.aiOpen();
assert.equal(f.W.task,'Новый текст');assert.equal(f.W.serial,'phoneB');
assert.equal(f.W.stage,0);assert.equal(f.W.steps.length,0);assert.equal(f.W.key,null);
assert.equal(f.W.run,null);assert.equal(f.W.version,null);assert.equal(f.W.set,null);
assert.equal(f.W.draftOperation,null);
const key=[...data.keys()][0];
assert.deepEqual(Object.keys(JSON.parse(data.get(key))).sort(),['serial','task','version']);
// Adoption consumes the saved input; subsequent phone changes cannot resurrect it.
f.aiDraftApply({task:f.W.task},{status:'steps',steps:[{kind:'key',args:{name:'home'}}]});
f.aiSelectPhone('phoneC');f=fresh();f.aiOpen();assert.equal(f.W.task,'');
// Explicitly emptying the description also removes the old text.
input(f,'Удалить');input(f,'');f=fresh();f.aiOpen();assert.equal(f.W.task,'');
// Corrupt/unbounded data and untrusted extra fields are never restored as state.
for(const value of ['{',JSON.stringify({version:1,task:'x'.repeat(100000),serial:'a'}),
  JSON.stringify({version:1,task:{bad:true},serial:'a'}),JSON.stringify({version:2,task:'old',serial:''})]){
  data.set(key,value);f=fresh();f.aiOpen();assert.equal(f.W.task,'');
}
data.set(key,JSON.stringify({version:1,task:'Без запуска',serial:'offline-phone',run:{status:'passed'},key:'secret',draftOperation:{pending:true}}));
f=fresh();f.aiOpen();assert.equal(f.W.task,'Без запуска');assert.equal(f.W.serial,'offline-phone');
assert.equal(f.W.run,null);assert.equal(f.W.key,null);assert.equal(f.W.draftOperation,null);
// Saved-block tasks must not silently reopen in scratch mode.
f.aiChange({target:{dataset:{in:'useBlocks'},value:'saved'}});
f=fresh();f.aiOpen();assert.equal(f.W.task,'');
// Browser privacy/quota restrictions must leave the live editor usable.
const broken={getItem(){throw Error('denied')},setItem(){throw Error('quota')},removeItem(){throw Error('denied')}};
f=fresh(broken);f.aiOpen();input(f,'Живой ввод');f.aiSelectPhone('phoneA');assert.equal(f.W.task,'Живой ввод');
f.aiDraftApply({task:f.W.task},{status:'steps',steps:[{kind:'key',args:{name:'home'}}]});assert.equal(f.W.stage,1);
// Only unsaved scenario changes warn, including while the wizard is closed.
f=fresh();f.aiOpen();input(f,'Сохранённый ввод');
assert.equal(f.unload().prevented,false);
f.aiDraftApply({task:f.W.task},{status:'steps',steps:[{kind:'key',args:{name:'home'}}]});
let event=f.unload();assert.equal(event.prevented,true,'unsaved steps were silently lost');assert.equal(event.returnValue,'');
f.aiClose();event=f.unload();assert.equal(event.prevented,true,'closing wizard removed unsaved protection');
f.aiOpen();assert.equal(f.listeners.filter(x=>x.type==='beforeunload').length,1);
f.W.dirty=false;event=f.unload();assert.equal(event.prevented,false);assert.equal(event.returnValue,undefined);
(async()=>{
  // Failed recipe navigation retains recoverable input; successful adoption consumes it.
  data.clear();f=fresh(storage,async()=>{throw Error('unavailable')});f.aiOpen({task:'Сохранить при ошибке'});
  await f.aiLoad('missing');assert.equal(f.W.loadMsg,'unavailable');
  f=fresh();f.aiOpen();assert.equal(f.W.task,'Сохранить при ошибке');
  f=fresh(storage,async path=>path.includes('/recipe/')?{meta:{name:'Saved'},steps:[{kind:'key',args:{name:'home'}}]}:path==='/versions'?{version:'v'}:[]);
  f.aiOpen();await f.aiLoad('saved');assert.equal(f.W.key,'saved');assert.equal(f.W.loadMsg,'');
  f=fresh();f.aiOpen();assert.equal(f.W.task,'');
})().catch(error=>{console.error(error);process.exitCode=1});
"""


def test_wizard_reload_restores_only_input_without_submitting():
    run = subprocess.run([require_node(), "-e", SCRIPT, str(JS)], capture_output=True, text=True)
    assert run.returncode == 0, run.stdout + run.stderr
