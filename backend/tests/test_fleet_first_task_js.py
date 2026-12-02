"""The first task is available from the phone home without interrupting polling."""
import subprocess
from pathlib import Path

from _node import require_node

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = r"""
const fs=require('fs'),vm=require('vm'),assert=require('assert');
const saved=new Map(), calls=[], card={hidden:true,innerHTML:'',dataset:{}};
let paints=0;
function fn(source,name){const start=source.indexOf('function '+name+'(');if(start<0)throw Error(name);return source.slice(start,source.indexOf('\n}',start)+2)}
const ctx={console,S:{view:'fleet',devicesLoaded:true,scenariosLoaded:true,devices:[{serial:'phone-1',online:true,enabled:true}],
    scenarios:[],hidden:new Set(),selected:new Set()},
  $:id=>id==='fleetFirstTask'?card:null,t:k=>k,esc:String,
  setHTML:(el,html)=>{paints++;el.innerHTML=html},
  sessionStorage:{getItem:k=>saved.get(k)||null,setItem:(k,v)=>saved.set(k,v),removeItem:k=>saved.delete(k)},
  showView:v=>{ctx.S.view=v;calls.push(['view',v])},
  aiOpen:opts=>{calls.push(['ai',opts]);return true},closeModal:()=>calls.push(['close']),
  pickPhone:(title,callback)=>{calls.push(['pickPhone',title]);return callback},REC:{},
  deviceConnectOpen:()=>calls.push(['connect']),document:{activeElement:null}};
ctx.window=ctx;vm.createContext(ctx);
vm.runInContext(fn(fs.readFileSync(process.argv[2],'utf8'),'scenarioCreateChoose'),ctx);
vm.runInContext(fn(fs.readFileSync(process.argv[3],'utf8'),'recNew'),ctx);
vm.runInContext(fs.readFileSync(process.argv[1],'utf8'),ctx);

ctx.fleetFirstTaskRender();
assert.equal(card.hidden,false);
assert(card.innerHTML.includes('scenarioCreateOpen()'));
assert.equal((card.innerHTML.match(/<button /g)||[]).length,1,'first entry has one compact creation action');
assert(!card.innerHTML.includes('textarea'));
ctx.startTaskInput('Проверить экран входа');
ctx.fleetFirstTaskRender();
assert(card.innerHTML.includes('Проверить экран входа'),'stored task restores the composer');
const before=paints;
ctx.fleetFirstTaskRender();
assert.equal(paints,before,'polling must preserve the input DOM and focus');
assert.equal(saved.get('farm.start.task.v1'),'Проверить экран входа');
ctx.document.activeElement={id:'fleetFirstTaskInput'};ctx.startTaskInput('');ctx.fleetFirstTaskRender();
assert.equal(paints,before,'clearing focused text must not replace its editor during polling');
ctx.startTaskInput('Проверить экран входа');ctx.document.activeElement=null;
ctx.fleetFirstTaskRecord();
assert.deepEqual(calls.at(-2),['close']);
assert.equal(calls.at(-1)[0],'pickPhone');
assert.equal(ctx.S.view,'fleet','cancelling the phone picker must leave the user on the phone home');
ctx.startTaskOpen('fleet');
assert.deepEqual(calls.at(-2),['view','scen']);
assert.equal(calls.at(-1)[0],'ai');
assert.equal(calls.at(-1)[1].task,'Проверить экран входа');
assert.equal(calls.at(-1)[1].serial,'phone-1');
assert.equal(calls.at(-1)[1].returnView,'fleet','closing the wizard must return to the phone home');
assert.equal(saved.has('farm.start.task.v1'),false);

ctx.S.view='fleet';ctx.S.devices.push({serial:'phone-2',online:true,enabled:true});
ctx.startTaskInput('Проверить экран');ctx.startTaskOpen('fleet','phone-1');
assert.equal(calls.at(-1)[1].serial,'phone-1','newly connected phone should be selected with other phones online');
ctx.S.devices.pop();
ctx.S.view='fleet';ctx.aiHasDraft=()=>true;ctx.startTaskInput('Старое поле');
ctx.startTaskOpen('fleet','phone-1');
assert.equal(calls.at(-1)[1].task,undefined,'continuing an AI draft must not pass a stale new task');
ctx.aiHasDraft=()=>false;

ctx.S.view='fleet';ctx.startTaskInput('Сохранить при ошибке');
ctx.aiOpen=()=>{throw Error('wizard unavailable')};
ctx.startTaskOpen('fleet');
assert.equal(ctx.S.view,'fleet');
assert.equal(saved.get('farm.start.task.v1'),'Сохранить при ошибке');
ctx.startTaskInput('');

ctx.S.scenarios=[{key:'saved'}];ctx.fleetFirstTaskRender();assert.equal(card.hidden,true);
ctx.startTaskInput('Новая задача');ctx.fleetFirstTaskRender();assert.equal(card.hidden,false);
assert.equal(card.dataset.hasScenarios,'true');
assert(card.innerHTML.includes('Новая задача'));
assert(card.innerHTML.includes('rows="1"'));
ctx.aiHasDraft=()=>true;ctx.fleetFirstTaskRender();
assert(card.innerHTML.includes('Продолжить черновик'));
assert(!card.innerHTML.includes('Записать действия'),'resume must not compete with another creation button');
assert(card.innerHTML.includes('fleetFirstTaskDismiss()'));
assert(!card.innerHTML.includes('for="fleetFirstTaskInput"'),
 'draft label must not target a missing text field');
ctx.aiHasDraft=()=>false;ctx.fleetFirstTaskRender();
ctx.aiOpen=opts=>{calls.push(['ai',opts]);return true};
ctx.startTaskInput('Проверить оплату');ctx.startTaskOpen('fleet');
assert.equal(calls.at(-1)[1].task,'Проверить оплату',
 'new task entry must work after scenarios already exist');
ctx.S.scenarios=[];ctx.S.scenariosLoaded=false;ctx.fleetFirstTaskRender();assert.equal(card.hidden,true);
ctx.S.scenariosLoaded=true;ctx.S.devicesError=true;ctx.fleetFirstTaskRender();assert.equal(card.hidden,true);
ctx.S.devicesError=false;ctx.S.devices[0].online=false;ctx.fleetFirstTaskRender();assert.equal(card.hidden,true);
ctx.S.devices[0].online=true;ctx.fleetFirstTaskRender();assert.equal(card.hidden,false);
ctx.startTaskInput('');ctx.S.scenarios=[{key:'saved'}];ctx.document.querySelector=()=>null;
ctx.aiHasDraft=()=>true;ctx.fleetFirstTaskRender();ctx.fleetFirstTaskDismiss();
assert.equal(card.hidden,true,'dismissing the current draft hides only its reminder');
ctx.aiHasDraft=()=>false;ctx.fleetFirstTaskRender();
ctx.aiHasDraft=()=>true;ctx.fleetFirstTaskRender();
assert.equal(card.hidden,false,'a new draft must be visible after the dismissed draft is gone');
"""


def test_fleet_first_task_entry_preserves_input_and_conditions():
    result = subprocess.run([require_node(), '-e', SCRIPT, str(ROOT / 'frontend/js/start.js'),
                             str(ROOT / 'frontend/js/scenarios.js'), str(ROOT / 'frontend/js/steptools.js')],
                            capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
