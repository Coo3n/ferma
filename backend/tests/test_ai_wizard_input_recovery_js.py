"""Fresh runtimes recover editable new work, without execution evidence or side effects."""
import subprocess
from pathlib import Path

import pytest
from _node import require_node

JS = Path(__file__).resolve().parents[2] / "frontend" / "js" / "ai-wizard.js"
HARNESS = r"""
const fs=require('fs'),vm=require('vm'),assert=require('assert');
const source=fs.readFileSync(process.argv[1],'utf8'),data=new Map();
const storage={getItem:k=>data.get(k)||null,setItem:(k,v)=>data.set(k,v),removeItem:k=>data.delete(k)};
function fresh(sessionStorage=storage, net=()=>{throw Error('unexpected network')}){
  const listeners=[],node={hidden:false,classList:{add(){},remove(){}},addEventListener(){}};
  const ctx={console,sessionStorage,$:()=>node,document:{addEventListener(){},querySelector:()=>null},
    t:k=>k,toast(){},confirm:()=>true,clearTimeout(){},setTimeout(){throw Error('unexpected timer')},
    api:(path,...args)=>path==='/api/vlm'?Promise.resolve({url:'https://model.test/v1',model:'test'}):net(path,...args),
    net,window:{addEventListener:(type,fn)=>listeners.push({type,fn})}};
  vm.createContext(ctx);
  vm.runInContext(source+`; aiRender=()=>{}; aiLive=()=>{}; aiLoadBlocks=()=>{}; aiCall=(method,path,body)=>net(path,body);
    this.f={W,aiOpen,aiClose,aiInput,aiSelectPhone,aiDraftApply,aiChange,aiLoad,aiSave,aiTouch,aiExpectedInput,aiInputDraftSave};`,ctx);
  ctx.f.unload=()=>{const event={prevented:false,preventDefault(){this.prevented=true}};
    for(const entry of listeners)if(entry.type==='beforeunload')entry.fn(event);return event};
  ctx.f.listeners=listeners;
  return ctx.f;
}
const input=(f,value,field='task',i=0)=>f.aiInput({target:{dataset:{in:field,i},value}});
const adopt=f=>f.aiDraftApply({task:f.W.task},{status:'steps',steps:[{kind:'key',args:{name:'home'}}],notes:['Проверьте экран'],needs_screen:true});
const snapshot=()=>JSON.parse([...data.values()][0]);
const net=async path=>path.includes('/recipe/')?{meta:{name:'Saved'},steps:[{kind:'key',args:{name:'home'}}]}:path==='/versions'?{version:'v'}:path.includes('/runs?')?[]:{ok:true};
"""
CASES = {
    "new_steps_and_edits": r"""
let f=fresh();f.aiOpen({task:'Открыть настройки',serial:'phoneA'});adopt(f);
input(f,'Мой сценарий','name');f.aiExpectedInput('text','Готово');f.aiExpectedInput('package','com.example.app');
f.W.steps[0].args.name='back';f.aiTouch(true);f.aiSelectPhone('phoneB');
f.W.run={status:'passed'};f.W.version='proof';f.W.set={key:'secret'};f.W.recipe={password:'secret'};
f.W.draftOperation={id:'pending-command',pending:true};f.aiInputDraftSave();
f=fresh();f.aiOpen({task:'Не затирать'});
assert.equal(f.W.task,'Открыть настройки');assert.equal(f.W.name,'Мой сценарий');assert.equal(f.W.serial,'phoneB');
assert.equal(f.W.steps[0].args.name,'back');assert.equal(f.W.steps.length,2);
assert.equal(f.W.expectedForm.text,'Готово');assert.equal(f.W.expectedForm.package,'com.example.app');
assert.equal(f.W.notes[0],'Проверьте экран');assert.equal(f.W.needsScreen,true);
assert.equal(f.W.stage,1);assert.equal(f.W.saved,false);assert.equal(f.W.dirty,true);
for(const field of ['key','version','recipe','run','set','draftOperation'])assert.equal(f.W[field],null,field);
assert.equal(f.W.runs.length,0);assert.equal(Object.keys(f.W.busy).length,0);
const saved=snapshot();for(const field of ['key','recipe','run','runs','set','draftOperation','req','busy'])assert(!(field in saved));
assert.equal(saved.version,2);
""",
    "questions_and_migration": r"""
data.set('ai-wizard-input-v1',JSON.stringify({version:1,task:'Начальная задача',serial:'offline-phone',run:{status:'passed'}}));
let f=fresh();f.aiOpen();assert.equal(f.W.task,'Начальная задача');assert.equal(f.W.serial,'offline-phone');
assert.equal(snapshot().version,2);assert.equal(f.W.stage,0);assert.equal(f.W.run,null);
f.aiDraftApply({task:f.W.task},{status:'questions',questions:['Какое приложение?','Какой экран?']});
input(f,'Главный','ans1',1);
f=fresh();f.aiOpen();assert.equal(f.W.answers[0],'');assert.equal(f.W.answers[1],'Главный');
input(f,'Настройки','ans0',0);
f=fresh();f.aiOpen();assert.equal(f.W.questions[0],'Какое приложение?');assert.equal(f.W.answers[1],'Главный');
assert.equal(f.W.stage,0);assert.equal(f.W.draftOperation,null);
f.aiClose();f.aiOpen();assert.equal(f.W.answers[0],'Настройки');
""",
    "save_and_load_lifecycle": r"""
let f=fresh(storage,async()=>{throw Error('unavailable')});f.aiOpen({task:'Не потерять'});adopt(f);
assert.equal(await f.aiSave(false),false);f=fresh();f.aiOpen();assert.equal(f.W.steps.length,1);
f=fresh(storage,net);f.aiOpen();assert.equal(await f.aiSave(false),true);
f=fresh();f.aiOpen();assert.equal(f.W.steps.length,0);assert.equal(f.W.task,'');
// A durable save succeeded even if obtaining version evidence failed afterwards.
f=fresh(storage,async path=>{if(path==='/versions')throw Error('snapshot unavailable');return {ok:true}});
f.aiOpen({task:'Уже на диске'});adopt(f);await f.aiSave(false);
f=fresh();f.aiOpen();assert.equal(f.W.task,'');
// Loading another scenario consumes scratch only after the load was accepted.
f=fresh(storage,async()=>{throw Error('unavailable')});f.aiOpen({task:'При ошибке загрузки'});adopt(f);
await f.aiLoad('missing');f=fresh();f.aiOpen();assert.equal(f.W.steps.length,1);
f=fresh(storage,net);f.aiOpen();await f.aiLoad('saved');assert.equal(f.W.key,'saved');
f.W.steps[0].args.name='back';f.aiTouch(true);f=fresh();f.aiOpen();assert.equal(f.W.task,'');assert.equal(f.W.steps.length,0);
""",
    "edits_during_first_save": r"""
let release;
const pending=new Promise(resolve=>release=resolve);
let f=fresh(storage,async path=>path==='/api/recorder/save'?pending:net(path));
f.aiOpen({task:'Новый сценарий'});adopt(f);
const saving=f.aiSave(false);
f.W.steps[0].args.name='back';f.aiTouch(true);input(f,'Новое название','name');
assert.equal(snapshot().steps[0].args.name,'back');
release({ok:true});assert.equal(await saving,false,'old save acknowledgement does not mean latest edits are saved');
assert(f.W.key&&f.W.dirty);assert.equal(f.W.version,null);
assert.equal(snapshot().steps[0].args.name,'back');
// Further editing must not delete the scratch just because the runtime now has a key.
f.W.steps[0].args.name='menu';f.aiTouch(true);
const restored=fresh();restored.aiOpen();
assert.equal(restored.W.steps[0].args.name,'menu');assert.equal(restored.W.name,'Новое название');
assert(restored.W.dirty);assert.equal(restored.W.saved,false);
for(const key of ['key','recipe','version','run','draftOperation'])assert.equal(restored.W[key],null,key);
assert.equal(restored.W.runs.length,0);
// Saving the actual latest version clears the exception and scratch.
assert.equal(await f.aiSave(false),true);
assert.equal(data.size,0);
const clean=fresh();clean.aiOpen();assert.equal(clean.W.steps.length,0);
""",
    "invalid_data_and_bounds": r"""
let f=fresh();f.aiOpen({task:'Задача'});adopt(f);const valid=snapshot(),key=[...data.keys()][0];
let deep={};for(let i=0;i<20;i++)deep={nested:deep};
for(const patch of [{steps:Array(201).fill({kind:'key'})},{steps:[{kind:'key',args:deep}]},
 {steps:[{kind:'key',args:JSON.parse('{"__proto__":{"polluted":true}}')}]},{task:'x'.repeat(20001)},
 {steps:[null]},{steps:[{args:{}}]},{questions:Array(101).fill('q')},{expectedForm:{text:42,package:''}},
 {steps:Array(200).fill({kind:'type',args:{text:'字'.repeat(2000)}})}]){
  data.set(key,JSON.stringify({...valid,...patch}));f=fresh();f.aiOpen();assert.equal(f.W.steps.length,0);assert.equal(f.W.task,'');
}
data.set(key,'{');f=fresh();f.aiOpen();assert.equal(f.W.task,'');
// Invalid runtime values must not silently serialize to a different step.
f=fresh();f.aiOpen({task:'Недопустимый шаг'});adopt(f);f.W.steps[0].args.action=()=>{};f.aiTouch(true);
f=fresh();f.aiOpen();assert.equal(f.W.steps.length,0);
""",
    "unsupported_modes_and_storage": r"""
let f=fresh();f.aiOpen({task:'С блоками'});f.aiChange({target:{dataset:{in:'useBlocks'},value:'saved'}});
adopt(f);f=fresh();f.aiOpen();assert.equal(f.W.task,'');assert.equal(f.W.steps.length,0);
f.aiOpen({task:'Удалить'});input(f,'');f=fresh();f.aiOpen();assert.equal(f.W.task,'');
const broken={getItem(){throw Error('denied')},setItem(){throw Error('quota')},removeItem(){throw Error('denied')}};
f=fresh(broken);f.aiOpen();input(f,'Живой ввод');adopt(f);assert.equal(f.W.stage,1);assert.equal(f.W.steps.length,1);
""",
    "beforeunload": r"""
let f=fresh();f.aiOpen({task:'Сохранённый ввод'});assert.equal(f.unload().prevented,false);adopt(f);
let event=f.unload();assert.equal(event.prevented,true);assert.equal(event.returnValue,'');
f.aiClose();assert.equal(f.unload().prevented,true);f.aiOpen();
assert.equal(f.listeners.filter(x=>x.type==='beforeunload').length,1);
f.W.dirty=false;event=f.unload();assert.equal(event.prevented,false);assert.equal(event.returnValue,undefined);
""",
}


@pytest.mark.parametrize("case", CASES)
def test_wizard_reload_recovery(case):
    script = HARNESS + "\n(async()=>{\n" + CASES[case] + "\n})().catch(e=>{console.error(e);process.exitCode=1});"
    run = subprocess.run([require_node(), "-e", script, str(JS)], capture_output=True, text=True)
    assert run.returncode == 0, run.stdout + run.stderr
