"""Schedule search, pagination, plan visibility and manual recipients."""
import subprocess
from pathlib import Path

from _node import require_node


def test_schedule_scale_and_preserved_recipients():
    script = r"""
const assert=require('node:assert/strict'), fs=require('fs'), vm=require('vm');
const nodes={schList:{},btnSchNew:{}}, plans=[];
const c={S:{devices:[{serial:'p1',name:'Первый',group:'Цех',tags:['Экран']},
                      {serial:'p2',name:'Второй',group:'Офис',tags:['Работа']}]},
    document:{querySelectorAll:()=>[]}, $:id=>nodes[id], esc:s=>String(s??''),
    setHTML:(node,html)=>{node.innerHTML=html}, t:k=>k, declOfNum:()=>''};
c.window=c;
vm.createContext(c);
vm.runInContext(fs.readFileSync(process.argv[1],'utf8'),c);
const run=code=>vm.runInContext(code,c);
const state=run('SCH');
c.schLoadPlan=id=>plans.push(id);
state.loaded=true;
state.items=Array.from({length:200},(_,i)=>({id:'s'+i,name:'Смена '+i,
    scenario_name:'Покупка',window:{from:'10:00',to:'12:00'},days:[0],runs_per_day:1,
    enabled:i%3!==0,next_at:i%3===1?123:null,target:{kind:'group',value:i%2?'Цех':'Офис'}}));
state.items[2].target={kind:'serials',value:['p1','p2','removed']};
state.items[4].target={kind:'tag',value:'Работа'};
const ids=()=>Array.from(c.schFiltered().items,s=>s.id);
const cards=()=>[...nodes.schList.innerHTML.matchAll(/class="sch-card" data-id="(.*?)"/g)].map(m=>m[1]);
c.schShowPage();
assert.equal(cards().length,12);
assert.deepEqual({...c.schFiltered().counts},{all:200,active:67,paused:67,issues:66});
assert.equal(c.schState({enabled:false,scenario_missing:true}),'issues');
assert.equal(c.schState({enabled:true,next_at:NaN}),'issues');
c.schSetFilter('Покупка ЦеХ первый экран');
assert.equal(ids().length,101);
c.schSetFilter('Покупка Первый офис');
assert.deepEqual(ids(),[],'two different devices must not match one phone query');
assert(nodes.schList.innerHTML.includes('schedule.reset'));
c.schSetFilter('офис P2 работа');
assert.equal(ids().length,100);
assert(ids().includes('s4'),'tag targeting must use members of the tag');
c.schSetFilter('REMOVED');
assert.deepEqual(ids(),['s2'],'missing fixed serial is searchable');
c.schSetFilter('Смена','issues');
assert.equal(ids().length,66);
c.schPage(1);
assert.deepEqual(cards(),ids().slice(12,24));
c.schViewPlan('s197');
assert.equal(state.filter,'issues','keep filter when the requested plan matches');
assert(cards().includes('s197'));
assert.equal(state.page,5);
c.schViewPlan('s199');
assert.equal(state.filter,'all','show a target outside the current filter');
assert.equal(state.query,'');
assert.equal(state.page,16);
assert.deepEqual(cards(),state.items.slice(192).map(s=>s.id));
assert(state.open.has('s199'));
c.schPage(-1);plans.length=0;
c.schShowPage(true);
assert.deepEqual(plans,[],'no polling plans on hidden pages');
c.schPage(1);
assert(plans.includes('s199'),'refresh an open plan when it becomes visible');
state.items.length=6;c.schShowPage();
assert.equal(state.page,0);
assert.equal(cards().length,6);
const phones=c.schPhoneChoices(new Set(['p1','removed']));
assert.equal(phones.length,3);
assert(phones.some(d=>d.absent&&d.serial==='removed'));
const rows=phones.map(d=>({dataset:{search:c.schPhoneText(d)},checked:d.serial==='p1'}));
nodes.schPhoneQuery={value:'Второй рабоТА'};
nodes.schPhoneEmpty={};
nodes.schPhones={querySelectorAll:()=>rows};
c.schPhoneSearch();
assert(rows.find(r=>r.checked).hidden);
assert.equal(rows.filter(r=>!r.hidden).length,1);
nodes.schPhoneQuery.value=''; c.schPhoneSearch();
assert.equal(rows.filter(r=>r.checked&&!r.hidden).length,1);
"""
    js = Path(__file__).resolve().parents[2] / "frontend/js/schedule.js"
    result = subprocess.run([require_node(), "-e", script, str(js)], text=True,
                            capture_output=True, timeout=15)
    assert result.returncode == 0, result.stderr
